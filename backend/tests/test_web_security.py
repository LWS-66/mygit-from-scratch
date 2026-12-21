"""Host validation and per-process API token tests for the local Web server."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.repo import Repository


class WebSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="mygit-web-sec-")
        root = Path(cls._tmp.name)
        repo_path = root / "repo"
        repo_path.mkdir()
        helpers.run_cli(repo_path, "init")
        helpers.write_text(repo_path / "private-source.txt", "do not leak through rebinding\n")
        helpers.run_cli(repo_path, "add", ".")
        helpers.run_cli(
            repo_path, "commit", "-m", "initial", extra_env=helpers.commit_date(15)
        )
        cls.dist = root / "dist"
        (cls.dist / "assets").mkdir(parents=True)
        helpers.write_text(
            cls.dist / "index.html",
            "<!doctype html><html><head><title>mygit security</title></head>"
            '<body><div id="root"></div></body></html>',
        )
        helpers.write_text(cls.dist / "assets" / "app.js", "console.log('safe asset');\n")
        cls.repository = Repository.open(repo_path)
        cls.server, cls.port = helpers.start_server(cls.repository, frontend_dir=cls.dist)

    @classmethod
    def tearDownClass(cls):
        helpers.stop_server(cls.server)
        cls._tmp.cleanup()

    def raw(self, path, *, headers=None, method="GET"):
        return helpers.http_request(self.port, path, method=method, headers=headers, auth=False)

    def test_session_endpoint_issues_random_token_and_index_embeds_only_it(self):
        status, _headers, body = self.raw("/")
        page = body.decode("utf-8")
        self.assertIn('<meta name="mygit-api-token"', page)
        self.assertIn(self.server.api_token, page)

        status, headers, payload = helpers.http_json(self.port, "/api/session", auth=False)
        self.assertEqual(status, 200)
        self.assertEqual(set(payload), {"token"})
        self.assertEqual(payload["token"], self.server.api_token)
        self.assertGreaterEqual(len(payload["token"]), 32)
        self.assertEqual(headers.get("cache-control"), "no-store")

        status, headers, body = self.raw("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        status, headers, body = self.raw("/assets/app.js")
        self.assertEqual(status, 200)
        self.assertNotIn(self.server.api_token.encode(), body)
        self.assertIn("immutable", headers.get("cache-control", ""))

    def test_each_server_process_gets_a_different_token(self):
        other, other_port = helpers.start_server(self.repository, frontend_dir=self.dist)
        try:
            self.assertNotEqual(other.api_token, self.server.api_token)
            status, _headers, payload = helpers.http_json(other_port, "/api/session", auth=False)
            self.assertEqual(status, 200)
            self.assertEqual(payload["token"], other.api_token)
        finally:
            helpers.stop_server(other)

    def test_api_requires_token_and_does_not_leak_repository_data(self):
        for path in ("/api/repo", "/api/health", "/api/commits", "/api/session/extra"):
            for headers in (None, {"X-Mygit-Token": "wrong-token"}):
                with self.subTest(path=path, headers=headers):
                    status, response_headers, body = self.raw(path, headers=headers)
                    self.assertEqual(status, 403)
                    self.assertEqual(response_headers["content-type"], "application/json; charset=utf-8")
                    self.assertIn(b"forbidden", body)
                    self.assertNotIn(b"private-source", body)
                    self.assertNotIn(self.server.api_token.encode(), body)
        # A non-GET method stays read-only even without a token.
        status, _headers, _body = self.raw("/api/repo", method="POST")
        self.assertEqual(status, 405)
        # CORS preflight is side-effect-free and requires no token.
        status, _headers, body = self.raw("/api/repo", method="OPTIONS")
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")

    def test_valid_token_and_loopback_host_are_accepted(self):
        token = self.server.api_token
        headers = {"Host": f"localhost:{self.port}", "X-Mygit-Token": token}
        status, _response_headers, payload = helpers.http_json(
            self.port, "/api/repo", headers=headers, auth=False
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["name"], "repo")

        mixed_case = {"Host": f"LOCALHOST.:{self.port}", "X-Mygit-Token": token}
        status, _response_headers, _payload = helpers.http_json(
            self.port, "/api/health", headers=mixed_case, auth=False
        )
        self.assertEqual(status, 200)

    def test_rebinding_host_is_rejected_even_with_a_valid_token(self):
        token = self.server.api_token
        hostile_hosts = (
            "evil.example",
            f"evil.example:{self.port}",
            f"127.0.0.1.evil.example:{self.port}",
            f"localhost.evil.example:{self.port}",
            f"127.0.0.1:{self.port + 1}",
            f"evil.example@127.0.0.1:{self.port}",
            f"127.0.0.1:{self.port}@evil.example",
            f"127.0.0.1:bad",
        )
        for host in hostile_hosts:
            headers = {"Host": host, "X-Mygit-Token": token}
            for path in ("/", "/api/session", "/api/repo"):
                with self.subTest(host=host, path=path):
                    status, response_headers, body = self.raw(path, headers=headers)
                    self.assertEqual(status, 403)
                    self.assertNotIn(self.server.api_token.encode(), body)
                    self.assertNotIn(b"private-source", body)
                    self.assertNotIn("access-control-allow-origin", response_headers)

    def test_ipv6_loopback_host_helper_is_normalized(self):
        from mygit.web import _host_header_allowed

        self.assertTrue(_host_header_allowed(self.server, f"[::1]:{self.port}"))
        self.assertTrue(_host_header_allowed(self.server, f"[0:0:0:0:0:0:0:1]:{self.port}"))
        self.assertFalse(_host_header_allowed(self.server, f"[::ffff:127.0.0.1]:{self.port}"))
        self.assertFalse(_host_header_allowed(self.server, f"[::1]:{self.port + 1}"))
        self.assertFalse(_host_header_allowed(self.server, None))


if __name__ == "__main__":
    unittest.main()
