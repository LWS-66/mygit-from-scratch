"""Regression tests for repository safety fixes (HANDOFF §3 P0-1, P0-2, P1-5, P2-8).

* P0-1: ``checkout`` must refuse to overwrite uncommitted work, and every
  validation must finish before HEAD, refs, index or the worktree are touched.
* P0-2: the ``.git`` file of a linked worktree (and any nested ``.git`` entry)
  must never be walked, staged, written into a tree or checked out.
* P1-5: ``add .`` / directory pathspecs must stage deletions inside their scope.
* P2-8: symbolic links are staged as links (never dereferenced) and checkout
  fails loudly when the host cannot create symlinks, instead of silently
  writing the link target as a regular file.

Real-symlink tests are skipped on hosts where ``os.symlink`` is not permitted
(e.g. Windows without ``SeCreateSymbolicLinkPrivilege`` / WinError 1314).
Mock-based tests cover what *can* be exercised there; they are not a substitute
for the skipped real-symlink checks on a POSIX host.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.errors import MyGitError
from mygit.index import Index
from mygit.objects import Person, encode_commit, encode_tree, object_hash
from mygit.repo import Repository, _is_reserved_path


def _detect_real_symlinks() -> bool:
    """Return True when this host/user can actually create a symbolic link."""
    if not hasattr(os, "symlink"):
        return False
    with tempfile.TemporaryDirectory(prefix="mygit-symlink-probe-") as tmp:
        target = Path(tmp) / "target.txt"
        link = Path(tmp) / "link.txt"
        target.write_text("probe\n", encoding="utf-8")
        try:
            os.symlink("target.txt", link)
        except OSError:
            return False
        return link.is_symlink()


REAL_SYMLINKS = _detect_real_symlinks()
SYMLINK_SKIP_REASON = (
    "this host cannot create real symbolic links (os.symlink raises OSError, e.g. "
    "WinError 1314 on Windows without symlink privilege); mock-based tests cover "
    "path handling and failure behaviour here"
)


class RepoTestCase(unittest.TestCase):
    """Temp mygit repository with the process cwd inside it and a fixed identity."""

    IDENTITY_ENV = {
        "GIT_AUTHOR_NAME": "kirito",
        "GIT_AUTHOR_EMAIL": "kirito@example.com",
        "GIT_COMMITTER_NAME": "kirito",
        "GIT_COMMITTER_EMAIL": "kirito@example.com",
        "GIT_AUTHOR_DATE": "2026-12-15T12:00:00+08:00",
        "GIT_COMMITTER_DATE": "2026-12-15T12:00:00+08:00",
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-safety-", ignore_cleanup_errors=True)
        self.tmp_root = Path(self._tmp.name)
        self.root = self.tmp_root / "repo"
        self.root.mkdir()
        self._old_cwd = os.getcwd()
        os.chdir(self.root)
        self._env_patch = patch.dict(os.environ, self.IDENTITY_ENV)
        self._env_patch.start()
        self.repo = Repository.init(self.root)
        self.repo_root = self.repo.root  # resolved physical path

    def tearDown(self):
        self._env_patch.stop()
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    # -- helpers -----------------------------------------------------------

    def write(self, rel: str, text: str) -> None:
        helpers.write_text(self.root / rel, text)

    def commit(self, message: str = "commit") -> str:
        return self.repo.commit(message)["hash"]

    def index_paths(self) -> list[str]:
        return [entry.path for entry in self.repo.load_index().sorted_entries()]

    def snapshot(self) -> dict:
        """Capture worktree content, HEAD, the mygit index and loose refs."""
        worktree: dict[str, tuple[str, object]] = {}
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root).as_posix()
            if rel == ".git" or rel.startswith(".git/"):
                continue
            if path.is_symlink():
                worktree[rel] = ("symlink", os.readlink(path))
            elif path.is_dir():
                worktree[rel] = ("dir", None)
            else:
                worktree[rel] = ("file", path.read_bytes())
        git_dir = self.root / ".git"
        index_file = git_dir / "index.mygit.json"
        refs: dict[str, str] = {}
        for path in sorted((git_dir / "refs").rglob("*")):
            if path.is_file():
                refs[path.relative_to(git_dir).as_posix()] = path.read_text(encoding="utf-8")
        return {
            "worktree": worktree,
            "head": (git_dir / "HEAD").read_text(encoding="utf-8"),
            "index": index_file.read_text(encoding="utf-8") if index_file.is_file() else None,
            "refs": refs,
        }

    def assert_git_ok(self) -> None:
        if not helpers.git_available():
            return
        fsck = helpers.run_git(self.root, "fsck")
        self.assertEqual(fsck.returncode, 0)
        self.assertEqual(fsck.stderr.strip(), "", fsck.stderr)
        self.assertNotIn("hasDotgit", fsck.stdout)

    def make_two_branches(self) -> tuple[str, str]:
        """main = commit2 (a.txt v2 + extra.txt); feature = commit1 (a.txt v1 + sub/b.txt)."""
        self.write("a.txt", "v1\n")
        self.write("sub/b.txt", "b1\n")
        self.repo.add(["."])
        first = self.commit("v1")
        self.repo.create_branch("feature")
        self.write("a.txt", "v2\n")
        self.write("extra.txt", "extra\n")
        self.repo.add(["."])
        second = self.commit("v2")
        return first, second

    def craft_commit(
        self,
        branch: str,
        parent: str | None,
        entries: list[tuple[str, str, bytes]],
        message: str = "crafted commit",
    ) -> str:
        """Create a commit (and branch ref) directly from object primitives."""
        tree_entries: list[tuple[str, str, str]] = []
        for mode, name, data in entries:
            sha = self.repo.store.write_object("blob", data)
            tree_entries.append((mode, name, sha))
        tree = self.repo.store.write_object("tree", encode_tree(tree_entries))
        commit_bytes = encode_commit(
            tree=tree,
            parents=[parent] if parent else [],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=1797663000,
            author_tz="+0800",
            committer_ts=1797663000,
            committer_tz="+0800",
            message=message,
        )
        sha = self.repo.store.write_object("commit", commit_bytes)
        self.repo.refs.write_branch(branch, sha)
        return sha


# ---------------------------------------------------------------------------
# P0-1: checkout must not overwrite staged/unstaged changes
# ---------------------------------------------------------------------------


class CheckoutDirtyStateTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.first, self.second = self.make_two_branches()

    def assert_refused(self, target: str = "feature", *, create: bool = False) -> str:
        """Assert checkout refuses and leaves the whole repository unchanged."""
        before = self.snapshot()
        head_before = self.repo.refs.head()
        with self.assertRaises(MyGitError) as ctx:
            self.repo.checkout(target, create=create)
        message = str(ctx.exception)
        self.assertEqual(before, self.snapshot())
        head_after = self.repo.refs.head()
        self.assertEqual(
            (head_before.branch, head_before.commit, head_before.detached),
            (head_after.branch, head_after.commit, head_after.detached),
        )
        self.assert_git_ok()
        return message

    def test_unstaged_modified_is_refused(self):
        self.write("a.txt", "local edit\n")
        message = self.assert_refused()
        self.assertIn("local changes", message)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "local edit\n")
        self.assertTrue((self.root / "extra.txt").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")
        status = self.repo.status()
        self.assertEqual(status["unstaged"], [{"path": "a.txt", "status": "modified"}])

    def test_unstaged_deleted_is_refused(self):
        (self.root / "a.txt").unlink()
        message = self.assert_refused()
        self.assertIn("local changes", message)
        self.assertFalse((self.root / "a.txt").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")

    def test_staged_modified_is_refused(self):
        self.write("a.txt", "staged edit\n")
        self.repo.add(["a.txt"])
        message = self.assert_refused()
        self.assertIn("local changes", message)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "staged edit\n")
        self.assertIn("a.txt", self.index_paths())
        status = self.repo.status()
        self.assertEqual(status["staged"], [{"path": "a.txt", "status": "modified"}])
        self.assertEqual(status["unstaged"], [])

    def test_staged_added_is_refused(self):
        self.write("new.txt", "brand new\n")
        self.repo.add(["new.txt"])
        message = self.assert_refused()
        self.assertIn("local changes", message)
        self.assertTrue((self.root / "new.txt").exists())
        self.assertEqual((self.root / "new.txt").read_text(encoding="utf-8"), "brand new\n")
        self.assertIn("new.txt", self.index_paths())
        self.assertEqual(self.repo.status()["staged"], [{"path": "new.txt", "status": "added"}])

    def test_staged_deleted_is_refused(self):
        (self.root / "a.txt").unlink()
        self.repo.add(["a.txt"])
        self.assertNotIn("a.txt", self.index_paths())
        message = self.assert_refused()
        self.assertIn("local changes", message)
        self.assertFalse((self.root / "a.txt").exists())
        self.assertNotIn("a.txt", self.index_paths())
        self.assertEqual(self.repo.status()["staged"], [{"path": "a.txt", "status": "deleted"}])

    def test_staged_and_unstaged_changes_together_are_refused(self):
        self.write("a.txt", "staged part\n")
        self.repo.add(["a.txt"])
        self.write("a.txt", "unstaged on top\n")
        message = self.assert_refused()
        self.assertIn("local changes", message)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "unstaged on top\n")

    def test_checkout_create_branch_fails_cleanly_on_dirty_tree(self):
        self.write("a.txt", "local edit\n")
        message = self.assert_refused("topic", create=True)
        self.assertIn("local changes", message)
        self.assertFalse(self.repo.refs.branch_exists("topic"))
        self.assertFalse((self.root / ".git" / "refs" / "heads" / "topic").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "local edit\n")

    def test_checkout_create_branch_works_when_clean(self):
        result = self.repo.checkout("topic", create=True)
        self.assertFalse(result["already"])
        self.assertEqual(result["branch"], "topic")
        self.assertEqual(result["commit"], self.second)
        self.assertTrue(self.repo.refs.branch_exists("topic"))
        self.assertEqual(self.repo.refs.head().branch, "topic")
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertTrue((self.root / "extra.txt").exists())
        self.assertTrue(self.repo.status()["clean"])
        self.assert_git_ok()

    def test_untracked_conflict_still_refused_without_side_effects(self):
        self.repo.checkout("topic", create=True)
        self.write("only-topic.txt", "tracked on topic\n")
        self.repo.add(["only-topic.txt"])
        self.commit("topic adds file")
        self.repo.checkout("main")
        self.write("only-topic.txt", "untracked local copy\n")
        before = self.snapshot()
        with self.assertRaises(MyGitError) as ctx:
            self.repo.checkout("topic")
        self.assertIn("untracked working tree file", str(ctx.exception))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(
            (self.root / "only-topic.txt").read_text(encoding="utf-8"), "untracked local copy\n"
        )
        self.assertEqual(self.repo.refs.head().branch, "main")
        self.assert_git_ok()

    def test_non_conflicting_untracked_file_does_not_block_checkout(self):
        self.write("notes.txt", "my notes\n")
        result = self.repo.checkout("feature")
        self.assertEqual(result["branch"], "feature")
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v1\n")
        self.assertEqual((self.root / "notes.txt").read_text(encoding="utf-8"), "my notes\n")
        self.assertEqual(self.repo.status()["untracked"], ["notes.txt"])

    def test_clean_checkout_switches_and_updates_worktree(self):
        result = self.repo.checkout("feature")
        self.assertFalse(result["already"])
        self.assertEqual(result["branch"], "feature")
        self.assertEqual(result["commit"], self.first)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v1\n")
        self.assertTrue((self.root / "sub" / "b.txt").exists())
        self.assertFalse((self.root / "extra.txt").exists())
        self.assertEqual(self.repo.refs.head().branch, "feature")
        self.assertTrue(self.repo.status()["clean"])
        self.assert_git_ok()

        back = self.repo.checkout("main")
        self.assertEqual(back["commit"], self.second)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertTrue((self.root / "extra.txt").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")
        self.assertTrue(self.repo.status()["clean"])
        self.assert_git_ok()

    def test_already_on_current_branch_is_noop_even_when_dirty(self):
        self.write("a.txt", "local edit\n")
        before = self.snapshot()
        result = self.repo.checkout("main")
        self.assertTrue(result["already"])
        self.assertEqual(result["commit"], self.second)
        self.assertEqual(before, self.snapshot())
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "local edit\n")

    def test_detached_checkout_clean_still_works(self):
        result = self.repo.checkout(self.first)
        self.assertTrue(result["detached"])
        self.assertIsNone(result["branch"])
        self.assertTrue(self.repo.refs.head().detached)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v1\n")
        self.assertFalse((self.root / "extra.txt").exists())
        self.assertTrue(self.repo.status()["clean"])

        back = self.repo.checkout("main")
        self.assertFalse(back["detached"])
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertTrue((self.root / "extra.txt").exists())
        self.assertTrue(self.repo.status()["clean"])
        self.assert_git_ok()

    def test_detached_checkout_refuses_local_changes(self):
        self.repo.checkout(self.first)
        self.write("a.txt", "detached edit\n")
        before = self.snapshot()
        with self.assertRaises(MyGitError) as ctx:
            self.repo.checkout("main")
        self.assertIn("local changes", str(ctx.exception))
        self.assertEqual(before, self.snapshot())
        self.assertTrue(self.repo.refs.head().detached)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "detached edit\n")

    def test_cli_checkout_refuses_dirty_tree_without_creating_branch(self):
        self.write("a.txt", "local edit\n")
        before = self.snapshot()
        result = helpers.run_cli(self.root, "checkout", "-b", "topic", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("local changes", result.stderr)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.root / ".git" / "refs" / "heads" / "topic").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")


# ---------------------------------------------------------------------------
# P0-2: .git (file or directory, any depth) must never be tracked
# ---------------------------------------------------------------------------


class ReservedPathTests(RepoTestCase):
    def test_reserved_path_helper(self):
        for path in (".git", ".git/config", "sub/.git", "sub/.git/config", "a/.git/b/c", ".git/"):
            with self.subTest(path=path):
                self.assertTrue(_is_reserved_path(path))
        for path in (
            ".gitignore",
            "a.git",
            "git",
            "sub/.github/workflows/ci.yml",
            "sub/.gitkeep",
            "",
            "sub.git/file",
        ):
            with self.subTest(path=path):
                self.assertFalse(_is_reserved_path(path))

    def test_walk_worktree_skips_dot_git_files_and_directories(self):
        self.write("a.txt", "a\n")
        self.write("nested/.git", "gitdir: ../.git/modules/nested\n")
        self.write("nested/keep.txt", "keep\n")
        self.write("outer/.git/config", "[core]\n")
        self.write("outer/other.txt", "other\n")
        walked = self.repo._walk_worktree()
        self.assertEqual(sorted(walked), ["a.txt", "nested/keep.txt", "outer/other.txt"])

    def test_status_and_add_dot_ignore_dot_git_entries(self):
        self.write("a.txt", "a\n")
        self.write("nested/.git", "gitdir: ../../.git/modules/nested\n")
        self.write("nested/keep.txt", "keep\n")
        self.write("outer/.git/config", "[core]\n")

        status = self.repo.status()
        self.assertEqual(status["untracked"], ["a.txt", "nested/keep.txt"])
        self.assertNotIn("nested/.git", status["untracked"])
        self.assertNotIn("outer/.git/config", status["untracked"])

        self.repo.add(["."])
        self.assertEqual(self.index_paths(), ["a.txt", "nested/keep.txt"])
        status = self.repo.status()
        self.assertEqual(
            status["staged"],
            [
                {"path": "a.txt", "status": "added"},
                {"path": "nested/keep.txt", "status": "added"},
            ],
        )
        self.assertEqual(status["untracked"], [])
        self.commit("track files without .git")
        self.assert_git_ok()
        if helpers.git_available():
            names = helpers.run_git(
                self.root, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "HEAD"
            ).stdout.splitlines()
            self.assertEqual(names, ["a.txt", "nested/keep.txt"])

    def test_add_explicit_dot_git_paths_are_rejected(self):
        self.write("a.txt", "a\n")
        self.write("nested/.git", "gitdir: x\n")
        before = self.snapshot()
        for raw in (".git", ".git/config", "nested/.git"):
            with self.subTest(raw=raw):
                with self.assertRaises(MyGitError) as ctx:
                    self.repo.add([raw])
                self.assertIn(".git", str(ctx.exception))
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.root / ".git" / "index.mygit.json").exists())

    def test_write_tree_from_index_rejects_dot_git_entries(self):
        sha = self.repo.store.write_object("blob", b"payload\n")
        good = Index(self.repo.git_dir)
        good.set_entry("a.txt", "100644", sha)
        tree_hash = self.repo._write_tree_from_index(good)
        self.assertEqual(self.repo.flat_tree(tree_hash), {"a.txt": ("100644", sha)})

        for path in (".git", ".git/config", "sub/.git", "sub/.git/config", "a/.git/b"):
            with self.subTest(path=path):
                index = Index(self.repo.git_dir)
                index.set_entry("a.txt", "100644", sha)
                index.set_entry(path, "100644", sha)
                with self.assertRaises(MyGitError) as ctx:
                    self.repo._write_tree_from_index(index)
                self.assertIn(".git", str(ctx.exception))

    def test_write_worktree_file_rejects_dot_git_paths(self):
        sha = self.repo.store.write_object("blob", b"evil\n")
        with self.assertRaises(MyGitError) as ctx:
            self.repo._write_worktree_file("evil/.git", "100644", sha)
        self.assertIn(".git", str(ctx.exception))
        self.assertFalse((self.root / "evil").exists())
        self.assertFalse((self.root / "evil" / ".git").exists())
        self.assertTrue((self.root / ".git").is_dir())

        before = (self.root / ".git" / "HEAD").read_bytes()
        with self.assertRaises(MyGitError):
            self.repo._write_worktree_file(".git", "100644", sha)
        self.assertEqual((self.root / ".git" / "HEAD").read_bytes(), before)

    def test_checkout_refuses_tree_containing_dot_git(self):
        self.write("a.txt", "v1\n")
        self.repo.add(["."])
        head = self.commit("base")
        blob = self.repo.store.write_object("blob", b"payload\n")
        a_blob = self.repo.store.write_object("blob", b"v1\n")
        evil_tree = self.repo.store.write_object("tree", encode_tree([("100644", ".git", blob)]))
        root_tree = self.repo.store.write_object(
            "tree",
            encode_tree([("100644", "a.txt", a_blob), ("40000", "evil", evil_tree)]),
        )
        commit_bytes = encode_commit(
            tree=root_tree,
            parents=[head],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=1797663000,
            author_tz="+0800",
            committer_ts=1797663000,
            committer_tz="+0800",
            message="crafted tree with nested .git",
        )
        evil_commit = self.repo.store.write_object("commit", commit_bytes)
        self.repo.refs.write_branch("evil", evil_commit)

        before = self.snapshot()
        with self.assertRaises(MyGitError) as ctx:
            self.repo.checkout("evil")
        self.assertIn(".git", str(ctx.exception))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.repo.refs.head().branch, "main")
        self.assertFalse((self.root / "evil").exists())
        self.assertFalse((self.root / "evil" / ".git").exists())

    def test_checkout_refuses_polluted_index_containing_dot_git(self):
        # Simulate a worktree left behind by old mygit: HEAD and the mygit
        # index both contain a nested `.git` entry, so `status` looks clean and
        # the old checkout removal loop would delete the `.git` entry.
        self.write("a.txt", "v1\n")
        self.repo.add(["."])
        base = self.commit("base")
        a_blob = self.repo.store.write_object("blob", b"v1\n")
        evil_blob = self.repo.store.write_object("blob", b"payload\n")
        evil_tree = self.repo.store.write_object(
            "tree", encode_tree([("100644", ".git", evil_blob)])
        )
        root_tree = self.repo.store.write_object(
            "tree",
            encode_tree([("100644", "a.txt", a_blob), ("40000", "evil", evil_tree)]),
        )
        polluted = self.repo.store.write_object(
            "commit",
            encode_commit(
                tree=root_tree,
                parents=[base],
                author=Person("kirito", "kirito@example.com"),
                committer=Person("kirito", "kirito@example.com"),
                author_ts=1797663000,
                author_tz="+0800",
                committer_ts=1797663000,
                committer_tz="+0800",
                message="polluted commit with .git",
            ),
        )
        self.repo.refs.write_branch("polluted", polluted)
        self.repo.refs.write_head_symbolic("polluted")
        self.write("evil/.git", "payload\n")
        index = Index(self.repo.git_dir)
        index.set_entry("a.txt", "100644", a_blob)
        index.set_entry("evil/.git", "100644", evil_blob)
        index.save()

        self.assertTrue(self.repo.status()["clean"])  # precondition: looks clean
        before = self.snapshot()
        with self.assertRaises(MyGitError) as ctx:
            self.repo.checkout("main")
        message = str(ctx.exception)
        self.assertIn(".git", message)
        self.assertIn("reserved", message)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(
            (self.root / "evil" / ".git").read_text(encoding="utf-8"), "payload\n"
        )
        self.assertEqual(self.repo.refs.head().branch, "polluted")
        self.assertIn("evil/.git", self.index_paths())


@unittest.skipUnless(helpers.git_available(), "git binary is required for real linked-worktree tests")
class LinkedWorktreeTests(unittest.TestCase):
    """P0-2 end-to-end against a worktree created by real ``git worktree add``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-wt-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.repo_dir = self.root / "repo"
        self.repo_dir.mkdir()
        self.worktree = self.root / "wt"
        helpers.run_git(self.repo_dir, "init", "-b", "main")
        helpers.write_text(self.repo_dir / "a.txt", "a1\n")
        helpers.run_git(self.repo_dir, "add", ".")
        helpers.run_git(
            self.repo_dir, "commit", "-m", "initial", extra_env=helpers.commit_date(10)
        )
        helpers.run_git(self.repo_dir, "worktree", "add", str(self.worktree), "-b", "wt")

    def tearDown(self):
        try:
            helpers.run_git(
                self.repo_dir, "worktree", "remove", "--force", str(self.worktree), check=False
            )
        except Exception:
            pass
        self._tmp.cleanup()

    def test_add_and_commit_in_linked_worktree_excludes_dot_git(self):
        self.assertTrue((self.worktree / ".git").is_file())
        git_file_before = (self.worktree / ".git").read_text(encoding="utf-8")
        helpers.write_text(self.worktree / "b.txt", "b1\n")

        wt_repo = Repository.open(self.worktree)
        initial = wt_repo.status()
        self.assertNotIn(".git", initial["untracked"])
        # With no private JSON index yet, HEAD supplies the tracked baseline.
        self.assertNotIn("a.txt", initial["untracked"])
        self.assertIn("b.txt", initial["untracked"])
        self.assertEqual(initial["staged"], [])
        self.assertEqual(initial["unstaged"], [])

        added = helpers.run_cli(self.worktree, "add", ".")
        self.assertEqual(added.returncode, 0, added.stderr)
        committed = helpers.run_cli(
            self.worktree, "commit", "-m", "worktree commit", extra_env=helpers.commit_date(11)
        )
        self.assertEqual(committed.returncode, 0, committed.stderr)
        self.assertTrue((self.worktree / ".git").is_file())
        self.assertEqual((self.worktree / ".git").read_text(encoding="utf-8"), git_file_before)

        fsck = helpers.run_git(self.repo_dir, "fsck")
        self.assertEqual(fsck.returncode, 0)
        output = fsck.stdout + fsck.stderr
        self.assertNotIn("hasDotgit", output)
        self.assertNotIn("warning", output.lower())
        self.assertEqual(fsck.stderr.strip(), "")

        names = helpers.run_git(
            self.repo_dir, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "wt"
        ).stdout.splitlines()
        self.assertNotIn(".git", names)
        self.assertNotIn(".git", [name.split("/")[-1] for name in names])
        self.assertIn("a.txt", names)
        self.assertIn("b.txt", names)

        entries = helpers.run_git(self.repo_dir, "ls-tree", "-r", "wt").stdout
        self.assertIn("100644 blob", entries)
        self.assertIn("worktree commit", helpers.run_git(self.repo_dir, "log", "--oneline", "-1", "wt").stdout)

        final = wt_repo.status()
        self.assertEqual(final["untracked"], [])
        self.assertEqual(final["staged"], [])
        self.assertEqual(final["unstaged"], [])

    def test_checkout_refuses_legacy_polluted_index_and_keeps_dot_git_file(self):
        # Reproduce a linked worktree touched by old mygit v0.1.0: HEAD and the
        # mygit index both contain the root `.git` *file*, so `status` is clean
        # and checkout used to unlink the real `.git` file in its removal loop.
        wt_repo = Repository.open(self.worktree)
        base = wt_repo.refs.head().commit
        git_bytes = (self.worktree / ".git").read_bytes()
        a_blob = wt_repo.store.write_object("blob", b"a1\n")
        git_blob = wt_repo.store.write_object("blob", git_bytes)
        tree = wt_repo.store.write_object(
            "tree", encode_tree([("100644", ".git", git_blob), ("100644", "a.txt", a_blob)])
        )
        polluted = wt_repo.store.write_object(
            "commit",
            encode_commit(
                tree=tree,
                parents=[base],
                author=Person("kirito", "kirito@example.com"),
                committer=Person("kirito", "kirito@example.com"),
                author_ts=1797663000,
                author_tz="+0800",
                committer_ts=1797663000,
                committer_tz="+0800",
                message="legacy polluted commit",
            ),
        )
        wt_repo.refs.write_branch("wt", polluted)
        index = Index(wt_repo.git_dir)
        index.set_entry(".git", "100644", git_blob)
        index.set_entry("a.txt", "100644", a_blob)
        index.save()
        index_file = wt_repo.git_dir / "index.mygit.json"

        def state():
            files = {}
            for path in sorted(self.worktree.rglob("*")):
                rel = path.relative_to(self.worktree).as_posix()
                if rel == ".git" or rel.startswith(".git/"):
                    continue
                files[rel] = path.read_bytes() if path.is_file() else None
            git_file = self.worktree / ".git"
            return {
                "git_file": git_file.read_bytes() if git_file.is_file() else None,
                "head": (wt_repo.git_dir / "HEAD").read_text(encoding="utf-8"),
                "index": index_file.read_text(encoding="utf-8") if index_file.is_file() else None,
                "wt_tip": helpers.run_git(self.repo_dir, "rev-parse", "wt").stdout.strip(),
                "main_tip": helpers.run_git(self.repo_dir, "rev-parse", "main").stdout.strip(),
                "worktree_files": files,
            }

        self.assertTrue(wt_repo.status()["clean"])  # precondition: looks clean
        before = state()
        result = helpers.run_cli(self.worktree, "checkout", "main", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn(".git", result.stderr)
        self.assertIn("reserved", result.stderr)
        self.assertEqual(before, state())
        self.assertTrue((self.worktree / ".git").is_file())
        self.assertEqual((self.worktree / ".git").read_bytes(), git_bytes)
        self.assertEqual(wt_repo.refs.head().branch, "wt")
        # The linked worktree is still intact and usable by mygit and real git.
        self.assertTrue(wt_repo.status()["clean"])
        self.assertEqual(
            helpers.run_git(self.worktree, "rev-parse", "--git-dir").returncode, 0
        )


# ---------------------------------------------------------------------------
# P1-5: add stages deletions covered by '.' / directory pathspecs
# ---------------------------------------------------------------------------


class AddDeletionStagingTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.write("a.txt", "a1\n")
        self.write("keep.txt", "keep\n")
        self.write("sub/b.txt", "b1\n")
        self.write("sub/nested/d.txt", "d1\n")
        self.write("subdir/c.txt", "c1\n")
        self.repo.add(["."])
        self.commit("initial")

    def test_add_dot_stages_deleted_files_including_nested(self):
        (self.root / "a.txt").unlink()
        (self.root / "sub" / "b.txt").unlink()
        self.repo.add(["."])
        self.assertEqual(self.index_paths(), ["keep.txt", "sub/nested/d.txt", "subdir/c.txt"])
        status = self.repo.status()
        self.assertEqual(
            status["staged"],
            [
                {"path": "a.txt", "status": "deleted"},
                {"path": "sub/b.txt", "status": "deleted"},
            ],
        )
        self.assertEqual(status["unstaged"], [])
        self.assertEqual(status["untracked"], [])
        self.assertEqual((self.root / "keep.txt").read_text(encoding="utf-8"), "keep\n")

        self.commit("drop files")
        if helpers.git_available():
            names = helpers.run_git(
                self.root, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "HEAD"
            ).stdout.splitlines()
            self.assertEqual(names, ["keep.txt", "sub/nested/d.txt", "subdir/c.txt"])
            self.assert_git_ok()

    def test_add_dot_from_subdirectory_only_cleans_that_subtree(self):
        (self.root / "a.txt").unlink()
        (self.root / "sub" / "b.txt").unlink()
        result = helpers.run_cli(self.root / "sub", "add", ".")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.index_paths(), ["a.txt", "keep.txt", "sub/nested/d.txt", "subdir/c.txt"]
        )
        status = self.repo.status()
        self.assertEqual(status["staged"], [{"path": "sub/b.txt", "status": "deleted"}])
        self.assertEqual(status["unstaged"], [{"path": "a.txt", "status": "deleted"}])

    def test_add_directory_pathspec_adds_and_removes_in_scope(self):
        (self.root / "sub" / "b.txt").unlink()
        self.write("sub/new.txt", "new\n")
        self.write("sub/nested/d.txt", "d2\n")
        self.write("subdir/c.txt", "c2\n")
        self.repo.add(["sub"])

        self.assertEqual(
            self.index_paths(),
            ["a.txt", "keep.txt", "sub/nested/d.txt", "sub/new.txt", "subdir/c.txt"],
        )
        index = self.repo.load_index()
        self.assertEqual(index.entries["sub/nested/d.txt"].hash, object_hash("blob", b"d2\n"))
        # Outside the pathspec scope, neither additions nor content changes apply.
        self.assertEqual(index.entries["subdir/c.txt"].hash, object_hash("blob", b"c1\n"))
        status = self.repo.status()
        self.assertEqual(
            status["staged"],
            [
                {"path": "sub/b.txt", "status": "deleted"},
                {"path": "sub/nested/d.txt", "status": "modified"},
                {"path": "sub/new.txt", "status": "added"},
            ],
        )
        self.assertEqual(status["unstaged"], [{"path": "subdir/c.txt", "status": "modified"}])

    def test_add_deleted_directory_pathspec_cleans_scope_only(self):
        shutil.rmtree(self.root / "sub")
        self.repo.add(["sub"])
        self.assertEqual(self.index_paths(), ["a.txt", "keep.txt", "subdir/c.txt"])
        status = self.repo.status()
        self.assertEqual(
            status["staged"],
            [
                {"path": "sub/b.txt", "status": "deleted"},
                {"path": "sub/nested/d.txt", "status": "deleted"},
            ],
        )
        self.assertEqual(status["unstaged"], [])
        self.commit("remove sub")
        self.assert_git_ok()

    def test_explicit_add_of_deleted_file_is_unchanged(self):
        (self.root / "a.txt").unlink()
        self.repo.add(["a.txt"])
        self.assertEqual(
            self.index_paths(), ["keep.txt", "sub/b.txt", "sub/nested/d.txt", "subdir/c.txt"]
        )
        self.assertEqual(self.repo.status()["staged"], [{"path": "a.txt", "status": "deleted"}])

        with self.assertRaises(MyGitError) as ctx:
            self.repo.add(["missing.txt"])
        self.assertIn("did not match", str(ctx.exception))
        self.assertEqual(
            self.index_paths(), ["keep.txt", "sub/b.txt", "sub/nested/d.txt", "subdir/c.txt"]
        )

    def test_add_dot_stages_deletions_additions_and_modifications(self):
        (self.root / "a.txt").unlink()
        self.write("keep.txt", "keep v2\n")
        self.write("new.txt", "new\n")
        self.repo.add(["."])
        self.assertEqual(
            self.index_paths(),
            ["keep.txt", "new.txt", "sub/b.txt", "sub/nested/d.txt", "subdir/c.txt"],
        )
        status = self.repo.status()
        self.assertEqual(
            status["staged"],
            [
                {"path": "a.txt", "status": "deleted"},
                {"path": "keep.txt", "status": "modified"},
                {"path": "new.txt", "status": "added"},
            ],
        )
        self.assertEqual(status["unstaged"], [])
        self.assertEqual(status["untracked"], [])


