"""Regression tests for ref resolution, cat-file tags, mode/newline diffs and CORS.

Covers P1-3 (CORS allowlist), P1-6 (``cat-file`` on annotated tags) and P2-7
(mode-only patches / trailing-newline handling) from HANDOFF.md.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit import cli as cli_mod
from mygit import web as web_mod
from mygit.diff import make_patch
from mygit.errors import AmbiguousHash, InvalidRequest, NotFound
from mygit.objects import object_hash
from mygit.repo import Repository


class RepoFixture(unittest.TestCase):
    """A mygit repo with one commit plus helpers for manual refs/tag objects."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-refs-")
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        helpers.run_cli(self.repo, "init")
        helpers.write_text(self.repo / "a.txt", "alpha\n")
        helpers.run_cli(self.repo, "add", ".")
        helpers.run_cli(
            self.repo, "commit", "-m", "initial", extra_env=helpers.commit_date(15)
        )
        self.repository = Repository.open(self.repo)
        self.first = self.repository.refs.resolve_commit("HEAD")

    def tearDown(self):
        self._tmp.cleanup()

    def write_ref(self, refname: str, sha: str) -> None:
        helpers.write_text(self.repo / ".git" / refname, sha + "\n")

    def write_tag(
        self,
        name: str,
        target: str,
        *,
        target_type: str = "commit",
        message: str = "tag message",
    ) -> str:
        """Write a real annotated-tag object plus its ``refs/tags/<name>`` ref."""
        data = (
            f"object {target}\n"
            f"type {target_type}\n"
            f"tag {name}\n"
            "tagger kirito <kirito@example.com> 1797661800 +0800\n"
            "\n"
            f"{message}\n"
        ).encode("utf-8")
        sha = self.repository.store.write_object("tag", data)
        self.write_ref(f"refs/tags/{name}", sha)
        return sha


