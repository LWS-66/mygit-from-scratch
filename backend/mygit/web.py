"""Read-only local web server for ``mygit web``.

Serves the built frontend from ``frontend/dist`` and a JSON API under ``/api``.
The API contract lives in ``docs/api-contract.md``.
"""

from __future__ import annotations

import json
import hmac
import ipaddress
import os
import secrets
import socket
import sys
import threading
import traceback
import urllib.parse
import webbrowser
from collections.abc import Iterable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .errors import (
    AmbiguousHash,
    CorruptObject,
    InvalidRequest,
    MyGitError,
    NotAGitRepo,
    NotFound,
    UnsupportedRepository,
)
from .repo import Repository

MAX_COMMIT_LIMIT = 200
DEFAULT_COMMIT_LIMIT = 50

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
}

CORS_ENV_VAR = "MYGIT_CORS_ORIGINS"
CORS_ALLOW_METHODS = "GET, OPTIONS"
CORS_ALLOW_HEADERS = "Content-Type, X-Mygit-Token"
CORS_MAX_AGE = "600"
API_TOKEN_HEADER = "X-Mygit-Token"
_LOOPBACK_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})


def _normalize_hostname(raw: str) -> str:
    value = raw.strip().strip("[]").rstrip(".").lower()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return value


def _allowed_hostnames(bind_host: str) -> frozenset[str]:
    """Hostnames/IPs a browser may legitimately use for this bound server."""
    names = set(_LOOPBACK_HOSTNAMES)
    normalized = _normalize_hostname(bind_host)
    if normalized not in ("", "0.0.0.0", "::"):
        names.add(normalized)
    try:
        local_hostname = socket.gethostname()
        if local_hostname:
            names.add(_normalize_hostname(local_hostname))
        for info in socket.getaddrinfo(local_hostname, None):
            address = info[4][0]
            if isinstance(address, str):
                names.add(_normalize_hostname(address))
    except OSError:
        pass
    return frozenset(names)


def _host_header_allowed(server: MyGitHTTPServer, raw_host: str | None) -> bool:
    """Strict Host check: exact local hostname/IP and the bound port."""
    if not raw_host or any(ord(char) <= 0x20 or ord(char) == 0x7F for char in raw_host):
        return False
    if any(char in raw_host for char in "@\\/?#"):
        return False
    try:
        parsed = urllib.parse.urlsplit(f"//{raw_host}")
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    if not hostname or parsed.username is not None or parsed.password is not None:
        return False
    actual_port = server.server_address[1]
    if (port if port is not None else 80) != actual_port:
        return False
    return _normalize_hostname(hostname) in server.allowed_hostnames


def _normalize_cors_origins(origins: Iterable[str]) -> tuple[str, ...]:
    """Trim, drop empty/wildcard entries and de-duplicate origins in order."""
    result: list[str] = []
    seen: set[str] = set()
    for raw in origins:
        origin = str(raw).strip()
        # "*" is never treated as a wildcard: only exact configured origins
        # are ever echoed back in Access-Control-Allow-Origin.
        if not origin or origin == "*" or origin in seen:
            continue
        seen.add(origin)
        result.append(origin)
    return tuple(result)


def resolve_cors_origins(
    origins: Iterable[str] | str | None = None,
) -> tuple[str, ...]:
    """Resolve the exact CORS allowlist.

    ``origins`` (already parsed from ``--allow-origin``) takes precedence when
    given.  When it is ``None``, ``MYGIT_CORS_ORIGINS`` (comma separated) is
    consulted instead.  An empty result means no cross-origin requests are
    allowed and no CORS headers are sent at all.
    """
    if origins is None:
        raw = os.environ.get(CORS_ENV_VAR, "")
        return _normalize_cors_origins(raw.split(","))
    if isinstance(origins, str):
        return _normalize_cors_origins(origins.split(","))
    return _normalize_cors_origins(origins)


def default_frontend_dir() -> Path:
    explicit = os.environ.get("MYGIT_FRONTEND_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    # backend/mygit/web.py -> repository root -> frontend/dist
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


def resolve_frontend_dir(frontend_dir: str | os.PathLike[str] | None = None) -> Path:
    if frontend_dir:
        return Path(frontend_dir).expanduser().resolve()
    return default_frontend_dir()


class MyGitHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        repository: Repository,
        frontend_dir: Path,
        *,
        quiet: bool = True,
        allow_origins: Iterable[str] | None = None,
    ) -> None:
        self.repository = repository
        self.frontend_dir = frontend_dir
        self.repo_lock = threading.Lock()
        self.quiet = quiet
        # Exact allowlist; empty means "same-origin only" (no CORS headers).
        self.allow_origins = resolve_cors_origins(allow_origins)
        super().__init__(server_address, MyGitRequestHandler)
        self.api_token = secrets.token_urlsafe(32)
        self.allowed_hostnames = _allowed_hostnames(str(server_address[0]))


