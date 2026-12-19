"""HTTP API, static serving and error-contract tests for ``mygit web``."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.repo import Repository


class WebApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="mygit-web-")
        root = Path(cls._tmp.name)
        cls.repo = root / "repo"
        cls.repo.mkdir()
        cls.dist = root / "dist"
        (cls.dist / "assets").mkdir(parents=True)
        helpers.write_text(
            cls.dist / "index.html",
            "<!doctype html><html><head><title>mygit test</title></head>"
            '<body><div id="root"></div><script type="module" src="/assets/app.js"></script></body></html>',
        )
        helpers.write_text(cls.dist / "assets" / "app.js", "console.log('mygit');\n")
        helpers.write_text(cls.dist / "assets" / "style.css", "body { color: #eee; }\n")
        helpers.write_text(cls.dist / "logo.svg", "<svg xmlns=\"http://www.w3.org/2000/svg\"></svg>")
        helpers.write_text(root / "secret.txt", "top secret\n")

        helpers.run_cli(cls.repo, "init")
        helpers.write_text(cls.repo / "README.md", "# demo\n\nhello\n")
        helpers.write_text(cls.repo / "src" / "a.py", "print(1)\n")
        helpers.write_text(cls.repo / "docs" / "中文 笔记.md", "# 笔记\n内容\n")
        helpers.write_bytes(cls.repo / "data.bin", b"\x00\x01\x02binary\xff")
        helpers.run_cli(cls.repo, "add", ".")
        helpers.run_cli(
            cls.repo, "commit", "-m", "chore: root commit", extra_env=helpers.commit_date(15)
        )
        helpers.write_text(cls.repo / "README.md", "# demo\n\nhello v2\n")
        helpers.write_text(cls.repo / "src" / "a.py", "print(2)\nprint(3)\n")
        helpers.run_cli(cls.repo, "add", ".")
        helpers.run_cli(
            cls.repo, "commit", "-m", "feat: update readme and a.py", extra_env=helpers.commit_date(16)
        )
        helpers.run_cli(cls.repo, "branch", "feature")
        helpers.run_cli(cls.repo, "checkout", "feature")
        helpers.write_text(cls.repo / "feature.txt", "only on feature\n")
        helpers.run_cli(cls.repo, "add", ".")
        helpers.run_cli(
            cls.repo, "commit", "-m", "feat: feature work", extra_env=helpers.commit_date(17)
        )
        helpers.run_cli(cls.repo, "checkout", "main")

        cls.repository = Repository.open(cls.repo)
        cls.head = cls.repository.refs.head().commit
        cls.root_commit = cls.repository.read_commit(cls.head).parents[0]
        cls.feature_tip = cls.repository.refs.resolve_commit("feature")
        # Deterministic default CORS policy: an ambient MYGIT_CORS_ORIGINS in
        # the developer environment must not change what these tests assert.
        with mock.patch.dict(os.environ, {"MYGIT_CORS_ORIGINS": ""}):
            cls.server, cls.port = helpers.start_server(cls.repository, frontend_dir=cls.dist)

    @classmethod
    def tearDownClass(cls):
        helpers.stop_server(cls.server)
        cls._tmp.cleanup()

    # -- helpers -----------------------------------------------------------

    def json_get(self, path):
        return helpers.http_json(self.port, path)

    # -- health / repo -----------------------------------------------------

    def test_health(self):
        status, headers, payload = self.json_get("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(
            payload,
            {"status": "ok", "name": "mygit", "version": "0.1.0", "api_version": 1},
        )
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        # Default policy: no CORS headers at all (no wildcard).
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertNotIn("access-control-allow-methods", headers)
        self.assertNotIn("access-control-allow-headers", headers)
        self.assertNotIn("access-control-max-age", headers)
        self.assertNotIn("vary", headers)
        self.assertEqual(headers.get("cache-control"), "no-store")

    def test_repo(self):
        status, _headers, payload = self.json_get("/api/repo")
        self.assertEqual(status, 200)
        self.assertEqual(payload["name"], "repo")
        self.assertEqual(Path(payload["path"]), self.repo.resolve())
        self.assertEqual(Path(payload["git_dir"]), (self.repo / ".git").resolve())
        self.assertFalse(payload["is_bare"])
        self.assertEqual(
            payload["head"],
            {"branch": "main", "commit": self.head, "detached": False, "unborn": False},
        )
        self.assertEqual([b["name"] for b in payload["branches"]], ["feature", "main"])
        self.assertEqual([t["name"] for t in payload["tags"]], [])
        main_branch = next(b for b in payload["branches"] if b["name"] == "main")
        self.assertEqual(main_branch["hash"], self.head)
        self.assertEqual(len(main_branch["short"]), 7)
        self.assertTrue(main_branch["is_head"])
        feature_branch = next(b for b in payload["branches"] if b["name"] == "feature")
        self.assertFalse(feature_branch["is_head"])
        self.assertEqual(feature_branch["hash"], self.feature_tip)

    # -- commits -----------------------------------------------------------

    def test_commits_default(self):
        status, _headers, payload = self.json_get("/api/commits")
        self.assertEqual(status, 200)
        self.assertEqual(payload["branch"], "main")
        self.assertEqual(payload["head"], self.head)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["limit"], 50)
        self.assertFalse(payload["has_more"])
        self.assertEqual([c["hash"] for c in payload["commits"]], [self.head, self.root_commit])
        first = payload["commits"][0]
        self.assertEqual(first["short"], self.head[:7])
        self.assertEqual(first["parents"], [self.root_commit])
        self.assertEqual(first["author"], {"name": "kirito", "email": "kirito@example.com"})
        self.assertEqual(first["subject"], "feat: update readme and a.py")
        self.assertEqual(first["refs"], [{"type": "branch", "name": "main"}])
        self.assertTrue(first["is_head"])
        self.assertRegex(first["date"], r"^2026-12-16T12:00:00\+08:00$")
        root = payload["commits"][1]
        self.assertEqual(root["parents"], [])
        self.assertFalse(root["is_head"])

    def test_commits_branch_and_limit(self):
        status, _headers, payload = self.json_get("/api/commits?branch=feature")
        self.assertEqual(status, 200)
        self.assertEqual(payload["branch"], "feature")
        self.assertEqual(payload["head"], self.feature_tip)
        self.assertEqual(payload["total"], 3)
        self.assertEqual(len(payload["commits"]), 3)
        self.assertEqual(payload["commits"][0]["hash"], self.feature_tip)
        self.assertEqual(payload["commits"][0]["refs"], [{"type": "branch", "name": "feature"}])
        self.assertFalse(payload["commits"][0]["is_head"])
        # `feature` was branched from main; the repository HEAD commit is still
        # reachable and must be marked is_head even when viewing another branch.
        head_rows = [c for c in payload["commits"] if c["hash"] == self.head]
        self.assertEqual(len(head_rows), 1)
        self.assertTrue(head_rows[0]["is_head"])

        status, _headers, payload = self.json_get("/api/commits?branch=main&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(payload["limit"], 1)
        self.assertTrue(payload["has_more"])
        self.assertEqual(payload["total"], 2)
        self.assertEqual(len(payload["commits"]), 1)

        status, _headers, payload = self.json_get("/api/commits?branch=main&limit=200")
        self.assertEqual(status, 200)
        self.assertFalse(payload["has_more"])

        status, _headers, payload = self.json_get("/api/commits?branch=")
        self.assertEqual(status, 200)
        self.assertEqual(payload["branch"], "main")

    def test_commits_errors(self):
        for limit in ("0", "201", "abc", "-1", "1.5", ""):
            status, _headers, payload = self.json_get(f"/api/commits?limit={limit}")
            self.assertEqual(status, 400, limit)
            self.assertEqual(payload["error"]["code"], "invalid_request")
            self.assertIn("limit", payload["error"]["message"])
        status, _headers, payload = self.json_get("/api/commits?branch=nope")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        self.assertIn("nope", payload["error"]["message"])

    def test_commit_detail(self):
        status, _headers, payload = self.json_get(f"/api/commits/{self.head}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["hash"], self.head)
        self.assertEqual(payload["short"], self.head[:7])
        self.assertEqual(payload["parents"], [self.root_commit])
        self.assertEqual(payload["subject"], "feat: update readme and a.py")
        self.assertEqual(payload["author"], {"name": "kirito", "email": "kirito@example.com"})
        self.assertEqual(payload["committer"]["name"], "kirito")
        self.assertRegex(payload["author_date"], r"^2026-12-16T12:00:00\+08:00$")
        self.assertEqual(payload["refs"], [{"type": "branch", "name": "main"}])
        self.assertTrue(payload["is_head"])
        self.assertEqual(len(payload["tree"]), 40)
        paths = [f["path"] for f in payload["files"]]
        self.assertEqual(paths, ["README.md", "src/a.py"])
        for item in payload["files"]:
            self.assertEqual(item["status"], "modified")
            self.assertFalse(item["binary"])
            self.assertIsNone(item["old_path"])
            self.assertRegex(item["old_hash"], r"^[0-9a-f]{40}$")
            self.assertRegex(item["new_hash"], r"^[0-9a-f]{40}$")
        self.assertEqual(payload["files"][0]["additions"], 1)
        self.assertEqual(payload["files"][0]["deletions"], 1)
        self.assertEqual(payload["stats"]["files_changed"], 2)
        self.assertEqual(
            payload["stats"]["insertions"], sum(f["additions"] for f in payload["files"])
        )
        self.assertEqual(
            payload["stats"]["deletions"], sum(f["deletions"] for f in payload["files"])
        )
        self.assertEqual(payload["message"], "feat: update readme and a.py")

    def test_root_commit_detail_and_binary(self):
        status, _headers, payload = self.json_get(f"/api/commits/{self.root_commit}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["parents"], [])
        self.assertFalse(payload["is_head"])
        by_path = {f["path"]: f for f in payload["files"]}
        self.assertEqual(
            sorted(by_path),
            ["README.md", "data.bin", "docs/中文 笔记.md", "src/a.py"],
        )
        for item in payload["files"]:
            self.assertEqual(item["status"], "added")
            self.assertIsNone(item["old_hash"])
            self.assertRegex(item["new_hash"], r"^[0-9a-f]{40}$")
        binary = by_path["data.bin"]
        self.assertTrue(binary["binary"])
        self.assertEqual((binary["additions"], binary["deletions"]), (0, 0))
        self.assertEqual(payload["stats"]["files_changed"], 4)

    def test_commit_detail_short_rev_and_errors(self):
        status, _headers, payload = self.json_get(f"/api/commits/{self.head[:7]}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["hash"], self.head)
        status, _headers, payload = self.json_get("/api/commits/" + "f" * 40)
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        self.assertIn("not found", payload["error"]["message"].lower())
        status, _headers, payload = self.json_get("/api/commits/nope")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")

    # -- diffs -------------------------------------------------------------

    def test_commit_diff(self):
        quote = urllib.parse.quote
        status, _headers, payload = self.json_get(
            f"/api/commits/{self.head}/diff?path={quote('README.md', safe='')}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["rev"], self.head)
        self.assertEqual(payload["path"], "README.md")
        self.assertIsNone(payload["old_path"])
        self.assertEqual(payload["status"], "modified")
        self.assertFalse(payload["binary"])
        self.assertFalse(payload["truncated"])
        self.assertEqual(payload["additions"], 1)
        self.assertEqual(payload["deletions"], 1)
        self.assertIn("diff --git a/README.md b/README.md", payload["patch"])
        self.assertIn("-hello", payload["patch"])
        self.assertIn("+hello v2", payload["patch"])

        # Added file in the root commit.
        status, _headers, payload = self.json_get(
            f"/api/commits/{self.root_commit}/diff?path={quote('docs/中文 笔记.md', safe='')}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "added")
        self.assertIn("new file mode 100644", payload["patch"])
        self.assertIn("--- /dev/null", payload["patch"])
        self.assertIn("+# 笔记", payload["patch"])

        # Binary file: no patch text.
        status, _headers, payload = self.json_get(
            f"/api/commits/{self.root_commit}/diff?path=data.bin"
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["binary"])
        self.assertEqual(payload["patch"], "")
        self.assertEqual((payload["additions"], payload["deletions"]), (0, 0))

    def test_commit_diff_errors(self):
        status, _headers, payload = self.json_get(f"/api/commits/{self.head}/diff")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get(f"/api/commits/{self.head}/diff?path=")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get(
            f"/api/commits/{self.head}/diff?path=feature.txt"
        )
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        status, _headers, payload = self.json_get(
            f"/api/commits/{self.head}/diff?path=..%2Fsecret.txt"
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get(
            f"/api/commits/{'0' * 40}/diff?path=README.md"
        )
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")

    # -- trees -------------------------------------------------------------

    def test_tree_root_and_subdirs(self):
        status, _headers, payload = self.json_get("/api/tree/HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(payload["rev"], self.head)
        self.assertEqual(payload["path"], "")
        self.assertEqual(len(payload["hash"]), 40)
        names = [e["name"] for e in payload["entries"]]
        # Directories first, then files, each sorted by name.
        self.assertEqual(names, ["docs", "src", "README.md", "data.bin"])
        types = {e["name"]: e["type"] for e in payload["entries"]}
        self.assertEqual(types["docs"], "tree")
        self.assertEqual(types["src"], "tree")
        self.assertEqual(types["README.md"], "blob")
        readme = next(e for e in payload["entries"] if e["name"] == "README.md")
        self.assertIsNone(next(e for e in payload["entries"] if e["name"] == "src")["size"])
        self.assertEqual(readme["path"], "README.md")
        self.assertEqual(readme["mode"], "100644")
        self.assertEqual(len(readme["short"]), 7)
        self.assertIsInstance(readme["size"], int)
        self.assertGreater(readme["size"], 0)

        status, _headers, payload = self.json_get("/api/tree/HEAD?path=src")
        self.assertEqual(status, 200)
        self.assertEqual(payload["path"], "src")
        self.assertEqual([e["name"] for e in payload["entries"]], ["a.py"])
        self.assertEqual(payload["entries"][0]["path"], "src/a.py")
        self.assertEqual(payload["entries"][0]["type"], "blob")

        status, _headers, payload = self.json_get(
            "/api/tree/HEAD?path=" + urllib.parse.quote("docs", safe="")
        )
        self.assertEqual(status, 200)
        self.assertEqual([e["name"] for e in payload["entries"]], ["中文 笔记.md"])

        status, _headers, payload = self.json_get("/api/tree/feature")
        self.assertEqual(status, 200)
        self.assertEqual(payload["rev"], self.feature_tip)
        self.assertIn("feature.txt", [e["name"] for e in payload["entries"]])

    def test_tree_errors(self):
        status, _headers, payload = self.json_get("/api/tree/HEAD?path=README.md")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get("/api/tree/HEAD?path=nope")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        status, _headers, payload = self.json_get("/api/tree/HEAD?path=..%2F..")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get("/api/tree/" + "0" * 40)
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        status, _headers, payload = self.json_get(
            "/api/tree/HEAD?path=" + urllib.parse.quote("docs/中文 笔记.md", safe="")
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")

    # -- objects -----------------------------------------------------------

    def test_objects_blob_commit_tree(self):
        status, _headers, tree = self.json_get("/api/tree/HEAD")
        readme = next(e for e in tree["entries"] if e["name"] == "README.md")
        status, _headers, payload = self.json_get(f"/api/objects/{readme['hash']}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["hash"], readme["hash"])
        self.assertEqual(payload["type"], "blob")
        self.assertEqual(payload["text"], "# demo\n\nhello v2\n")
        self.assertEqual(payload["size"], len("# demo\n\nhello v2\n".encode("utf-8")))
        self.assertFalse(payload["binary"])
        self.assertFalse(payload["truncated"])

        status, _headers, payload = self.json_get(f"/api/objects/{self.head}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["type"], "commit")
        self.assertTrue(payload["text"].startswith("tree "))

        status, _headers, payload = self.json_get(f"/api/objects/{self.root_commit}")
        self.assertEqual(payload["type"], "commit")
        status, _headers, payload = self.json_get(f"/api/objects/{readme['hash'][:8]}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["type"], "blob")

        root_detail = self.repository.commit_detail(self.root_commit)
        binary_entry = next(f for f in root_detail["files"] if f["path"] == "data.bin")
        status, _headers, payload = self.json_get(f"/api/objects/{binary_entry['new_hash']}")
        self.assertEqual(status, 200)
        self.assertTrue(payload["binary"])
        self.assertIsNone(payload["text"])
        self.assertEqual(payload["size"], len(b"\x00\x01\x02binary\xff"))

        # tree object
        root_tree = self.repository.read_commit(self.root_commit).tree
        status, _headers, payload = self.json_get(f"/api/objects/{root_tree}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["type"], "tree")
        self.assertIn("README.md", payload["text"])
        self.assertIn("\t", payload["text"])

    def test_object_errors(self):
        status, _headers, payload = self.json_get("/api/objects/" + "z" * 40)
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get("/api/objects/ab")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        status, _headers, payload = self.json_get("/api/objects/" + "0" * 40)
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        status, _headers, payload = self.json_get("/api/objects/deadbeef")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")

    # -- static / SPA / HTTP semantics ------------------------------------

    def test_static_and_spa_fallback(self):
        status, headers, body = helpers.http_request(self.port, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("mygit test", body.decode("utf-8"))
        status, headers, body = helpers.http_request(self.port, "/commit/abcd123")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("mygit test", body.decode("utf-8"))
        status, headers, body = helpers.http_request(self.port, "/tree/HEAD?path=src")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])

        status, headers, body = helpers.http_request(self.port, "/assets/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["content-type"])
        self.assertIn(b"console.log('mygit')", body)
        self.assertIn("immutable", headers.get("cache-control", ""))

        status, headers, body = helpers.http_request(self.port, "/assets/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["content-type"])
        status, headers, body = helpers.http_request(self.port, "/logo.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", headers["content-type"])

        status, headers, body = helpers.http_request(self.port, "/assets/missing.js")
        self.assertEqual(status, 404)
        status, headers, body = helpers.http_request(self.port, "/nope.txt")
        self.assertEqual(status, 404)
        status, headers, body = helpers.http_request(self.port, "/../secret.txt")
        self.assertEqual(status, 404)
        status, headers, body = helpers.http_request(self.port, "/assets/..%2Fsecret.txt")
        self.assertEqual(status, 404)
        self.assertNotIn(b"top secret", body)

        # The API is never SPA-fallback.
        status, headers, payload = self.json_get("/api/does-not-exist")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")

    def test_methods_and_options(self):
        status, headers, body = helpers.http_request(
            self.port, "/api/repo", method="OPTIONS"
        )
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")
        # OPTIONS still advertises its methods, but carries no CORS headers by
        # default (no wildcard, no preflight headers).
        self.assertEqual(headers.get("allow"), "GET, OPTIONS")
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertNotIn("access-control-allow-methods", headers)
        self.assertNotIn("access-control-allow-headers", headers)
        self.assertNotIn("access-control-max-age", headers)

        status, headers, payload = helpers.http_json(
            self.port, "/api/repo", method="POST"
        )
        self.assertEqual(status, 405)
        self.assertEqual(payload["error"]["code"], "method_not_allowed")
        self.assertIn("GET", headers.get("allow", ""))
        self.assertNotIn("access-control-allow-origin", headers)

        status, headers, body = helpers.http_request(
            self.port, "/api/health", method="HEAD"
        )
        self.assertEqual(status, 405)
        self.assertIn("GET", headers.get("allow", ""))
        self.assertNotIn("access-control-allow-origin", headers)

        status, headers, body = helpers.http_request(self.port, "/", method="POST")
        self.assertEqual(status, 405)
        self.assertIn("GET", headers.get("allow", ""))
        self.assertNotIn("access-control-allow-origin", headers)

    def test_cors_headers_are_absent_by_default_and_for_foreign_origins(self):
        evil = {"Origin": "https://evil.example"}
        checks = (
            ("GET", "/api/health", 200),
            ("GET", "/api/repo", 200),
            ("GET", "/", 200),
            ("GET", "/api/commits/nope", 404),
            ("GET", "/api/commits?limit=0", 400),
            ("GET", "/api/does-not-exist", 404),
            ("POST", "/api/repo", 405),
            ("POST", "/", 405),
            ("OPTIONS", "/api/repo", 204),
        )
        for request_headers in (None, evil):
            for method, path, expected in checks:
                with self.subTest(origin=request_headers, method=method, path=path):
                    status, headers, _body = helpers.http_request(
                        self.port, path, method=method, headers=request_headers
                    )
                    self.assertEqual(status, expected)
                    for name in (
                        "access-control-allow-origin",
                        "access-control-allow-methods",
                        "access-control-allow-headers",
                        "access-control-max-age",
                    ):
                        self.assertNotIn(name, headers)
                    self.assertNotIn("vary", headers)
                    if expected == 405 or (method == "OPTIONS" and path.startswith("/api")):
                        self.assertIn("GET", headers.get("allow", ""))
                        self.assertIn("OPTIONS", headers.get("allow", ""))
        # Non-/api OPTIONS remains 204 for both absent and foreign origins.
        for request_headers in (None, evil):
            status, headers, body = helpers.http_request(
                self.port, "/", method="OPTIONS", headers=request_headers
            )
            self.assertEqual(status, 204)
            self.assertEqual(body, b"")
            self.assertNotIn("access-control-allow-origin", headers)
            self.assertNotIn("vary", headers)

    def test_unknown_api_route(self):
        for path in ("/api", "/api/", "/api/commits/a/b/c", "/api/tree", "/api/objects"):
            status, headers, payload = self.json_get(path)
            self.assertEqual(status, 404, path)
            self.assertEqual(payload["error"]["code"], "not_found")
            self.assertEqual(headers["content-type"], "application/json; charset=utf-8")


class MissingFrontendTests(unittest.TestCase):
    def test_missing_dist_returns_503_for_pages_but_api_still_works(self):
        with tempfile.TemporaryDirectory(prefix="mygit-nodist-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            helpers.run_cli(repo, "init")
            helpers.write_text(repo / "a.txt", "a\n")
            helpers.run_cli(repo, "add", ".")
            helpers.run_cli(repo, "commit", "-m", "init", extra_env=helpers.commit_date(15))
            repository = Repository.open(repo)
            server, port = helpers.start_server(repository, frontend_dir=Path(tmp) / "no-dist")
            try:
                status, headers, body = helpers.http_request(port, "/")
                self.assertEqual(status, 503)
                self.assertIn("npm run build", body.decode("utf-8"))
                status, _headers, payload = helpers.http_json(port, "/api/health")
                self.assertEqual(status, 200)
                self.assertEqual(payload["status"], "ok")
                status, _headers, payload = helpers.http_json(port, "/api/commits")
                self.assertEqual(status, 200)
                self.assertEqual(payload["total"], 1)
            finally:
                helpers.stop_server(server)


class EmptyRepoWebTests(unittest.TestCase):
    def test_unborn_repo_responses(self):
        with tempfile.TemporaryDirectory(prefix="mygit-webr-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            helpers.run_cli(repo, "init")
            repository = Repository.open(repo)
            server, port = helpers.start_server(repository, frontend_dir=Path(tmp) / "no-dist")
            try:
                status, _headers, payload = helpers.http_json(port, "/api/repo")
                self.assertEqual(status, 200)
                self.assertEqual(
                    payload["head"],
                    {"branch": "main", "commit": None, "detached": False, "unborn": True},
                )
                self.assertEqual(payload["branches"], [])
                self.assertEqual(payload["tags"], [])
                status, _headers, payload = helpers.http_json(port, "/api/commits")
                self.assertEqual(status, 200)
                self.assertEqual(
                    payload,
                    {"branch": "main", "head": None, "total": 0, "limit": 50, "has_more": False, "commits": []},
                )
                status, _headers, payload = helpers.http_json(port, "/api/commits/HEAD")
                self.assertEqual(status, 404)
                self.assertEqual(payload["error"]["code"], "not_found")
            finally:
                helpers.stop_server(server)


if __name__ == "__main__":
    unittest.main()