class RefResolutionTests(RepoFixture):
    def test_resolve_ref_object_returns_direct_targets(self):
        annotated = self.write_tag("v1", self.first)
        outer = self.write_tag("outer", annotated, target_type="tag")
        self.write_ref("refs/tags/light", self.first)
        refs = self.repository.refs
        expected = {
            "HEAD": self.first,
            "main": self.first,
            "refs/heads/main": self.first,
            "light": self.first,
            "refs/tags/light": self.first,
            "v1": annotated,
            "refs/tags/v1": annotated,
            "outer": outer,
            "refs/tags/outer": outer,
            self.first: self.first,
            self.first[:8]: self.first,
            annotated: annotated,
            annotated[:10]: annotated,
            outer[:10]: outer,
        }
        for rev, target in expected.items():
            with self.subTest(rev=rev):
                self.assertEqual(refs.resolve_ref_object(rev), target)

    def test_resolve_commit_peels_annotated_tags(self):
        annotated = self.write_tag("v1", self.first)
        outer = self.write_tag("outer", annotated, target_type="tag")
        self.write_ref("refs/tags/light", self.first)
        refs = self.repository.refs
        revs = (
            "HEAD",
            "main",
            "refs/heads/main",
            "light",
            "refs/tags/light",
            "v1",
            "refs/tags/v1",
            "outer",
            "refs/tags/outer",
            self.first,
            self.first[:8],
            annotated,
            annotated[:10],
            outer,
            outer[:10],
        )
        for rev in revs:
            with self.subTest(rev=rev):
                self.assertEqual(refs.resolve_commit(rev), self.first)
        # Consumers of resolve_commit keep working with tag names.
        self.assertEqual(self.repository.commit_detail("outer")["hash"], self.first)
        self.assertEqual(self.repository.commits(branch="v1")["head"], self.first)
        self.assertEqual(self.repository.tree_listing("outer")["rev"], self.first)

    def test_log_diff_and_checkout_still_peel_annotated_tags(self):
        # Build a small history: first -> second (tagged) -> third.
        helpers.write_text(self.repo / "a.txt", "beta\n")
        helpers.run_cli(self.repo, "add", ".")
        helpers.run_cli(
            self.repo, "commit", "-m", "second", extra_env=helpers.commit_date(16)
        )
        second = self.repository.refs.resolve_commit("HEAD")
        annotated = self.write_tag("v1", second, message="release second")

        helpers.write_text(self.repo / "a.txt", "gamma\n")
        helpers.run_cli(self.repo, "add", ".")
        helpers.run_cli(
            self.repo, "commit", "-m", "third", extra_env=helpers.commit_date(17)
        )
        third = self.repository.refs.resolve_commit("HEAD")

        log = helpers.run_cli(self.repo, "log", "--oneline").stdout
        self.assertIn("third", log)
        self.assertIn("second", log)

        # `diff <tag>` compares the peeled commit with the working tree.
        diff = helpers.run_cli(self.repo, "diff", "v1").stdout
        self.assertIn("-beta\n", diff)
        self.assertIn("+gamma\n", diff)
        self.assertEqual(self.repository.refs.resolve_commit("v1"), second)

        # `checkout <tag>` detaches at the peeled commit (not the tag object).
        checkout = helpers.run_cli(self.repo, "checkout", "v1").stdout
        self.assertIn("HEAD is now at", checkout)
        state = Repository.open(self.repo).refs.head()
        self.assertTrue(state.detached)
        self.assertEqual(state.commit, second)
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "beta\n")
        detached_log = helpers.run_cli(self.repo, "log", "--oneline").stdout
        self.assertIn("second", detached_log)
        self.assertNotIn("third", detached_log)

        helpers.run_cli(self.repo, "checkout", "main")
        state = Repository.open(self.repo).refs.head()
        self.assertFalse(state.detached)
        self.assertEqual(state.branch, "main")
        self.assertEqual(state.commit, third)
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "gamma\n")
        # The tag still resolves to its own tag object for cat-file.
        self.assertEqual(
            helpers.run_cli(self.repo, "cat-file", "-t", "v1").stdout.strip(), "tag"
        )
        self.assertEqual(self.repository.refs.resolve_ref_object("v1"), annotated)

    def test_branch_precedence_and_non_commit_refs(self):
        annotated = self.write_tag("same", self.first)
        self.write_ref("refs/heads/same", self.first)
        refs = self.repository.refs
        # A branch shadows a tag with the same short name.
        self.assertEqual(refs.resolve_ref_object("same"), self.first)
        self.assertEqual(refs.resolve_commit("same"), self.first)
        self.assertEqual(refs.resolve_ref_object("refs/tags/same"), annotated)
        self.assertEqual(refs.resolve_commit("refs/tags/same"), self.first)

        # Tags may point at non-commit objects: resolvable as objects, never commits.
        blob = self.repository.store.write_object("blob", b"not a commit\n")
        blob_tag = self.write_tag("blobtag", blob, target_type="blob")
        self.assertEqual(refs.resolve_ref_object("blobtag"), blob_tag)
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_commit("blobtag")
        self.assertIn("does not point to a commit", ctx.exception.message)

        # A branch pointing at a non-commit object is not rescued by a same-named tag.
        self.write_ref("refs/heads/shadow", blob)
        self.write_ref("refs/tags/shadow", self.first)
        self.assertEqual(refs.resolve_ref_object("shadow"), blob)
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_commit("shadow")
        self.assertIn("does not point to a commit", ctx.exception.message)
        self.assertEqual(refs.resolve_commit("refs/tags/shadow"), self.first)

    def test_resolve_ref_object_errors_match_resolve_commit(self):
        refs = self.repository.refs
        for bad in ("", "   "):
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidRequest) as ctx:
                    refs.resolve_ref_object(bad)
                self.assertIn("must not be empty", ctx.exception.message)
                with self.assertRaises(InvalidRequest):
                    refs.resolve_commit(bad)
        with self.assertRaises(InvalidRequest):
            refs.resolve_ref_object(None)  # type: ignore[arg-type]

        with self.assertRaises(NotFound) as ctx:
            refs.resolve_ref_object("nope")
        self.assertEqual(ctx.exception.message, "Revision 'nope' not found")
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_ref_object("refs/heads/nope")
        self.assertEqual(ctx.exception.message, "Revision 'refs/heads/nope' not found")
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_ref_object("deadbeef")
        self.assertEqual(ctx.exception.message, "Commit 'deadbeef' not found")
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_ref_object("0" * 40)
        self.assertEqual(ctx.exception.message, f"Commit '{'0' * 40}' not found")
        with self.assertRaises(InvalidRequest) as ctx:
            refs.resolve_ref_object("abc")
        self.assertIn("at least 4", ctx.exception.message)

        # resolve_commit reports the same errors for the same inputs.
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_commit("nope")
        self.assertEqual(ctx.exception.message, "Revision 'nope' not found")
        with self.assertRaises(NotFound) as ctx:
            refs.resolve_commit("deadbeef")
        self.assertEqual(ctx.exception.message, "Commit 'deadbeef' not found")
        with self.assertRaises(InvalidRequest):
            refs.resolve_commit("abc")

    def test_resolve_ref_object_ambiguous_prefix(self):
        seen: dict[str, bytes] = {}
        ambiguous_prefix = None
        for index in range(200_000):
            data = f"collision probe {index}\n".encode("utf-8")
            candidate = object_hash("blob", data)[:4]
            if candidate in seen:
                self.repository.store.write_object("blob", seen[candidate])
                self.repository.store.write_object("blob", data)
                ambiguous_prefix = candidate
                break
            seen[candidate] = data
        self.assertIsNotNone(ambiguous_prefix)
        refs = self.repository.refs
        with self.assertRaises(AmbiguousHash) as ctx:
            refs.resolve_ref_object(ambiguous_prefix)
        self.assertEqual(ctx.exception.message, f"Ambiguous revision '{ambiguous_prefix}'")
        with self.assertRaises(AmbiguousHash) as ctx:
            refs.resolve_commit(ambiguous_prefix)
        self.assertEqual(ctx.exception.message, f"Ambiguous revision '{ambiguous_prefix}'")

    def test_head_direct_target_detached_and_unborn(self):
        refs = self.repository.refs
        # Detached at a commit.
        refs.write_head_detached(self.first)
        self.assertEqual(refs.resolve_ref_object("HEAD"), self.first)
        self.assertEqual(refs.resolve_commit("HEAD"), self.first)

        # Detached at an annotated tag object: HEAD's direct target is the tag.
        annotated = self.write_tag("v1", self.first)
        refs.write_head_detached(annotated)
        self.assertEqual(refs.resolve_ref_object("HEAD"), annotated)
        self.assertEqual(refs.resolve_commit("HEAD"), self.first)

        # A symbolic HEAD may point at a tag ref too; direct target stays unpeeled.
        helpers.write_text(self.repo / ".git" / "HEAD", "ref: refs/tags/v1\n")
        self.assertEqual(refs.resolve_ref_object("HEAD"), annotated)
        self.assertEqual(refs.resolve_commit("HEAD"), self.first)

        # Unborn HEAD: both resolvers keep the existing not-found message.
        with tempfile.TemporaryDirectory(prefix="mygit-unborn-") as tmp:
            empty_repo = Path(tmp) / "repo"
            empty_repo.mkdir()
            helpers.run_cli(empty_repo, "init")
            empty = Repository.open(empty_repo)
            for method in (empty.refs.resolve_ref_object, empty.refs.resolve_commit):
                with self.subTest(method=method.__name__):
                    with self.assertRaises(NotFound) as ctx:
                        method("HEAD")
                    self.assertEqual(ctx.exception.message, "HEAD does not point to a commit yet")


