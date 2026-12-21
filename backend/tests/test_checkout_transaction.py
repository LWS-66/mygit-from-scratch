"""Fault-injection tests for checkout backup and rollback."""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.errors import MyGitError
from mygit.index import Index
from mygit.refs import RefStore
from mygit.repo import Repository


def _same_path(left, right) -> bool:
    """Compare paths through the same alias expansion checkout uses."""
    return Path(left).resolve() == Path(right).resolve()


class CheckoutTransactionTests(unittest.TestCase):
    ENV = {
        "GIT_AUTHOR_NAME": "kirito",
        "GIT_AUTHOR_EMAIL": "kirito@example.com",
        "GIT_COMMITTER_NAME": "kirito",
        "GIT_COMMITTER_EMAIL": "kirito@example.com",
        "GIT_AUTHOR_DATE": "2026-12-15T12:00:00+08:00",
        "GIT_COMMITTER_DATE": "2026-12-15T12:00:00+08:00",
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-checkout-tx-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name) / "repo"
        self.root.mkdir()
        self._old_cwd = os.getcwd()
        os.chdir(self.root)
        self._env = patch.dict(os.environ, self.ENV)
        self._env.start()
        self.repo = Repository.init(self.root)
        helpers.write_text(self.root / "a.txt", "a-v1\n")
        helpers.write_text(self.root / "dir/b.txt", "b-v1\n")
        script = helpers.write_text(self.root / "script.sh", "#!/bin/sh\necho v1\n")
        if os.name != "nt":
            script.chmod(0o755)
        self.repo.add(["."])
        self.base = self.repo.commit("base")["hash"]
        self.repo.create_branch("target")

        helpers.write_text(self.root / "a.txt", "a-v2\n")
        helpers.write_text(self.root / "dir/b.txt", "b-v2\n")
        helpers.write_text(self.root / "script.sh", "#!/bin/sh\necho v2\n")
        helpers.write_text(self.root / "main-only.txt", "remove me on switch\n")
        self.repo.add(["."])
        self.main = self.repo.commit("main changes")["hash"]

    def tearDown(self):
        self._env.stop()
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def snapshot(self) -> dict:
        worktree: dict[str, tuple] = {}
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root).as_posix()
            if rel == ".git" or rel.startswith(".git/"):
                continue
            if path.is_symlink():
                worktree[rel] = ("symlink", os.readlink(path))
            elif path.is_dir():
                if os.name == "nt":
                    worktree[rel] = ("dir",)
                else:
                    info = path.stat()
                    worktree[rel] = ("dir", stat.S_IMODE(info.st_mode), info.st_mtime_ns)
            else:
                worktree[rel] = ("file", path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
        git_dir = self.root / ".git"
        refs = {
            path.relative_to(git_dir).as_posix(): path.read_bytes()
            for path in sorted((git_dir / "refs").rglob("*"))
            if path.is_file()
        }
        return {
            "worktree": worktree,
            "head": (git_dir / "HEAD").read_bytes(),
            "index": (git_dir / "index.mygit.json").read_bytes(),
            "refs": refs,
        }

    def backups(self) -> list[Path]:
        return sorted(self.repo.git_dir.glob(".mygit-checkout-backup-*"))

    def test_write_failure_restores_worktree_index_head_and_modes(self):
        before = self.snapshot()
        original = Path.write_bytes
        failed = {"value": False}

        def flaky_write(path, data):
            if _same_path(path, self.root / "dir" / "b.txt") and not failed["value"]:
                failed["value"] = True
                raise OSError("simulated disk full during checkout write")
            return original(path, data)

        with patch.object(Path, "write_bytes", flaky_write):
            with self.assertRaisesRegex(OSError, "simulated disk full"):
                self.repo.checkout("target")

        self.assertTrue(failed["value"])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.backups(), [])

    def test_removal_failure_rolls_back_before_any_partial_state(self):
        before = self.snapshot()
        original_unlink = Path.unlink
        failed = {"value": False}

        def flaky_unlink(path, *args, **kwargs):
            if _same_path(path, self.root / "main-only.txt") and not failed["value"]:
                failed["value"] = True
                raise OSError("simulated removal failure")
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", flaky_unlink):
            with self.assertRaisesRegex(MyGitError, "cannot remove tracked file"):
                self.repo.checkout("target")

        self.assertTrue(failed["value"])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.backups(), [])

    def test_index_save_failure_rolls_back_already_written_worktree(self):
        before = self.snapshot()
        with patch.object(Index, "save", side_effect=OSError("simulated index write failure")):
            with self.assertRaisesRegex(OSError, "simulated index write failure"):
                self.repo.checkout("target")
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.backups(), [])

    def test_head_failure_after_creating_branch_removes_branch_and_restores_all(self):
        before = self.snapshot()
        with patch.object(RefStore, "write_head_symbolic", side_effect=OSError("simulated HEAD failure")):
            with self.assertRaisesRegex(OSError, "simulated HEAD failure"):
                self.repo.checkout("new/topic", create=True)
        self.assertEqual(before, self.snapshot())
        self.assertNotIn("new/topic", [item["name"] for item in self.repo.branch_list()])
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.repo.refs.head().commit, self.main)

    def test_successful_checkout_cleans_backup_and_leaves_clean_status(self):
        result = self.repo.checkout("target")
        self.assertEqual(result["commit"], self.base)
        self.assertEqual(self.backups(), [])
        self.assertTrue(self.repo.status()["clean"])
        self.assertFalse((self.root / "main-only.txt").exists())
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "a-v1\n")

    def test_incomplete_rollback_keeps_backup_and_reports_location(self):
        triggered = {"value": False}
        original_copy2 = shutil.copy2

        def fail_head(*_args, **_kwargs):
            triggered["value"] = True
            raise OSError("simulated HEAD failure for rollback failure")

        def flaky_copy2(source, destination, *args, **kwargs):
            if triggered["value"]:
                raise OSError("simulated restore copy failure")
            return original_copy2(source, destination, *args, **kwargs)

        with patch.object(RefStore, "write_head_symbolic", side_effect=fail_head), patch(
            "mygit.repo.shutil.copy2", side_effect=flaky_copy2
        ):
            with self.assertRaises(MyGitError) as ctx:
                self.repo.checkout("new/topic", create=True)

        message = str(ctx.exception)
        self.assertIn("could not be fully rolled back", message)
        self.assertIn("backup retained", message)
        retained = self.backups()
        self.assertEqual(len(retained), 1)
        self.assertIn(str(retained[0]), message)
        self.assertTrue((retained[0] / "files" / "a.txt").is_file())
        self.assertTrue((retained[0] / "metadata" / "HEAD").is_file())
        self.assertTrue((retained[0] / "metadata" / "index.mygit.json").is_file())

    def test_failed_head_restore_leaves_original_head_and_index_in_backup(self):
        before = self.snapshot()
        original_write_head = RefStore.write_head_symbolic
        original_copy2 = shutil.copy2

        def write_head_then_fail(refstore, branch):
            original_write_head(refstore, branch)
            raise OSError("simulated failure after HEAD bytes were replaced")

        def fail_head_restore(source, destination, *args, **kwargs):
            if _same_path(destination, self.repo.git_dir / "HEAD") and Path(source).parent.name == "metadata":
                raise OSError("simulated failure restoring HEAD")
            return original_copy2(source, destination, *args, **kwargs)

        with patch.object(RefStore, "write_head_symbolic", write_head_then_fail), patch(
            "mygit.repo.shutil.copy2", side_effect=fail_head_restore
        ):
            with self.assertRaises(MyGitError) as ctx:
                self.repo.checkout("new/topic", create=True)

        message = str(ctx.exception)
        retained = self.backups()
        self.assertEqual(len(retained), 1)
        self.assertIn("restore HEAD", message)
        self.assertIn(str(retained[0]), message)
        self.assertEqual((retained[0] / "metadata" / "HEAD").read_bytes(), before["head"])
        self.assertEqual(
            (retained[0] / "metadata" / "index.mygit.json").read_bytes(), before["index"]
        )
        self.assertEqual((retained[0] / "files" / "a.txt").read_bytes(), b"a-v2\n")

    @unittest.skipIf(os.name == "nt", "real symlink rollback test runs on POSIX")
    def test_rollback_restores_a_replaced_symlink(self):
        (self.root / "link").symlink_to("dir", target_is_directory=True)
        self.repo.add(["link"])
        self.repo.commit("add tracked symlink")
        before = self.snapshot()
        original = Path.write_bytes
        failed = {"value": False}

        def flaky_write(path, data):
            if _same_path(path, self.root / "dir" / "b.txt") and not failed["value"]:
                failed["value"] = True
                raise OSError("simulated write failure after symlink removal")
            return original(path, data)

        with patch.object(Path, "write_bytes", flaky_write):
            with self.assertRaises(OSError):
                self.repo.checkout("target")

        self.assertTrue(failed["value"])
        self.assertEqual(before, self.snapshot())
        self.assertTrue((self.root / "link").is_symlink())
        self.assertTrue((self.root / "link").is_dir())
        self.assertEqual(self.backups(), [])

    @unittest.skipIf(os.name == "nt", "POSIX directory metadata rollback test")
    def test_rollback_restores_restrictive_directory_mode_and_mtime(self):
        private = self.root / "private"
        private.mkdir()
        helpers.write_text(private / "secret.txt", "protected\n")
        self.repo.add(["private"])
        self.repo.commit("add protected directory")
        private.chmod(0o700)
        private_mtime_ns = 1_700_000_000_123_456_789
        os.utime(private, ns=(private_mtime_ns, private_mtime_ns))
        before = self.snapshot()
        original = Path.write_bytes
        failed = {"value": False}

        def flaky_write(path, data):
            if _same_path(path, self.root / "dir" / "b.txt") and not failed["value"]:
                failed["value"] = True
                raise OSError("simulated write failure after protected directory removal")
            return original(path, data)

        with patch.object(Path, "write_bytes", flaky_write):
            with self.assertRaises(OSError):
                self.repo.checkout("target")

        self.assertTrue(failed["value"])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o700)
        self.assertEqual(private.stat().st_mtime_ns, private_mtime_ns)
        self.assertEqual((private / "secret.txt").read_text(encoding="utf-8"), "protected\n")
        self.assertEqual(self.backups(), [])


if __name__ == "__main__":
    unittest.main()