# ---------------------------------------------------------------------------
# P2-8: symlink path resolution (mock / pure helper; runs everywhere)
# ---------------------------------------------------------------------------


class WorktreePathResolutionTests(RepoTestCase):
    def test_resolve_handles_root_relative_deleted_and_outside_paths(self):
        self.write("a.txt", "a\n")
        (self.root / "sub").mkdir()
        self.assertEqual(self.repo._resolve_worktree_path("."), "")
        self.assertEqual(self.repo._resolve_worktree_path("a.txt"), "a.txt")
        self.assertEqual(self.repo._resolve_worktree_path("sub"), "sub")
        self.assertEqual(self.repo._resolve_worktree_path("sub/../a.txt"), "a.txt")
        self.assertEqual(self.repo._resolve_worktree_path("deleted.txt"), "deleted.txt")
        self.assertEqual(self.repo._resolve_worktree_path("gone/dir"), "gone/dir")
        self.assertEqual(self.repo._resolve_worktree_path(str(self.root / "sub")), "sub")

        outside = self.tmp_root / "outside.txt"
        outside.write_text("x\n", encoding="utf-8")
        for raw in ("..", "../outside.txt", str(outside)):
            with self.subTest(raw=raw):
                with self.assertRaises(MyGitError) as ctx:
                    self.repo._resolve_worktree_path(raw)
                self.assertIn("outside", str(ctx.exception))

    def test_resolve_accepts_working_directory_alias_for_root_and_children(self):
        self.write("a.txt", "a\n")
        alias = self.tmp_root / "cwd-short-alias"
        original_resolve = Path.resolve

        def fake_resolve(path_self, strict=False):
            if path_self == alias:
                return self.repo_root
            return original_resolve(path_self, strict=strict)

        with patch.object(Path, "resolve", fake_resolve), patch.object(Path, "cwd", return_value=alias):
            self.assertEqual(self.repo._resolve_worktree_path("."), "")
            self.assertEqual(self.repo._resolve_worktree_path("a.txt"), "a.txt")
            self.assertEqual(self.repo._resolve_worktree_path("sub/../a.txt"), "a.txt")

    def test_resolve_does_not_follow_final_symlink_component(self):
        self.write("target.txt", "target\n")
        link = self.repo_root / "link"
        target = self.repo_root / "target.txt"
        original_resolve = Path.resolve

        def fake_resolve(path_self, strict=False):
            # Emulate resolving the *final* symlink, which must not happen.
            if path_self == link:
                return target
            return original_resolve(path_self, strict=strict)

        with patch.object(Path, "resolve", fake_resolve):
            rel = self.repo._resolve_worktree_path("link")
        self.assertEqual(rel, "link")

    def test_resolve_follows_parent_directory_symlink_inside_repo(self):
        real = self.repo_root / "real"
        real.mkdir()
        self.write("real/file.txt", "x\n")
        alias = self.repo_root / "alias"
        original_resolve = Path.resolve

        def fake_resolve(path_self, strict=False):
            if path_self == alias:
                return real
            return original_resolve(path_self, strict=strict)

        with patch.object(Path, "resolve", fake_resolve):
            rel = self.repo._resolve_worktree_path("alias/file.txt")
        self.assertEqual(rel, "real/file.txt")

    def test_resolve_rejects_parent_escaping_repository_via_symlink(self):
        outside = self.tmp_root / "outside"
        outside.mkdir()
        (outside / "escape.txt").write_text("outside\n", encoding="utf-8")
        linkdir = self.repo_root / "linkdir"
        linkdir.mkdir()
        (linkdir / "escape.txt").write_text("inside\n", encoding="utf-8")
        original_resolve = Path.resolve

        def fake_resolve(path_self, strict=False):
            if path_self == linkdir:
                return outside
            if path_self == linkdir / "escape.txt":
                return outside / "escape.txt"
            return original_resolve(path_self, strict=strict)

        with patch.object(Path, "resolve", fake_resolve):
            with self.assertRaises(MyGitError) as ctx:
                self.repo._resolve_worktree_path("linkdir/escape.txt")
        self.assertIn("outside", str(ctx.exception))


