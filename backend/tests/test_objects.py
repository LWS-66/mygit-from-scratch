"""Unit tests for object formats and diff helpers."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.diff import count_patch_lines, make_patch
from mygit.objects import (
    Person,
    apply_delta,
    encode_commit,
    encode_tree,
    format_iso_date,
    is_binary_blob,
    object_hash,
    parse_commit,
    parse_tree,
    tree_sort_key,
)


class ObjectHashTests(unittest.TestCase):
    def test_blob_hash_matches_real_git(self):
        with tempfile.TemporaryDirectory(prefix="mygit-obj-") as tmp:
            path = Path(tmp) / "hello.txt"
            data = b"hello world\n"
            helpers.write_bytes(path, data)
            expected = helpers.run_git(tmp, "hash-object", "--no-filters", str(path)).stdout.strip()
            self.assertEqual(object_hash("blob", data), expected)

    def test_binary_blob_hash_matches_real_git(self):
        with tempfile.TemporaryDirectory(prefix="mygit-obj-") as tmp:
            data = bytes(range(256))
            path = helpers.write_bytes(Path(tmp) / "blob.bin", data)
            expected = helpers.run_git(tmp, "hash-object", "--no-filters", str(path)).stdout.strip()
            self.assertEqual(object_hash("blob", data), expected)

    def test_binary_detection(self):
        self.assertFalse(is_binary_blob(b"plain text\n"))
        self.assertFalse(is_binary_blob(b""))
        self.assertTrue(is_binary_blob(b"a\x00b"))
        self.assertTrue(is_binary_blob(b"\xff\xfe"))


class CommitFormatTests(unittest.TestCase):
    def test_commit_roundtrip(self):
        author = Person("kirito", "kirito@example.com")
        data = encode_commit(
            tree="a" * 40,
            parents=["b" * 40, "c" * 40],
            author=author,
            committer=author,
            author_ts=1797661800,
            author_tz="+0800",
            committer_ts=1797661800,
            committer_tz="+0800",
            message="feat: 测试提交\n\n正文第二段。",
        )
        parsed = parse_commit(data)
        self.assertEqual(parsed.tree, "a" * 40)
        self.assertEqual(parsed.parents, ["b" * 40, "c" * 40])
        self.assertEqual(parsed.author, author)
        self.assertEqual(parsed.committer, author)
        self.assertEqual(parsed.subject, "feat: 测试提交")
        self.assertEqual(parsed.message, "feat: 测试提交\n\n正文第二段。")
        self.assertEqual(parsed.author_date, "2026-12-19T14:30:00+08:00")
        self.assertEqual(parsed.commit_date, "2026-12-19T14:30:00+08:00")

    def test_iso_date_negative_offset(self):
        self.assertEqual(format_iso_date(0, "-0500"), "1969-12-31T19:00:00-05:00")

    def test_root_commit_has_no_parents(self):
        data = encode_commit(
            tree="d" * 40,
            parents=[],
            author=Person("a", "a@example.com"),
            committer=Person("a", "a@example.com"),
            author_ts=1,
            author_tz="+0000",
            committer_ts=1,
            committer_tz="+0000",
            message="root",
        )
        parsed = parse_commit(data)
        self.assertEqual(parsed.parents, [])
        self.assertEqual(parsed.message, "root")


class TreeFormatTests(unittest.TestCase):
    def test_tree_roundtrip_and_git_order(self):
        entries = [
            ("100644", "README.md", "1" * 40),
            ("40000", "components", "2" * 40),
            ("100644", "App.tsx", "3" * 40),
            ("40000", "lib", "4" * 40),
            ("100644", "main.tsx", "5" * 40),
        ]
        data = encode_tree(entries)
        parsed = parse_tree(data)
        # Git sorts byte-wise, with directories compared as "name/".
        self.assertEqual(
            [entry.name for entry in parsed],
            ["App.tsx", "README.md", "components", "lib", "main.tsx"],
        )
        self.assertEqual(parsed[0].hash, "3" * 40)
        self.assertEqual(parsed[2].type, "tree")
        self.assertEqual(parsed[2].display_mode, "40000")
        self.assertEqual(parsed[0].display_mode, "100644")

    def test_git_can_read_our_tree(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory(prefix="mygit-tree-") as tmp:
            root = Path(tmp)
            helpers.run_git(root, "init", "-b", "main")
            blob_data = b"hello\n"
            helpers.write_bytes(root / "hello.txt", blob_data)
            expected_blob = helpers.run_git(root, "hash-object", "-w", "hello.txt").stdout.strip()
            tree_data = encode_tree([("100644", "hello.txt", expected_blob)])
            tree_hash = object_hash("tree", tree_data)
            # Write the tree via git hash-object -t tree -w
            import subprocess

            proc = subprocess.run(
                ["git", "hash-object", "-t", "tree", "-w", "--stdin"],
                cwd=tmp,
                input=tree_data,
                capture_output=True,
                env=helpers.base_env(),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.decode().strip(), tree_hash)
            listing = helpers.run_git(root, "ls-tree", tree_hash).stdout.strip()
            self.assertEqual(listing, f"100644 blob {expected_blob}\thello.txt")

    def test_sort_key_directory_slash(self):
        self.assertEqual(tree_sort_key("abc", False), b"abc")
        self.assertEqual(tree_sort_key("abc", True), b"abc/")


class DeltaTests(unittest.TestCase):
    def test_copy_and_insert_delta(self):
        base = b"hello world\n"
        # copy first 6 bytes, insert "XYZ", copy remaining 6 bytes
        delta = bytearray()
        delta += b"\x0c"  # src size 12
        delta += b"\x0f"  # dst size 15
        # copy offset=0, size=6: cmd 0x80|0x01|0x10, offset byte 0, size byte 6
        delta += bytes([0x91, 0x00, 0x06])
        # insert 3 bytes: cmd 0x03 + data
        delta += bytes([0x03]) + b"XYZ"
        # copy offset=6, size=6
        delta += bytes([0x91, 0x06, 0x06])
        self.assertEqual(apply_delta(base, bytes(delta)), b"hello XYZworld\n")

    def test_bad_delta_size_raises(self):
        from mygit.errors import CorruptObject

        with self.assertRaises(CorruptObject):
            apply_delta(b"a", b"\x02\x01")


class DiffTests(unittest.TestCase):
    def test_added_file_patch_counts(self):
        result = make_patch(None, b"one\ntwo\n", "a.txt", new_mode="100644")
        self.assertFalse(result.binary)
        self.assertEqual(result.additions, 2)
        self.assertEqual(result.deletions, 0)
        self.assertIn("diff --git a/a.txt b/a.txt", result.patch)
        self.assertIn("new file mode 100644", result.patch)
        self.assertIn("--- /dev/null", result.patch)
        self.assertIn("@@ -0,0 +1,2 @@", result.patch)
        self.assertIn("+one\n+two\n", result.patch)
        self.assertFalse(result.truncated)

    def test_modified_file_patch_counts(self):
        old = b"one\ntwo\nthree\n"
        new = b"one\nTWO\nthree\nfour\n"
        result = make_patch(old, new, "a.txt")
        self.assertEqual(result.deletions, 1)
        self.assertEqual(result.additions, 2)
        self.assertIn("-two", result.patch)
        self.assertIn("+TWO", result.patch)
        self.assertIn("+four", result.patch)

    def test_deleted_file_patch(self):
        result = make_patch(b"gone\n", None, "gone.txt", old_mode="100644")
        self.assertEqual(result.deletions, 1)
        self.assertEqual(result.additions, 0)
        self.assertIn("deleted file mode 100644", result.patch)
        self.assertIn("+++ /dev/null", result.patch)

    def test_binary_patch(self):
        result = make_patch(b"\x00\x01", b"\x00\x02", "bin.dat")
        self.assertTrue(result.binary)
        self.assertEqual(result.patch, "")
        self.assertEqual((result.additions, result.deletions), (0, 0))

    def test_same_content_no_patch(self):
        result = make_patch(b"same\n", b"same\n", "a.txt")
        self.assertEqual(result.patch, "")
        self.assertEqual((result.additions, result.deletions), (0, 0))

    def test_truncated_patch(self):
        old = b""
        new = (("x" * 50 + "\n") * 500).encode("utf-8")  # > 25 KB
        result = make_patch(old, new, "big.txt", budget=1000)
        self.assertTrue(result.truncated)
        self.assertLessEqual(len(result.patch.encode("utf-8")), 1000)
        self.assertEqual(result.additions, 500)

    def test_count_patch_lines_ignores_headers(self):
        diff_lines = [
            "--- a/x",
            "+++ b/x",
            "@@ -1,2 +1,2 @@",
            " keep",
            "-old",
            "+new",
            "+added",
            " context",
        ]
        self.assertEqual(count_patch_lines(diff_lines), (2, 1))


if __name__ == "__main__":
    unittest.main()