class CatFileTagTests(RepoFixture):
    def test_annotated_lightweight_and_nested_tags(self):
        annotated = self.write_tag("v1", self.first, message="annotated v1 标签")
        outer = self.write_tag(
            "outer", annotated, target_type="tag", message="outer tag"
        )
        self.write_ref("refs/tags/light", self.first)
        commit_raw = helpers.run_cli(self.repo, "cat-file", "-p", self.first).stdout
        annotated_raw = helpers.run_cli(self.repo, "cat-file", "-p", annotated).stdout
        outer_raw = helpers.run_cli(self.repo, "cat-file", "-p", outer).stdout

        expected_annotated = (
            f"object {self.first}\n"
            "type commit\n"
            "tag v1\n"
            "tagger kirito <kirito@example.com> 1797661800 +0800\n"
            "\n"
            "annotated v1 标签\n"
        )
        self.assertEqual(annotated_raw, expected_annotated)
        self.assertIn(f"object {annotated}\n", outer_raw)
        self.assertIn("type tag\n", outer_raw)

        for rev in ("v1", "refs/tags/v1", annotated, annotated[:10]):
            with self.subTest(rev=rev):
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-t", rev).stdout.strip(),
                    "tag",
                )
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-p", rev).stdout,
                    expected_annotated,
                )
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-s", rev).stdout.strip(),
                    str(len(expected_annotated.encode("utf-8"))),
                )
        # The tag message contains non-ASCII text: -s counts UTF-8 bytes, not chars.
        self.assertNotEqual(
            len(expected_annotated.encode("utf-8")), len(expected_annotated)
        )

        for rev in ("outer", "refs/tags/outer", outer, outer[:10]):
            with self.subTest(rev=rev):
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-t", rev).stdout.strip(),
                    "tag",
                )
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-p", rev).stdout, outer_raw
                )
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-s", rev).stdout.strip(),
                    str(len(outer_raw.encode("utf-8"))),
                )

        for rev in ("light", "refs/tags/light"):
            with self.subTest(rev=rev):
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-t", rev).stdout.strip(),
                    "commit",
                )
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-p", rev).stdout, commit_raw
                )

        for rev in ("HEAD", "main", "refs/heads/main"):
            with self.subTest(rev=rev):
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-t", rev).stdout.strip(),
                    "commit",
                )
                self.assertEqual(
                    helpers.run_cli(self.repo, "cat-file", "-p", rev).stdout, commit_raw
                )

    def test_unknown_and_too_short_names_fail_cleanly(self):
        missing = helpers.run_cli(self.repo, "cat-file", "-p", "nope", check=False)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("Revision 'nope' not found", missing.stderr)
        self.assertNotIn("Invalid object hash", missing.stderr)

        missing_ref = helpers.run_cli(
            self.repo, "cat-file", "-p", "refs/heads/nope", check=False
        )
        self.assertEqual(missing_ref.returncode, 1)
        self.assertIn("Revision 'refs/heads/nope' not found", missing_ref.stderr)

        too_short = helpers.run_cli(self.repo, "cat-file", "-p", "ab", check=False)
        self.assertEqual(too_short.returncode, 1)
        self.assertIn("hexadecimal", too_short.stderr)

        missing_hash = helpers.run_cli(
            self.repo, "cat-file", "-p", "0" * 40, check=False
        )
        self.assertEqual(missing_hash.returncode, 1)
        self.assertIn("not found", missing_hash.stderr)