class MyGitRequestHandler(BaseHTTPRequestHandler):
    server_version = f"mygit/{__version__}"
    protocol_version = "HTTP/1.1"

    # -- logging -----------------------------------------------------------

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: A003
        if getattr(self.server, "quiet", True):
            return
        sys.stderr.write(
            "[mygit web] %s - %s\n" % (self.address_string(), fmt % args)
        )

    # -- response helpers --------------------------------------------------

    def _cors_headers(self, *, preflight: bool = False) -> list[tuple[str, str]]:
        """CORS headers for this request; empty unless the Origin is allowlisted.

        The origin is echoed verbatim only on an exact match with the configured
        allowlist.  Preflight ``OPTIONS`` responses additionally advertise the
        allowed methods/headers and a max-age.
        """
        if not self._host_is_allowed():
            return []
        origin = self.headers.get("Origin") if self.headers is not None else None
        allowed = getattr(self.server, "allow_origins", ())
        if not origin or origin not in allowed:
            return []
        headers = [
            ("Access-Control-Allow-Origin", origin),
            ("Vary", "Origin"),
        ]
        if preflight:
            headers.extend(
                [
                    ("Access-Control-Allow-Methods", CORS_ALLOW_METHODS),
                    ("Access-Control-Allow-Headers", CORS_ALLOW_HEADERS),
                    ("Access-Control-Max-Age", CORS_MAX_AGE),
                ]
            )
        return headers

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # One request per connection: simpler and avoids Windows reset noise
        # from keep-alive sockets closed at arbitrary times.
        self.send_header("Connection", "close")
        self.close_connection = True
        if extra_headers:
            for key, value in extra_headers:
                self.send_header(key, value)
        # Same CORS policy for normal, error and 405 responses.
        for key, value in self._cors_headers():
            self.send_header(key, value)
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_text(self, status: int, text: str, extra_headers: list[tuple[str, str]] | None = None) -> None:
        self._send_bytes(status, text.encode("utf-8"), "text/plain; charset=utf-8", extra_headers)

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = [("Cache-Control", "no-store")]
        self._send_bytes(status, body, "application/json; charset=utf-8", headers)

    def _send_api_error(self, status: int, code: str, message: str, detail: str | None = None) -> None:
        error: dict[str, object] = {"code": code, "message": message}
        if detail:
            error["detail"] = detail
        self._send_json(status, {"error": error})

    def _host_is_allowed(self) -> bool:
        raw_host = self.headers.get("Host") if self.headers is not None else None
        return _host_header_allowed(self.server, raw_host)

    def _reject_invalid_host(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/api" or parsed.path.startswith("/api/"):
            self._send_api_error(HTTPStatus.FORBIDDEN, "forbidden", "Host header is not allowed")
        else:
            self._send_text(HTTPStatus.FORBIDDEN, "Forbidden Host header")

    def _guard_host(self) -> bool:
        if self._host_is_allowed():
            return True
        self._reject_invalid_host()
        return False

    # -- HTTP methods ------------------------------------------------------

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not self._guard_host():
            return
        parsed = urllib.parse.urlsplit(self.path)
        is_api = parsed.path == "/api" or parsed.path.startswith("/api/")
        self.send_response(HTTPStatus.NO_CONTENT)
        if is_api:
            # Advertised even without CORS configured; the API stays read-only.
            self.send_header("Allow", "GET, OPTIONS")
        for key, value in self._cors_headers(preflight=True):
            self.send_header(key, value)
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if not self._guard_host():
            return
        try:
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path == "/api" or parsed.path.startswith("/api/"):
                self._handle_api(parsed)
            else:
                self._serve_static(parsed.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # pragma: no cover - last-resort safety net
            traceback.print_exc()
            try:
                self._send_text(HTTPStatus.INTERNAL_SERVER_ERROR, "Internal Server Error")
            except Exception:
                pass

    def _method_not_allowed(self) -> None:
        if not self._guard_host():
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/api" or parsed.path.startswith("/api/"):
            # CORS headers (if any) are appended centrally by _send_bytes.
            headers = [("Allow", "GET, OPTIONS")]
            body = json.dumps(
                {"error": {"code": "method_not_allowed", "message": "This API is read-only; use GET"}},
                ensure_ascii=False,
            ).encode("utf-8")
            self._send_bytes(
                HTTPStatus.METHOD_NOT_ALLOWED,
                body,
                "application/json; charset=utf-8",
                headers,
            )
        else:
            self._send_text(
                HTTPStatus.METHOD_NOT_ALLOWED,
                "Method Not Allowed",
                [("Allow", "GET, OPTIONS")],
            )

    def do_POST(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_PUT(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_HEAD(self) -> None:  # noqa: N802
        self._method_not_allowed()

    # -- API ---------------------------------------------------------------

    def _handle_api(self, parsed: urllib.parse.SplitResult) -> None:
        segments = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if segments == ["api", "session"]:
            self._send_json(HTTPStatus.OK, {"token": self.server.api_token})
            return
        supplied = self.headers.get(API_TOKEN_HEADER, "")
        if not hmac.compare_digest(supplied, self.server.api_token):
            self._send_api_error(
                HTTPStatus.FORBIDDEN,
                "forbidden",
                "A valid X-Mygit-Token header is required; reload the page served by mygit web",
            )
            return
        repo: Repository = self.server.repository
        try:
            with self.server.repo_lock:
                payload = self._dispatch_api(repo, segments, query)
        except NotFound as exc:
            self._send_api_error(HTTPStatus.NOT_FOUND, "not_found", exc.message, exc.detail)
        except (InvalidRequest, AmbiguousHash) as exc:
            self._send_api_error(HTTPStatus.BAD_REQUEST, "invalid_request", exc.message, exc.detail)
        except NotAGitRepo as exc:
            self._send_api_error(HTTPStatus.BAD_REQUEST, "not_a_git_repo", exc.message, exc.detail)
        except (CorruptObject, UnsupportedRepository) as exc:
            traceback.print_exc()
            self._send_api_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "internal_error",
                f"Failed to read repository data: {exc.message}",
            )
        except MyGitError as exc:
            self._send_api_error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", exc.message)
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self._send_api_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "internal_error",
                f"Internal server error: {type(exc).__name__}",
            )
        else:
            self._send_json(HTTPStatus.OK, payload)

    def _dispatch_api(
        self,
        repo: Repository,
        segments: list[str],
        query: dict[str, list[str]],
    ) -> object:
        if not segments or segments[0] != "api":
            raise NotFound("Unknown API endpoint")

        # /api/health
        if segments == ["api", "health"]:
            return {
                "status": "ok",
                "name": "mygit",
                "version": __version__,
                "api_version": 1,
            }

        # /api/repo
        if segments == ["api", "repo"]:
            return repo.repo_info()

        # /api/commits
        if segments == ["api", "commits"]:
            branch_value = query.get("branch", [None])[0]
            branch = branch_value.strip() if branch_value is not None else None
            if branch == "":
                branch = None
            limit = DEFAULT_COMMIT_LIMIT
            if "limit" in query:
                raw_limit = query["limit"][0].strip()
                try:
                    limit = int(raw_limit)
                except ValueError as exc:
                    raise InvalidRequest(
                        "Query parameter 'limit' must be an integer between 1 and 200"
                    ) from exc
                if limit < 1 or limit > MAX_COMMIT_LIMIT:
                    raise InvalidRequest(
                        "Query parameter 'limit' must be an integer between 1 and 200"
                    )
            return repo.commits(branch=branch, limit=limit)

        # /api/objects/{hash}
        if len(segments) == 3 and segments[1] == "objects":
            return repo.object_view(segments[2])

        # /api/tree/{rev}
        if len(segments) == 3 and segments[1] == "tree":
            path = query.get("path", [""])[0]
            return repo.tree_listing(segments[2], path=path)

        # /api/commits/{rev}
        if len(segments) == 3 and segments[1] == "commits":
            return repo.commit_detail(segments[2])

        # /api/commits/{rev}/diff
        if len(segments) == 4 and segments[1] == "commits" and segments[3] == "diff":
            if "path" not in query or not query["path"][0].strip():
                raise InvalidRequest("Query parameter 'path' is required")
            return repo.commit_file_diff(segments[2], query["path"][0])

        raise NotFound(f"Unknown API endpoint: {urllib.parse.urlsplit(self.path).path}")

    # -- static files ------------------------------------------------------

    def _serve_static(self, raw_path: str) -> None:
        frontend = getattr(self.server, "frontend_dir", None)
        index_path = (frontend / "index.html") if frontend else None
        if frontend is None or index_path is None or not index_path.is_file():
            message = (
                "mygit web: frontend/dist is not built yet.\n\n"
                "Run:  cd frontend && npm install && npm run build\n"
                "Then restart: mygit web\n\n"
                "The JSON API under /api is still available.\n"
            )
            self._send_text(HTTPStatus.SERVICE_UNAVAILABLE, message)
            return

        decoded = urllib.parse.unquote(raw_path)
        if "\x00" in decoded or "\\" in decoded:
            self._send_text(HTTPStatus.NOT_FOUND, "Not Found")
            return
        parts = [part for part in decoded.split("/") if part not in ("", ".")]
        if any(part == ".." for part in parts):
            self._send_text(HTTPStatus.NOT_FOUND, "Not Found")
            return

        base = frontend.resolve()
        if parts:
            candidate = base.joinpath(*parts)
            try:
                resolved = candidate.resolve()
                resolved.relative_to(base)
            except (OSError, ValueError):
                self._send_text(HTTPStatus.NOT_FOUND, "Not Found")
                return
            if resolved.is_file():
                self._serve_file(resolved, cacheable=parts[0] == "assets")
                return
            last = parts[-1]
            if "." in last and not last.startswith("."):
                self._send_text(HTTPStatus.NOT_FOUND, "Not Found")
                return

        # Root and SPA routes fall back to index.html.
        self._serve_file(index_path.resolve(), cacheable=False)

    def _serve_file(self, path: Path, *, cacheable: bool) -> None:
        try:
            data = path.read_bytes()
        except OSError:
            self._send_text(HTTPStatus.NOT_FOUND, "Not Found")
            return
        frontend = getattr(self.server, "frontend_dir", None)
        is_index = bool(frontend and path == (frontend.resolve() / "index.html"))
        if is_index and not cacheable:
            tag = (
                f'<meta name="mygit-api-token" content="{self.server.api_token}">'
            ).encode("utf-8")
            marker = data.lower().find(b"</head>")
            data = data[:marker] + tag + data[marker:] if marker >= 0 else tag + data
        content_type = CONTENT_TYPES.get(path.suffix.lower())
        if content_type is None:
            content_type = "application/octet-stream"
        cache = (
            "public, max-age=31536000, immutable"
            if cacheable
            else "no-store"
            if is_index
            else "no-cache"
        )
        self._send_bytes(HTTPStatus.OK, data, content_type, [("Cache-Control", cache)])


def create_server(
    repository: Repository,
    host: str = "127.0.0.1",
    port: int = 8765,
    frontend_dir: str | os.PathLike[str] | None = None,
    *,
    quiet: bool = True,
    allow_origins: Iterable[str] | None = None,
) -> MyGitHTTPServer:
    resolved_frontend = resolve_frontend_dir(frontend_dir)
    server = MyGitHTTPServer(
        (host, int(port)),
        repository,
        resolved_frontend,
        quiet=quiet,
        allow_origins=allow_origins,
    )
    return server


def serve(
    repository: Repository,
    host: str = "127.0.0.1",
    port: int = 8765,
    frontend_dir: str | os.PathLike[str] | None = None,
    *,
    open_browser: bool = True,
    quiet: bool = False,
    allow_origins: Iterable[str] | None = None,
) -> int:
    resolved_frontend = resolve_frontend_dir(frontend_dir)
    server = create_server(
        repository,
        host=host,
        port=port,
        frontend_dir=resolved_frontend,
        quiet=quiet,
        allow_origins=allow_origins,
    )
    actual_port = server.server_address[1]
    display_host = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    url = f"http://{display_host}:{actual_port}/"
    print(f"mygit web: {repository.name} @ {repository.root}")
    print(f"mygit web: listening on {url}")
    if not (resolved_frontend / "index.html").is_file():
        print(
            "mygit web: warning: frontend/dist is not built yet — "
            "run 'cd frontend && npm install && npm run build' first.",
            file=sys.stderr,
        )
    else:
        print("mygit web: press Ctrl+C to stop")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nmygit web: stopping...")
    finally:
        server.server_close()
    return 0
