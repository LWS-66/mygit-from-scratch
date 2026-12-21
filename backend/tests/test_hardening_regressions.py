"""Regression tests for v0.1.x index, checkout and CLI hardening."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.errors import CorruptObject, MyGitError
from mygit.index import Index
from mygit.objects import Person, encode_commit, parse_tree
from mygit.refs import validate_branch_name
from mygit.repo import Repository, _validate_checkout_path


class HardeningTestCase(unittest.TestCase):
    IDENTITY_ENV = {
        "GIT_AUTHOR_NAME": "kirito",
        "GIT_AUTHOR_EMAIL": "kirito@example.com",
        "GIT_COMMITTER_NAME": "kirito",
        "GIT_COMMITTER_EMAIL": "kirito@example.com",
        "GIT_AUTHOR_DATE": "2026-12-15T12:00:00+08:00",
        "GIT_COMMITTER_DATE": "2026-12-15T12:00:00+08:00",
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-hardening-", ignore_cleanup_errors=True)
        self.tmp_root = Path(self._tmp.name)
        self.root = self.tmp_root / "repo"
        self.root.mkdir()
        self._old_cwd = os.getcwd()
        os.chdir(self.root)
        self._env_patch = patch.dict(os.environ, self.IDENTITY_ENV)
        self._env_patch.start()
        self.repo = Repository.init(self.root)
        helpers.write_text(self.root / "a.txt", "a-v1\n")
        helpers.write_text(self.root / "dir/b.txt", "b-v1\n")
        self.repo.add(["."])
        self.base_head = self.repo.commit("base")["hash"]

    def tearDown(self):
        self._env_patch.stop()
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def remove_index(self) -> None:
        (self.repo.git_dir / "index.mygit.json").unlink(missing_ok=True)

    def craft_commit(
        self,
        branch: str,
        entries: list[tuple[str, str, bytes]],
        *,
        parent: str | None = None,
    ) -> tuple[str, dict[str, str]]:
        tree_parts: list[bytes] = []
        hashes: dict[str, str] = {}
        for mode, name, data in entries:
            sha = self.repo.store.write_object("blob", data)
            hashes[name] = sha
            tree_parts.append(f"{mode} {name}".encode("utf-8") + b"\0" + bytes.fromhex(sha))
        tree = self.repo.store.write_object("tree", b"".join(tree_parts))
        commit_bytes = encode_commit(
            tree=tree,
            parents=[parent] if parent else [],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=1797663000,
            author_tz="+0800",
            committer_ts=1797663000,
            committer_tz="+0800",
            message="crafted hardening fixture",
        )
        commit = self.repo.store.write_object("commit", commit_bytes)
        self.repo.refs.write_branch(branch, commit)
        return commit, hashes

    def run_bytes(self, executable: str, *args: str) -> subprocess.CompletedProcess[bytes]:
        command = [sys.executable, "-m", "mygit", *args] if executable == "mygit" else ["git", *args]
        return subprocess.run(
            command,
            cwd=self.root,
            env=helpers.base_env(),
            capture_output=True,
            timeout=60,
            check=False,
        )


class MissingIndexTests(HardeningTestCase):
    def test_head_with_gitlink_is_refused_without_dropping_it(self):
        self.repo.create_branch("feature")
        a_blob = self.repo.store.write_object("blob", b"a-v2\n")
        tree = self.repo.store.write_object(
            "tree",
            b"100644 a.txt\0"
            + bytes.fromhex(a_blob)
            + b"160000 sub\0"
            + bytes.fromhex(self.base_head),
        )
        commit_bytes = encode_commit(
            tree=tree,
            parents=[self.base_head],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=1797663000,
            author_tz="+0800",
            committer_ts=1797663000,
            committer_tz="+0800",
            message="HEAD with a gitlink",
        )
        gitlink_head = self.repo.store.write_object("commit", commit_bytes)
        self.repo.refs.write_branch("main", gitlink_head)
        self.remove_index()

        operations = {
            "status": lambda: self.repo.status(),
            "add": lambda: self.repo.add(["a.txt"]),
            "commit": lambda: self.repo.commit("must not drop gitlink"),
            "checkout": lambda: self.repo.checkout("feature"),
            "diff": lambda: self.repo.diff(),
        }
        for name, operation in operations.items():
            with self.subTest(operation=name):
                with self.assertRaisesRegex(MyGitError, "submodule/gitlink"):
                    operation()
                self.assertEqual(self.repo.refs.head().commit, gitlink_head)

        entries = self.repo.flat_tree(tree, include_gitlinks=True)
        self.assertEqual(entries["sub"], ("160000", self.base_head))
        self.assertEqual(self.repo.refs.head().commit, gitlink_head)

    def test_direct_commit_with_missing_index_does_not_move_head_or_write_empty_tree(self):
        self.remove_index()

        with self.assertRaisesRegex(MyGitError, "nothing to commit"):
            self.repo.commit("must not create an empty snapshot")

        self.assertEqual(self.repo.refs.head().commit, self.base_head)
        self.assertFalse((self.repo.git_dir / "index.mygit.json").exists())
        head_tree = self.repo.read_commit(self.base_head).tree
        self.assertEqual(set(self.repo.flat_tree(head_tree)), {"a.txt", "dir/b.txt"})

    def test_allow_empty_with_missing_index_preserves_head_tree(self):
        self.remove_index()
        old_tree = self.repo.read_commit(self.base_head).tree

        result = self.repo.commit("explicit empty commit", allow_empty=True)

        self.assertEqual(result["parents"], [self.base_head])
        self.assertEqual(result["tree"], old_tree)
        self.assertEqual(set(self.repo.flat_tree(result["tree"])), {"a.txt", "dir/b.txt"})

    def test_first_add_from_head_preserves_unmodified_files(self):
        self.remove_index()
        helpers.write_text(self.root / "a.txt", "a-v2\n")

        self.repo.add(["a.txt"])
        self.assertEqual(
            {entry.path for entry in self.repo.load_index().entries.values()},
            {"a.txt", "dir/b.txt"},
        )
        result = self.repo.commit("change only a")

        self.assertEqual(set(self.repo.flat_tree(result["tree"])), {"a.txt", "dir/b.txt"})
        self.assertEqual(self.repo.read_blob(self.repo.flat_tree(result["tree"])["a.txt"][1]), b"a-v2\n")
        self.assertEqual(self.repo.read_blob(self.repo.flat_tree(result["tree"])["dir/b.txt"][1]), b"b-v1\n")
        if helpers.git_available():
            self.assertEqual(helpers.run_git(self.root, "fsck").returncode, 0)

    def test_status_with_missing_index_starts_clean_from_head(self):
        self.remove_index()

        status = self.repo.status()

        self.assertTrue(status["clean"], status)
        self.assertEqual(status["staged"], [])
        self.assertEqual(status["unstaged"], [])
        self.assertEqual(status["untracked"], [])

    def test_checkout_with_missing_index_uses_head_as_current_tree(self):
        self.repo.create_branch("feature")
        helpers.write_text(self.root / "a.txt", "a-v2\n")
        self.repo.add(["a.txt"])
        self.repo.commit("main v2")
        self.remove_index()

        self.repo.checkout("feature")

        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "a-v1\n")
        self.assertEqual((self.root / "dir/b.txt").read_text(encoding="utf-8"), "b-v1\n")
        self.assertEqual(self.repo.refs.head().commit, self.base_head)

    def test_explicit_delete_all_still_works_with_missing_index(self):
        self.remove_index()
        (self.root / "a.txt").unlink()
        (self.root / "dir/b.txt").unlink()
        (self.root / "dir").rmdir()

        self.repo.add(["."])
        result = self.repo.commit("explicitly remove every tracked file")

        self.assertEqual(self.repo.flat_tree(result["tree"]), {})


class CatFileBytesTests(HardeningTestCase):
    def test_cat_file_p_preserves_blob_bytes_and_matches_real_git(self):
        payload = b"no-final-newline\0\xff"
        helpers.write_bytes(self.root / "binary.dat", payload)
        sha = helpers.run_cli(self.root, "hash-object", "-w", "binary.dat").stdout.strip()

        ours = self.run_bytes("mygit", "cat-file", "-p", sha)
        self.assertEqual(ours.returncode, 0, ours.stderr)
        self.assertEqual(ours.stdout, payload)

        if helpers.git_available():
            theirs = self.run_bytes("git", "cat-file", "-p", sha)
            self.assertEqual(theirs.returncode, 0, theirs.stderr)
            self.assertEqual(theirs.stdout, payload)
            self.assertEqual(ours.stdout, theirs.stdout)


class BranchNameTests(HardeningTestCase):
    def test_branch_validation_matches_real_git_representative_cases(self):
        cases = {
            "HEAD": False,
            "@": True,
            ".hidden": False,
            "feature/.hidden": False,
            "feature/x.lock/y": False,
            "feature.lock/y": False,
            "foo\tbar": False,
            "foo\nbar": False,
            "foo\x7fbar": False,
            "foo@bar": True,
            "feature/sub": True,
            "中文分支": True,
            "release-1.0": True,
            "foo.bar": True,
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                if helpers.git_available():
                    git_result = helpers.run_git(self.root, "check-ref-format", "--branch", name, check=False)
                    self.assertEqual(git_result.returncode == 0, expected, name)
                if expected:
                    self.assertEqual(validate_branch_name(name), name)
                else:
                    with self.assertRaises(MyGitError):
                        validate_branch_name(name)


class CheckoutPathTests(HardeningTestCase):
    def test_parse_tree_rejects_entry_name_with_slash(self):
        raw = b"100644 dir/file\0" + bytes.fromhex("0" * 40)
        with self.assertRaises(CorruptObject):
            parse_tree(raw)

    def test_checkout_rejects_dotdot_tree_without_writing_outside(self):
        self.craft_commit("malicious", [("100644", "../outside", b"attack")], parent=self.base_head)
        outside = self.tmp_root / "outside"

        with self.assertRaises(MyGitError):
            self.repo.checkout("malicious")

        self.assertFalse(outside.exists())
        self.assertEqual(self.repo.refs.head().commit, self.base_head)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "a-v1\n")

    def test_checkout_rejects_malicious_old_index_before_deleting_outside_file(self):
        self.repo.create_branch("feature")
        _commit, hashes = self.craft_commit(
            "main", [("100644", "../outside", b"attack")], parent=self.base_head
        )
        outside = self.tmp_root / "outside"
        outside.write_bytes(b"attack")
        index = Index(self.repo.git_dir)
        index.set_entry("../outside", "100644", hashes["../outside"])
        index.save()

        with self.assertRaises(MyGitError):
            self.repo.checkout("feature")

        self.assertEqual(outside.read_bytes(), b"attack")

    def test_windows_checkout_path_rules_cover_case_drive_and_reserved_names(self):
        invalid = [
            ".GIT/HEAD",
            "GIT~1/config",
            "git~1/config",
            ".git~1/config",
            "nested/.Git/config",
            "C:/tmp/x",
            "../outside",
            "foo/../outside",
            "foo\\..\\outside",
            "CON",
            "dir/file.txt:ads",
            "dir/a*b",
            "dir/file.",
            "dir/file ",
        ]
        for rel in invalid:
            with self.subTest(rel=rel):
                with self.assertRaises(MyGitError):
                    _validate_checkout_path(rel, windows=True)
        self.assertEqual(_validate_checkout_path("dir/.hidden", windows=True), "dir/.hidden")
        self.assertEqual(_validate_checkout_path("dir/normal.txt", windows=True), "dir/normal.txt")

    @unittest.skipIf(os.name == "nt", "real symlink-parent escape test runs on POSIX")
    def test_checkout_rejects_symlink_parent_escape(self):
        outside_dir = self.tmp_root / "outside-dir"
        outside_dir.mkdir()
        (self.root / "link").symlink_to(outside_dir, target_is_directory=True)
        tree = self.repo.store.write_object(
            "tree", b"100644 escape.txt\0" + bytes.fromhex(self.repo.store.write_object("blob", b"attack"))
        )
        root_tree = self.repo.store.write_object(
            "tree", b"40000 link\0" + bytes.fromhex(tree)
        )
        commit_bytes = encode_commit(
            tree=root_tree,
            parents=[self.base_head],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=1797663000,
            author_tz="+0800",
            committer_ts=1797663000,
            committer_tz="+0800",
            message="symlink parent fixture",
        )
        commit = self.repo.store.write_object("commit", commit_bytes)
        self.repo.refs.write_branch("symlink-escape", commit)

        with self.assertRaises(MyGitError):
            self.repo.checkout("symlink-escape")

        self.assertFalse((outside_dir / "escape.txt").exists())

    @unittest.skipIf(os.name == "nt", "real symlink replacement test runs on POSIX")
    def test_checkout_can_replace_tracked_symlink_with_directory(self):
        outside_dir = self.tmp_root / "outside-dir"
        outside_dir.mkdir()
        self.repo.create_branch("feature")
        (self.root / "link").symlink_to(outside_dir, target_is_directory=True)
        self.repo.add(["link"])
        self.repo.commit("track external symlink")

        blob = self.repo.store.write_object("blob", b"safe")
        subtree = self.repo.store.write_object("tree", b"100644 file.txt\0" + bytes.fromhex(blob))
        root_tree = self.repo.store.write_object("tree", b"40000 link\0" + bytes.fromhex(subtree))
        commit_bytes = encode_commit(
            tree=root_tree,
            parents=[self.base_head],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=1797663000,
            author_tz="+0800",
            committer_ts=1797663000,
            committer_tz="+0800",
            message="replace symlink with directory",
        )
        target = self.repo.store.write_object("commit", commit_bytes)
        self.repo.refs.write_branch("feature", target)

        result = self.repo.checkout("feature")

        self.assertEqual(result["commit"], target)
        self.assertFalse((self.root / "link").is_symlink())
        self.assertEqual((self.root / "link/file.txt").read_bytes(), b"safe")
        self.assertFalse((outside_dir / "file.txt").exists())


if __name__ == "__main__":
    unittest.main()