class DiffModeEndToEndTests(unittest.TestCase):
    PATCH = "diff --git a/script.sh b/script.sh\nold mode 100644\nnew mode 100755\n"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-diffmode-")
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        helpers.run_cli(self.repo, "init")
        helpers.write_text(self.repo / "script.sh", "#!/bin/sh\necho hi\n")
        helpers.run_cli(self.repo, "add", ".")
        helpers.run_cli(
            self.repo, "commit", "-m", "add script", extra_env=helpers.commit_date(15)
        )
        self.repository = Repository.open(self.repo)
        self.base = self.repository.refs.resolve_commit("HEAD")

    def tearDown(self):
        self._tmp.cleanup()

    def _set_index_mode(self, path: str, mode: str) -> None:
        index = self.repository.load_index()
        entry = index.entries[path]
        index.set_entry(path, mode, entry.hash)
        index.save()

    def _head(self) -> str:
        return self.repository.refs.resolve_commit("HEAD")

    def test_mode_only_staged_diff_commit_detail_and_api(self):
        # Construct a mode-only change without relying on chmod (Windows-safe).
        self._set_index_mode("script.sh", "100755")
        staged = helpers.run_cli(self.repo, "diff", "--staged").stdout
        self.assertEqual(staged, self.PATCH)
        self.assertNotIn("@@", staged)
        self.assertNotIn("--- ", staged)
        self.assertNotIn("+++ ", staged)

        helpers.run_cli(
            self.repo,
            "commit",
            "-m",
            "chmod +x script.sh",
            extra_env=helpers.commit_date(16),
        )
        head = self._head()
        self.assertNotEqual(head, self.base)
        base_flat = self.repository.flat_tree(self.repository.read_commit(self.base).tree)
        head_flat = self.repository.flat_tree(self.repository.read_commit(head).tree)
        self.assertEqual(base_flat["script.sh"][0], "100644")
        self.assertEqual(head_flat["script.sh"][0], "100755")
        self.assertEqual(base_flat["script.sh"][1], head_flat["script.sh"][1])
        self.assertEqual(helpers.run_cli(self.repo, "diff", "--staged").stdout, "")

        detail = self.repository.commit_detail(head)
        self.assertEqual([item["path"] for item in detail["files"]], ["script.sh"])
        item = detail["files"][0]
        self.assertEqual(item["status"], "modified")
        self.assertEqual((item["additions"], item["deletions"]), (0, 0))
        self.assertFalse(item["binary"])
        self.assertEqual(item["old_hash"], item["new_hash"])
        self.assertEqual(
            detail["stats"], {"files_changed": 1, "insertions": 0, "deletions": 0}
        )

        server, port = helpers.start_server(
            self.repository, frontend_dir=self.root / "no-dist"
        )
        try:
            status, _headers, api_detail = helpers.http_json(
                port, f"/api/commits/{head}"
            )
            self.assertEqual(status, 200)
            self.assertEqual([f["path"] for f in api_detail["files"]], ["script.sh"])
            self.assertEqual(api_detail["files"][0]["status"], "modified")
            self.assertEqual(
                (
                    api_detail["files"][0]["additions"],
                    api_detail["files"][0]["deletions"],
                ),
                (0, 0),
            )
            self.assertEqual(
                api_detail["stats"],
                {"files_changed": 1, "insertions": 0, "deletions": 0},
            )

            status, _headers, diff = helpers.http_json(
                port, f"/api/commits/{head}/diff?path=script.sh"
            )
            self.assertEqual(status, 200)
            self.assertEqual(diff["path"], "script.sh")
            self.assertEqual(diff["status"], "modified")
            self.assertFalse(diff["binary"])
            self.assertFalse(diff["truncated"])
            self.assertEqual((diff["additions"], diff["deletions"]), (0, 0))
            self.assertEqual(diff["patch"], self.PATCH)
        finally:
            helpers.stop_server(server)

        if helpers.git_available():
            ls_tree = helpers.run_git(self.repo, "ls-tree", head, "--", "script.sh").stdout
            self.assertTrue(ls_tree.startswith("100755 blob "), ls_tree)
            git_diff = helpers.run_git(
                self.repo, "diff", self.base, head, "--", "script.sh"
            ).stdout
            self.assertEqual(git_diff, self.PATCH)
            fsck = helpers.run_git(self.repo, "fsck")
            self.assertEqual(fsck.stderr.strip(), "")

    def test_mode_and_content_change_commit_and_api(self):
        # Make the staged entry both executable and edited.
        self._set_index_mode("script.sh", "100755")
        helpers.write_text(self.repo / "script.sh", "#!/bin/sh\necho bye\n")
        helpers.run_cli(self.repo, "add", "script.sh")
        self._set_index_mode("script.sh", "100755")

        staged = helpers.run_cli(self.repo, "diff", "--staged").stdout
        self.assertIn(
            "diff --git a/script.sh b/script.sh\n"
            "old mode 100644\n"
            "new mode 100755\n"
            "--- a/script.sh\n"
            "+++ b/script.sh\n",
            staged,
        )
        self.assertIn("@@ -1,2 +1,2 @@\n #!/bin/sh\n-echo hi\n+echo bye\n", staged)
        self.assertNotIn("\\ No newline at end of file", staged)

        helpers.run_cli(
            self.repo,
            "commit",
            "-m",
            "update script content and mode",
            extra_env=helpers.commit_date(17),
        )
        head = self._head()
        detail = self.repository.commit_detail(head)
        item = detail["files"][0]
        self.assertEqual(item["status"], "modified")
        self.assertEqual((item["additions"], item["deletions"]), (1, 1))
        self.assertNotEqual(item["old_hash"], item["new_hash"])

        server, port = helpers.start_server(
            self.repository, frontend_dir=self.root / "no-dist"
        )
        try:
            status, _headers, diff = helpers.http_json(
                port, f"/api/commits/{head}/diff?path=script.sh"
            )
            self.assertEqual(status, 200)
            self.assertEqual((diff["additions"], diff["deletions"]), (1, 1))
            self.assertIn("old mode 100644\nnew mode 100755\n", diff["patch"])
            self.assertIn("-echo hi\n+echo bye\n", diff["patch"])
        finally:
            helpers.stop_server(server)

        if helpers.git_available():
            # Real git inserts an `index` line; the API contract omits it.
            git_diff = helpers.run_git(
                self.repo, "diff", self.base, head, "--", "script.sh"
            ).stdout
            git_without_index = "".join(
                line for line in git_diff.splitlines(keepends=True) if not line.startswith("index ")
            )
            self.assertEqual(staged, git_without_index)

    def test_trailing_newline_change_via_cli_and_api(self):
        helpers.write_text(self.repo / "script.sh", "#!/bin/sh\necho hi")
        worktree_diff = helpers.run_cli(self.repo, "diff").stdout
        expected_hunk = (
            "@@ -1,2 +1,2 @@\n"
            " #!/bin/sh\n"
            "-echo hi\n"
            "+echo hi\n"
            "\\ No newline at end of file\n"
        )
        self.assertIn(expected_hunk, worktree_diff)
        self.assertEqual(worktree_diff.count("\\ No newline at end of file"), 1)

        helpers.run_cli(self.repo, "add", "script.sh")
        staged = helpers.run_cli(self.repo, "diff", "--staged").stdout
        self.assertEqual(worktree_diff, staged)

        helpers.run_cli(
            self.repo,
            "commit",
            "-m",
            "drop trailing newline",
            extra_env=helpers.commit_date(17),
        )
        head = self._head()
        detail = self.repository.commit_detail(head)
        item = detail["files"][0]
        self.assertEqual(item["status"], "modified")
        self.assertEqual((item["additions"], item["deletions"]), (1, 1))

        server, port = helpers.start_server(
            self.repository, frontend_dir=self.root / "no-dist"
        )
        try:
            status, _headers, diff = helpers.http_json(
                port, f"/api/commits/{head}/diff?path=script.sh"
            )
            self.assertEqual(status, 200)
            self.assertEqual((diff["additions"], diff["deletions"]), (1, 1))
            self.assertEqual(diff["patch"], staged)
            self.assertIn("\\ No newline at end of file\n", diff["patch"])
        finally:
            helpers.stop_server(server)

        if helpers.git_available():
            git_diff = helpers.run_git(
                self.repo, "diff", self.base, head, "--", "script.sh"
            ).stdout
            git_without_index = "".join(
                line for line in git_diff.splitlines(keepends=True) if not line.startswith("index ")
            )
            self.assertEqual(staged, git_without_index)

    @unittest.skipIf(
        os.name == "nt",
        "POSIX executable bits are not available on Windows; mode-only changes are covered via manual index modes",
    )
    def test_posix_chmod_mode_change(self):
        script = self.repo / "script.sh"
        os.chmod(script, 0o755)
        helpers.run_cli(self.repo, "add", "script.sh")
        index = self.repository.load_index()
        self.assertEqual(index.entries["script.sh"].mode, "100755")
        staged = helpers.run_cli(self.repo, "diff", "--staged").stdout
        self.assertEqual(staged, self.PATCH)
        self.assertNotIn("@@", staged)

        helpers.run_cli(
            self.repo,
            "commit",
            "-m",
            "make script executable",
            extra_env=helpers.commit_date(16),
        )
        head = self._head()
        if helpers.git_available():
            self.assertEqual(
                helpers.run_git(
                    self.repo, "diff", self.base, head, "--", "script.sh"
                ).stdout,
                self.PATCH,
            )
            ls_tree = helpers.run_git(self.repo, "ls-tree", head, "--", "script.sh").stdout
            self.assertTrue(ls_tree.startswith("100755 blob "), ls_tree)