class SymlinkMockTests(RepoTestCase):
    """P2-8 on hosts without real symlinks: mocked links + crafted 120000 trees."""

    @contextlib.contextmanager
    def fake_symlinks(self, links: dict[str, str]):
        """Treat the given repo-relative paths as symlinks with the given targets.

        The mapping is read dynamically, so tests may retarget or remove links
        while inside the context.
        """
        keys = {
            os.path.normcase(os.path.abspath(str(self.repo_root / rel))): rel for rel in links
        }
        original_is_symlink = Path.is_symlink
        original_readlink = os.readlink

        def fake_is_symlink(path_self):
            key = os.path.normcase(os.path.abspath(str(path_self)))
            if key in keys and keys[key] in links:
                return True
            return original_is_symlink(path_self)

        def fake_readlink(path):
            key = os.path.normcase(os.path.abspath(os.fspath(path)))
            if key in keys and keys[key] in links:
                return links[keys[key]]
            return original_readlink(path)

        with patch.object(Path, "is_symlink", fake_is_symlink), patch("os.readlink", fake_readlink):
            yield

    def test_add_explicit_symlinks_records_link_targets_not_contents(self):
        self.write("target.txt", "target content\n")
        (self.tmp_root / "outside.txt").write_text("outside content\n", encoding="utf-8")
        links = {
            "link-in": "target.txt",
            "link-out": "../outside.txt",
            "dangling": "missing-target.txt",
        }
        for rel in links:
            self.write(rel, f"placeholder for {rel}\n")

        with self.fake_symlinks(links):
            self.repo.add(["link-in", "link-out", "dangling"])
            status = self.repo.status()

        index = self.repo.load_index()
        self.assertEqual(sorted(index.entries), ["dangling", "link-in", "link-out"])
        for rel, target in links.items():
            entry = index.entries[rel]
            self.assertEqual(entry.mode, "120000", rel)
            self.assertEqual(entry.hash, object_hash("blob", os.fsencode(target)), rel)
            self.assertEqual(self.repo.read_blob(entry.hash), os.fsencode(target), rel)
        # The link target bytes, not the target file or placeholder contents.
        self.assertNotEqual(
            index.entries["link-in"].hash, object_hash("blob", b"target content\n")
        )
        self.assertNotEqual(
            index.entries["link-in"].hash, object_hash("blob", b"placeholder for link-in\n")
        )
        self.assertEqual(
            status["staged"],
            [
                {"path": "dangling", "status": "added"},
                {"path": "link-in", "status": "added"},
                {"path": "link-out", "status": "added"},
            ],
        )
        self.assertEqual(status["unstaged"], [])
        self.assertEqual(status["untracked"], ["target.txt"])

    def test_status_detects_symlink_target_change_and_deletion(self):
        links = {"link-in": "target.txt", "dangling": "missing-target.txt"}
        for rel in links:
            self.write(rel, f"placeholder for {rel}\n")

        with self.fake_symlinks(links):
            self.repo.add(list(links))
            self.assertEqual(self.repo.status()["unstaged"], [])
            links["link-in"] = "other.txt"  # retarget the link
            del links["dangling"]
            (self.root / "dangling").unlink()
            status = self.repo.status()

        self.assertEqual(
            status["unstaged"],
            [
                {"path": "dangling", "status": "deleted"},
                {"path": "link-in", "status": "modified"},
            ],
        )

    def test_add_explicit_directory_symlink_does_not_traverse_target(self):
        outside_dir = self.tmp_root / "outside-dir"
        outside_dir.mkdir()
        (outside_dir / "secret.txt").write_text("secret\n", encoding="utf-8")
        (self.root / "link-dir").mkdir()
        links = {"link-dir": "../outside-dir"}

        with self.fake_symlinks(links):
            self.repo.add(["link-dir"])
            status = self.repo.status()

        index = self.repo.load_index()
        self.assertEqual(sorted(index.entries), ["link-dir"])
        self.assertEqual(index.entries["link-dir"].mode, "120000")
        self.assertEqual(self.repo.read_blob(index.entries["link-dir"].hash), b"../outside-dir")
        self.assertNotIn("link-dir/secret.txt", index.entries)
        self.assertNotIn("secret.txt", index.entries)
        self.assertEqual(status["staged"], [{"path": "link-dir", "status": "added"}])
        self.assertEqual(status["unstaged"], [])

    def test_add_dot_stages_directory_symlink_without_following_target(self):
        outside_dir = self.tmp_root / "outside-dir"
        outside_dir.mkdir()
        (outside_dir / "secret.txt").write_text("secret\n", encoding="utf-8")
        (self.root / "link-dir").mkdir()
        self.write("keep.txt", "keep\n")
        links = {"link-dir": "../outside-dir"}

        with self.fake_symlinks(links):
            self.repo.add(["."])
            status = self.repo.status()

        index = self.repo.load_index()
        self.assertEqual(sorted(index.entries), ["keep.txt", "link-dir"])
        self.assertEqual(index.entries["link-dir"].mode, "120000")
        self.assertEqual(self.repo.read_blob(index.entries["link-dir"].hash), b"../outside-dir")
        self.assertNotIn("link-dir/secret.txt", index.entries)
        self.assertNotIn("secret.txt", index.entries)
        self.assertEqual(
            status["staged"],
            [
                {"path": "keep.txt", "status": "added"},
                {"path": "link-dir", "status": "added"},
            ],
        )
        self.assertEqual(status["untracked"], [])

    def test_checkout_fails_on_symlink_when_os_symlink_unavailable(self):
        self.write("a.txt", "v1\n")
        self.write("link", "old regular file\n")
        self.repo.add(["."])
        base = self.commit("base with regular file")
        links_commit = self.craft_commit(
            "links",
            base,
            [
                ("100644", "a.txt", b"v1\n"),
                ("120000", "link", b"target.txt"),
                ("120000", "newlink", b"../outside.txt"),
            ],
            message="crafted symlink commit",
        )
        self.assertTrue(self.repo.refs.branch_exists("links"))
        self.assert_git_ok()
        before = self.snapshot()

        with patch("os.symlink", side_effect=OSError("symlink not permitted")):
            with self.assertRaises(MyGitError) as ctx:
                self.repo.checkout("links")
        message = str(ctx.exception)
        self.assertIn("symlink", message.lower())

        # Nothing was changed and no link target was written as a regular file.
        self.assertEqual(before, self.snapshot())
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "v1\n")
        self.assertEqual((self.root / "link").read_text(encoding="utf-8"), "old regular file\n")
        self.assertFalse((self.root / "newlink").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")
        self.assertEqual(self.repo.refs.head().commit, base)
        self.assertNotEqual(base, links_commit)
        leftovers = [p.name for p in self.root.iterdir() if "mygit-link" in p.name]
        self.assertEqual(leftovers, [])
        self.assert_git_ok()

    def test_write_symlink_file_replaces_existing_path_and_probe_cleans_up(self):
        """Mock a *working* os.symlink to exercise the temp-link + replace path."""
        self.write("existing.txt", "original\n")
        (self.root / "adir").mkdir()
        sha = self.repo.store.write_object("blob", b"target-path.txt")
        calls: list[Path] = []

        def fake_symlink(target, path):
            calls.append(Path(path))
            Path(path).write_bytes(os.fsencode(target))

        with patch("mygit.repo.os.symlink", side_effect=fake_symlink):
            self.repo._probe_symlink_support()
            probes = [p for p in (self.root / ".git").iterdir() if "mygit-symlink-probe" in p.name]
            self.assertEqual(probes, [])
            self.repo._write_worktree_file("existing.txt", "120000", sha)
            self.repo._write_worktree_file("newlink", "120000", sha)
            with self.assertRaises(MyGitError) as ctx:
                self.repo._write_worktree_file("adir", "120000", sha)
            self.assertIn("directory", str(ctx.exception).lower())

        self.assertEqual((self.root / "existing.txt").read_bytes(), b"target-path.txt")
        self.assertEqual((self.root / "newlink").read_bytes(), b"target-path.txt")
        self.assertTrue((self.root / "adir").is_dir())
        self.assertEqual(list((self.root / "adir").iterdir()), [])
        leftovers = [p.name for p in self.root.iterdir() if "mygit-link" in p.name]
        self.assertEqual(leftovers, [])
        temp_names = [p.name for p in calls if p.name.startswith(".existing.txt.mygit-link")]
        self.assertEqual(len(temp_names), 1, calls)

    def test_write_worktree_file_symlink_failure_never_writes_target_as_regular_file(self):
        self.write("existing.txt", "original\n")
        sha = self.repo.store.write_object("blob", b"target-path.txt")
        with patch("os.symlink", side_effect=OSError("symlink not permitted")):
            with self.assertRaises(MyGitError) as ctx:
                self.repo._write_worktree_file("existing.txt", "120000", sha)
            self.assertIn("symlink", str(ctx.exception).lower())
            # The existing file must survive the failed replacement...
            self.assertEqual((self.root / "existing.txt").read_bytes(), b"original\n")
            # ...and a brand-new link path must not appear at all.
            with self.assertRaises(MyGitError):
                self.repo._write_worktree_file("newlink", "120000", sha)
        self.assertFalse((self.root / "newlink").exists())
        self.assertEqual((self.root / "existing.txt").read_bytes(), b"original\n")
        leftovers = [
            p.name
            for p in self.root.iterdir()
            if "mygit-link" in p.name or "mygit-tmp" in p.name
        ]
        self.assertEqual(leftovers, [])


# ---------------------------------------------------------------------------
# P2-8: real symlinks (POSIX / hosts with symlink privilege only)
# ---------------------------------------------------------------------------


@unittest.skipUnless(REAL_SYMLINKS, SYMLINK_SKIP_REASON)
class RealSymlinkTests(RepoTestCase):
    """P2-8 end-to-end with real symlinks (skipped where os.symlink fails)."""

    def make_links(self) -> dict[str, str]:
        self.write("target.txt", "target content\n")
        (self.root / "dir-target").mkdir(exist_ok=True)
        self.write("dir-target/inside.txt", "inside\n")
        (self.tmp_root / "outside.txt").write_text("outside content\n", encoding="utf-8")
        links = {
            "link-in": "target.txt",
            "link-out": "../outside.txt",
            "link-dir": "dir-target",
            "dangling": "no-such-target.txt",
        }
        for name, target in links.items():
            if os.name == "nt" and name == "link-dir":
                os.symlink(target, self.root / name, target_is_directory=True)
            else:
                os.symlink(target, self.root / name)
        return links

    def test_real_symlinks_add_status_and_commit(self):
        links = self.make_links()
        self.repo.add(list(links))
        index = self.repo.load_index()
        for name, target in links.items():
            self.assertEqual(index.entries[name].mode, "120000", name)
            self.assertEqual(self.repo.read_blob(index.entries[name].hash), os.fsencode(target), name)
        self.assertNotIn("link-dir/inside.txt", index.entries)

        status = self.repo.status()
        self.assertEqual(
            [item["path"] for item in status["staged"]], sorted(links)
        )
        self.assertEqual(status["unstaged"], [])

        # Retarget one link and delete another; status must notice both.
        (self.root / "link-in").unlink()
        os.symlink("dir-target/inside.txt", self.root / "link-in")
        (self.root / "dangling").unlink()
        status = self.repo.status()
        self.assertEqual(
            status["unstaged"],
            [
                {"path": "dangling", "status": "deleted"},
                {"path": "link-in", "status": "modified"},
            ],
        )

        self.repo.add(["link-in", "dangling"])
        self.commit("symlinks")
        if helpers.git_available():
            tree = helpers.run_git(self.root, "ls-tree", "-r", "HEAD").stdout
            for name in ("link-in", "link-out", "link-dir"):
                self.assertRegex(tree, rf"120000 blob [0-9a-f]{{40}}\t{re.escape(name)}\b")
            self.assertNotIn("dangling", tree)
            self.assertEqual(
                helpers.run_git(self.root, "cat-file", "-p", "HEAD:link-in").stdout,
                "dir-target/inside.txt",
            )
            self.assert_git_ok()

    def test_real_symlinks_add_dot_stages_links_without_following_dir_target(self):
        self.make_links()
        self.repo.add(["."])
        index = self.repo.load_index()
        self.assertEqual(
            set(index.entries),
            {"link-in", "link-out", "link-dir", "dangling", "target.txt", "dir-target/inside.txt"},
        )
        self.assertEqual(index.entries["link-dir"].mode, "120000")
        self.assertEqual(self.repo.read_blob(index.entries["link-dir"].hash), b"dir-target")
        self.assertNotIn("link-dir/inside.txt", index.entries)

    def test_real_symlinks_checkout_roundtrip(self):
        self.write("target.txt", "target content\n")
        (self.root / "dir-target").mkdir()
        self.write("dir-target/inside.txt", "inside\n")
        self.repo.add(["."])
        self.commit("base without links")
        self.repo.create_branch("plain")

        links = self.make_links()
        self.repo.add(list(links))
        self.commit("add symlinks")

        result = self.repo.checkout("plain")
        self.assertEqual(result["branch"], "plain")
        for name in links:
            self.assertFalse(os.path.lexists(self.root / name), name)
        self.assertTrue((self.root / "target.txt").is_file())
        self.assertTrue(self.repo.status()["clean"])

        result = self.repo.checkout("main")
        self.assertEqual(result["branch"], "main")
        for name, target in links.items():
            self.assertTrue((self.root / name).is_symlink(), name)
            self.assertEqual(os.readlink(self.root / name), target, name)
        self.assertEqual((self.root / "link-in").read_text(encoding="utf-8"), "target content\n")
        self.assertEqual(
            (self.root / "link-dir" / "inside.txt").read_text(encoding="utf-8"), "inside\n"
        )
        self.assertTrue(self.repo.status()["clean"])
        if helpers.git_available():
            self.assert_git_ok()


@unittest.skipIf(REAL_SYMLINKS, "host can create real symlinks; covered by RealSymlinkTests")
class NoSymlinkHostTests(RepoTestCase):
    """P2-8 on hosts where os.symlink genuinely fails (e.g. this Windows host).

    Unlike ``SymlinkMockTests``, this exercises the real ``os.symlink`` failure
    path of the running OS (no mock), so checkout must fail before writing any
    link target as a regular file.
    """

    def test_real_os_symlink_failure_blocks_checkout_without_fallback(self):
        self.write("a.txt", "v1\n")
        self.write("link", "old regular file\n")
        self.repo.add(["."])
        base = self.commit("base with regular file")
        links_commit = self.craft_commit(
            "links",
            base,
            [
                ("100644", "a.txt", b"v1\n"),
                ("120000", "link", b"target.txt"),
                ("120000", "newlink", b"../outside.txt"),
            ],
            message="crafted symlink commit",
        )
        self.assertNotEqual(base, links_commit)
        self.assert_git_ok()
        before = self.snapshot()
        with self.assertRaises(MyGitError) as ctx:
            self.repo.checkout("links")
        message = str(ctx.exception)
        self.assertIn("symlink", message.lower())
        self.assertEqual(before, self.snapshot())
        self.assertEqual((self.root / "link").read_text(encoding="utf-8"), "old regular file\n")
        self.assertFalse((self.root / "newlink").exists())
        self.assertEqual(self.repo.refs.head().branch, "main")
        self.assert_git_ok()


if __name__ == "__main__":
    unittest.main()
