"""Shared helpers for backend tests (stdlib unittest only)."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
_SERVER_TOKENS: dict[int, str] = {}

_GIT_CONFIG = Path(tempfile.gettempdir()) / "mygit-test-empty-gitconfig"
if not _GIT_CONFIG.exists():
    try:
        _GIT_CONFIG.write_text("", encoding="utf-8")
    except OSError:
        pass


def base_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(BACKEND_DIR) + (os.pathsep + existing if existing else "")
    env.update(
        {
            "GIT_AUTHOR_NAME": "kirito",
            "GIT_AUTHOR_EMAIL": "kirito@example.com",
            "GIT_COMMITTER_NAME": "kirito",
            "GIT_COMMITTER_EMAIL": "kirito@example.com",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(_GIT_CONFIG),
            "GIT_TERMINAL_PROMPT": "0",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if extra:
        env.update(extra)
    return env


def run_cli(
    cwd: str | Path,
    *args: str,
    extra_env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [sys.executable, "-m", "mygit", *args],
        cwd=str(cwd),
        env=base_env(extra_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"mygit {' '.join(args)} failed ({proc.returncode}):\nstdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    return proc


def run_git(
    cwd: str | Path,
    *args: str,
    extra_env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=base_env(extra_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({proc.returncode}):\nstdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    return proc


def write_bytes(path: str | Path, data: bytes) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def write_text(path: str | Path, text: str) -> Path:
    return write_bytes(path, text.encode("utf-8"))


def commit_date(day: int, hour: int = 12) -> dict[str, str]:
    """Deterministic author/committer dates for a commit (Dec 2026)."""
    value = f"2026-12-{day:02d}T{hour:02d}:00:00+08:00"
    return {"GIT_AUTHOR_DATE": value, "GIT_COMMITTER_DATE": value}


def git_available() -> bool:
    return shutil.which("git") is not None


def http_request(
    port: int,
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    auth: bool = True,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        request_headers = dict(headers or {})
        if auth and path.startswith("/api") and not any(
            key.lower() == "x-mygit-token" for key in request_headers
        ):
            token = _SERVER_TOKENS.get(port)
            if token is not None:
                request_headers["X-Mygit-Token"] = token
        conn.request(method, path, headers=request_headers)
        response = conn.getresponse()
        body = response.read()
        headers_out = {key.lower(): value for key, value in response.getheaders()}
        return response.status, headers_out, body
    finally:
        conn.close()


def http_json(
    port: int,
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    auth: bool = True,
) -> tuple[int, dict[str, str], object]:
    status, response_headers, body = http_request(
        port, path, method=method, headers=headers, auth=auth
    )
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    return status, response_headers, payload


def start_server(repo, frontend_dir: str | Path | None = None, *, allow_origins=None):
    """Start a test server on an ephemeral port; returns (server, port).

    ``allow_origins`` is forwarded to :func:`mygit.web.create_server`.  When it
    is omitted the server falls back to ``MYGIT_CORS_ORIGINS`` (or no CORS).
    """
    from mygit.web import create_server

    server = create_server(
        repo,
        host="127.0.0.1",
        port=0,
        frontend_dir=frontend_dir,
        quiet=True,
        allow_origins=allow_origins,
    )
    port = server.server_address[1]
    _SERVER_TOKENS[port] = server.api_token
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def stop_server(server) -> None:
    _SERVER_TOKENS.pop(server.server_address[1], None)
    server.shutdown()
    server.server_close()