@unittest.skipUnless(helpers.git_available(), "git binary is required to cross-check diffs")
class DiffRealGitComparisonTests(unittest.TestCase):
    @staticmethod
    def _git_repo(tmp: str, files: dict[str, bytes]) -> Path:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        helpers.run_git(repo, "init", "-b", "main")
        for rel, data in files.items():
            helpers.write_bytes(repo / rel, data)
        helpers.run_git(repo, "add", ".")
        helpers.run_git(
            repo, "commit", "-m", "base", extra_env=helpers.commit_date(15)
        )
        return repo

    @staticmethod
    def _strip_index_line(diff_text: str) -> str:
        return "".join(
            line for line in diff_text.splitlines(keepends=True) if not line.startswith("index ")
        )

    def test_patches_and_numstat_match_real_git(self):
        modified_cases = (
            ("trailing-newline-removed", b"a\nb\n", b"a\nb"),
            ("trailing-newline-added", b"a\nb", b"a\nb\n"),
            ("both-sides-no-newline", b"a\nb", b"a\nc"),
            ("context-line-no-newline", b"a\nb", b"A\nb"),
            ("plain-change", b"one\ntwo\nthree\n", b"one\nTWO\nthree\nfour\n"),
            ("old-no-newline-new-extra", b"a\nb", b"a\nb\nc\n"),
            ("new-no-newline-extra-line", b"a\nb\n", b"a\nb\nc"),
            ("only-newline-added", b"a\nb", b"a\nb\n"),
            ("old-no-newline-multi", b"x\na\nb", b"x\na\nc\n"),
        )
        for name, old, new in modified_cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory(
                prefix="mygit-diffgit-"
            ) as tmp:
                repo = self._git_repo(tmp, {"f.txt": old})
                helpers.write_bytes(repo / "f.txt", new)
                git_diff = self._strip_index_line(
                    helpers.run_git(repo, "diff", "--", "f.txt").stdout
                )
                numstat = helpers.run_git(
                    repo, "diff", "--numstat", "--", "f.txt"
                ).stdout.split()
                ours = make_patch(old, new, "f.txt", old_mode="100644", new_mode="100644")
                self.assertEqual(ours.patch, git_diff, name)
                self.assertFalse(ours.truncated, name)
                self.assertFalse(ours.binary, name)
                self.assertEqual(
                    (ours.additions, ours.deletions),
                    (int(numstat[0]), int(numstat[1])),
                    name,
                )

        # Added file whose last line has no trailing newline.
        with self.subTest(case="added-no-newline"), tempfile.TemporaryDirectory(
            prefix="mygit-diffgit-"
        ) as tmp:
            repo = self._git_repo(tmp, {"a.txt": b"base\n"})
            helpers.write_bytes(repo / "new.txt", b"one\ntwo")
            helpers.run_git(repo, "add", "new.txt")
            git_diff = self._strip_index_line(
                helpers.run_git(repo, "diff", "--cached", "--", "new.txt").stdout
            )
            numstat = helpers.run_git(
                repo, "diff", "--cached", "--numstat", "--", "new.txt"
            ).stdout.split()
            ours = make_patch(None, b"one\ntwo", "new.txt", new_mode="100644")
            self.assertEqual(ours.patch, git_diff)
            self.assertEqual(
                (ours.additions, ours.deletions), (int(numstat[0]), int(numstat[1]))
            )

        # Deleted file whose last line had no trailing newline.
        with self.subTest(case="deleted-no-newline"), tempfile.TemporaryDirectory(
            prefix="mygit-diffgit-"
        ) as tmp:
            repo = self._git_repo(tmp, {"old.txt": b"one\ntwo"})
            (repo / "old.txt").unlink()
            git_diff = self._strip_index_line(
                helpers.run_git(repo, "diff", "--", "old.txt").stdout
            )
            numstat = helpers.run_git(repo, "diff", "--numstat", "--", "old.txt").stdout.split()
            ours = make_patch(b"one\ntwo", None, "old.txt", old_mode="100644")
            self.assertEqual(ours.patch, git_diff)
            self.assertEqual(
                (ours.additions, ours.deletions), (int(numstat[0]), int(numstat[1]))
            )


class CorsPolicyTests(unittest.TestCase):
    ALLOWED = ("http://127.0.0.1:5173", "http://localhost:5173")
    EVIL = "https://evil.example"
    CORS_HEADERS = (
        "access-control-allow-origin",
        "access-control-allow-methods",
        "access-control-allow-headers",
        "access-control-max-age",
    )

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="mygit-cors-")
        root = Path(cls._tmp.name)
        cls.repo = root / "repo"
        cls.repo.mkdir()
        helpers.run_cli(cls.repo, "init")
        helpers.write_text(cls.repo / "a.txt", "alpha\n")
        helpers.run_cli(cls.repo, "add", ".")
        helpers.run_cli(
            cls.repo, "commit", "-m", "initial", extra_env=helpers.commit_date(15)
        )
        cls.dist = root / "dist"
        cls.dist.mkdir()
        helpers.write_text(cls.dist / "index.html", "<!doctype html><title>cors</title>")
        cls.repository = Repository.open(cls.repo)

        # Default server: no allowlist configured (environment cleared for determinism).
        with mock.patch.dict(os.environ, {"MYGIT_CORS_ORIGINS": ""}):
            cls.default_server, cls.default_port = helpers.start_server(
                cls.repository, frontend_dir=cls.dist
            )
        cls.allowed_server, cls.allowed_port = helpers.start_server(
            cls.repository, frontend_dir=cls.dist, allow_origins=list(cls.ALLOWED)
        )

    @classmethod
    def tearDownClass(cls):
        helpers.stop_server(cls.allowed_server)
        helpers.stop_server(cls.default_server)
        cls._tmp.cleanup()

    def assertNoCors(self, headers, label=""):
        for name in self.CORS_HEADERS:
            self.assertNotIn(
                name, headers, f"{label}: unexpected {name}={headers.get(name)!r}"
            )
        self.assertNotIn("vary", headers, f"{label}: unexpected Vary")

    def request(self, port, path, *, method="GET", origin=None):
        headers = {"Origin": origin} if origin is not None else None
        return helpers.http_request(port, path, method=method, headers=headers)

    # -- default policy ----------------------------------------------------

    def test_default_responses_have_no_cors_headers(self):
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
            ("OPTIONS", "/", 204),
        )
        for origin in (None, self.EVIL, "http://localhost:5173"):
            for method, path, expected in checks:
                with self.subTest(origin=origin, method=method, path=path):
                    status, headers, _body = self.request(
                        self.default_port, path, method=method, origin=origin
                    )
                    self.assertEqual(status, expected)
                    self.assertNoCors(headers)
                    if expected == 405 or (
                        method == "OPTIONS" and path.startswith("/api")
                    ):
                        self.assertIn("GET", headers.get("allow", ""))
                        self.assertIn("OPTIONS", headers.get("allow", ""))

    # -- allowlist hits ----------------------------------------------------

    def test_allowed_origin_is_echoed_on_success_error_and_405(self):
        checks = (
            ("GET", "/api/health", 200),
            ("GET", "/api/repo", 200),
            ("GET", "/", 200),
            ("GET", "/api/commits/nope", 404),
            ("GET", "/api/commits?limit=0", 400),
            ("POST", "/api/repo", 405),
            ("POST", "/", 405),
        )
        for origin in self.ALLOWED:
            for method, path, expected in checks:
                with self.subTest(origin=origin, method=method, path=path):
                    status, headers, _body = self.request(
                        self.allowed_port, path, method=method, origin=origin
                    )
                    self.assertEqual(status, expected)
                    self.assertEqual(headers.get("access-control-allow-origin"), origin)
                    self.assertEqual(headers.get("vary"), "Origin")
                    # Only preflight responses carry methods/headers/max-age.
                    self.assertNotIn("access-control-allow-methods", headers)
                    self.assertNotIn("access-control-allow-headers", headers)
                    self.assertNotIn("access-control-max-age", headers)
                    if method == "POST":
                        self.assertIn("GET", headers.get("allow", ""))
                        self.assertIn("OPTIONS", headers.get("allow", ""))

    def test_options_allowed_origin_returns_preflight_headers(self):
        for path in ("/api", "/api/repo", "/api/commits/HEAD"):
            with self.subTest(path=path):
                status, headers, body = self.request(
                    self.allowed_port,
                    path,
                    method="OPTIONS",
                    origin="http://127.0.0.1:5173",
                )
                self.assertEqual(status, 204)
                self.assertEqual(body, b"")
                self.assertEqual(
                    headers.get("access-control-allow-origin"),
                    "http://127.0.0.1:5173",
                )
                self.assertEqual(headers.get("vary"), "Origin")
                self.assertEqual(headers.get("access-control-allow-methods"), "GET, OPTIONS")
                self.assertEqual(headers.get("access-control-allow-headers"), "Content-Type, X-Mygit-Token")
                self.assertEqual(headers.get("access-control-max-age"), "600")
                self.assertEqual(headers.get("allow"), "GET, OPTIONS")

        # Non-/api OPTIONS stays 204; with a matching origin it follows the same
        # CORS policy (no Allow requirement for static routes).
        status, headers, body = self.request(
            self.allowed_port,
            "/",
            method="OPTIONS",
            origin="http://localhost:5173",
        )
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")
        self.assertEqual(
            headers.get("access-control-allow-origin"), "http://localhost:5173"
        )
        self.assertEqual(headers.get("vary"), "Origin")
        self.assertEqual(headers.get("access-control-allow-methods"), "GET, OPTIONS")
        self.assertEqual(headers.get("access-control-allow-headers"), "Content-Type, X-Mygit-Token")
        self.assertEqual(headers.get("access-control-max-age"), "600")
        self.assertNotIn("allow", headers)

    def test_malicious_and_lookalike_origins_get_no_cors_headers(self):
        hostile = (
            self.EVIL,
            "http://127.0.0.1:5173.evil.example",
            "http://localhost:5173.evil.example",
            "https://localhost:5173",
            "http://localhost:51730",
            "http://localhost:5173/",
            "http://localhost:5174",
            "http://localhost:5173, https://evil.example",
            "null",
            "file://",
        )
        checks = (
            ("GET", "/api/health", 200),
            ("GET", "/", 200),
            ("GET", "/api/commits/nope", 404),
            ("POST", "/api/repo", 405),
            ("OPTIONS", "/api/repo", 204),
        )
        for origin in hostile:
            for method, path, expected in checks:
                with self.subTest(origin=origin, method=method, path=path):
                    status, headers, _body = self.request(
                        self.allowed_port, path, method=method, origin=origin
                    )
                    self.assertEqual(status, expected)
                    self.assertNoCors(headers)
                    if expected == 405 or (method == "OPTIONS" and path.startswith("/api")):
                        self.assertIn("GET", headers.get("allow", ""))
                        self.assertIn("OPTIONS", headers.get("allow", ""))

    # -- configuration sources --------------------------------------------

    def test_environment_variable_configures_allowlist(self):
        env_value = " https://app.example , http://localhost:5173 ,, * "
        with mock.patch.dict(os.environ, {"MYGIT_CORS_ORIGINS": env_value}):
            server, port = helpers.start_server(
                self.repository, frontend_dir=self.dist
            )
        # The allowlist is captured when the server is created, not per request.
        try:
            status, headers, _body = self.request(
                port, "/api/health", origin="https://app.example"
            )
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("access-control-allow-origin"), "https://app.example")
            self.assertEqual(headers.get("vary"), "Origin")

            status, headers, _body = self.request(
                port, "/api/health", origin="http://localhost:5173"
            )
            self.assertEqual(headers.get("access-control-allow-origin"), "http://localhost:5173")

            status, headers, _body = self.request(
                port, "/api/repo", method="OPTIONS", origin="https://app.example"
            )
            self.assertEqual(status, 204)
            self.assertEqual(headers.get("access-control-allow-methods"), "GET, OPTIONS")
            self.assertEqual(headers.get("access-control-allow-headers"), "Content-Type, X-Mygit-Token")
            self.assertEqual(headers.get("access-control-max-age"), "600")

            for origin in (self.EVIL, "http://127.0.0.1:5173", "*"):
                with self.subTest(origin=origin):
                    status, headers, _body = self.request(
                        port, "/api/health", origin=origin
                    )
                    self.assertEqual(status, 200)
                    self.assertNoCors(headers)
        finally:
            helpers.stop_server(server)

    def test_explicit_allowlist_overrides_environment(self):
        with mock.patch.dict(
            os.environ, {"MYGIT_CORS_ORIGINS": "https://env.example"}
        ):
            server, port = helpers.start_server(
                self.repository,
                frontend_dir=self.dist,
                allow_origins=[" https://cli.example ", "https://cli.example", "*"],
            )
        try:
            status, headers, _body = self.request(
                port, "/api/health", origin="https://cli.example"
            )
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("access-control-allow-origin"), "https://cli.example")
            self.assertEqual(headers.get("vary"), "Origin")

            status, headers, _body = self.request(
                port, "/api/health", origin="https://env.example"
            )
            self.assertEqual(status, 200)
            self.assertNoCors(headers)
        finally:
            helpers.stop_server(server)

    def test_resolve_cors_origins_normalizes_entries(self):
        self.assertEqual(
            web_mod.resolve_cors_origins(
                [" http://a.example ", "http://a.example", "", "*", "http://b.example"]
            ),
            ("http://a.example", "http://b.example"),
        )
        self.assertEqual(
            web_mod.resolve_cors_origins(" http://a.example , http://b.example ,, * "),
            ("http://a.example", "http://b.example"),
        )
        with mock.patch.dict(
            os.environ, {"MYGIT_CORS_ORIGINS": " https://env1.example ,https://env2.example, * "}
        ):
            self.assertEqual(
                web_mod.resolve_cors_origins(),
                ("https://env1.example", "https://env2.example"),
            )
            # An explicit list takes precedence over the environment.
            self.assertEqual(
                web_mod.resolve_cors_origins(["https://cli.example"]),
                ("https://cli.example",),
            )
        with mock.patch.dict(os.environ, {"MYGIT_CORS_ORIGINS": ""}):
            self.assertEqual(web_mod.resolve_cors_origins(), ())

    # -- plumbing: create_server / serve / CLI -----------------------------

    def test_create_server_stores_normalized_allowlist(self):
        server = web_mod.create_server(
            self.repository,
            host="127.0.0.1",
            port=0,
            frontend_dir=self.dist,
            quiet=True,
            allow_origins=[" http://a.example ", "http://a.example", "*"],
        )
        try:
            self.assertEqual(server.allow_origins, ("http://a.example",))
        finally:
            server.server_close()

        with mock.patch.dict(
            os.environ,
            {"MYGIT_CORS_ORIGINS": "https://env1.example, https://env2.example"},
        ):
            server = web_mod.create_server(
                self.repository,
                host="127.0.0.1",
                port=0,
                frontend_dir=self.dist,
                quiet=True,
            )
            try:
                self.assertEqual(
                    server.allow_origins,
                    ("https://env1.example", "https://env2.example"),
                )
            finally:
                server.server_close()

    def test_serve_forwards_allow_origins_to_create_server(self):
        fake_server = mock.MagicMock()
        fake_server.server_address = ("127.0.0.1", 0)
        with mock.patch.object(web_mod, "create_server", return_value=fake_server) as create_mock:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = web_mod.serve(
                    self.repository,
                    host="127.0.0.1",
                    port=0,
                    frontend_dir=self.dist,
                    open_browser=False,
                    quiet=True,
                    allow_origins=["https://cli.example"],
                )
        self.assertEqual(rc, 0)
        self.assertIs(create_mock.call_args.args[0], self.repository)
        self.assertEqual(create_mock.call_args.kwargs["allow_origins"], ["https://cli.example"])
        fake_server.serve_forever.assert_called_once_with()
        fake_server.server_close.assert_called_once_with()

    def test_cli_web_forwards_repeated_allow_origins(self):
        parser = cli_mod.build_parser()
        args = parser.parse_args(
            [
                "web",
                "--repo",
                str(self.repo),
                "--no-open",
                "--allow-origin",
                "http://127.0.0.1:5173",
                "--allow-origin",
                "http://localhost:5173",
            ]
        )
        self.assertEqual(
            args.allow_origin, ["http://127.0.0.1:5173", "http://localhost:5173"]
        )
        captured: dict[str, object] = {}

        def fake_serve(repo, **kwargs):
            captured["repo"] = repo
            captured.update(kwargs)
            return 0

        with mock.patch.object(web_mod, "serve", side_effect=fake_serve) as serve_mock:
            rc = cli_mod._cmd_web(args)
        self.assertEqual(rc, 0)
        self.assertEqual(
            captured["allow_origins"], ["http://127.0.0.1:5173", "http://localhost:5173"]
        )
        self.assertEqual(captured["repo"].root, self.repo.resolve())
        self.assertFalse(captured["open_browser"])
        serve_mock.assert_called_once()

        # Without --allow-origin, None is forwarded so create_server can fall
        # back to MYGIT_CORS_ORIGINS.
        args = parser.parse_args(
            ["web", "--repo", str(self.repo), "--no-open", "--frontend", str(self.dist)]
        )
        self.assertIsNone(args.allow_origin)
        with mock.patch.object(web_mod, "serve", return_value=0) as serve_mock:
            cli_mod._cmd_web(args)
        self.assertIsNone(serve_mock.call_args.kwargs["allow_origins"])


if __name__ == "__main__":
    unittest.main()
