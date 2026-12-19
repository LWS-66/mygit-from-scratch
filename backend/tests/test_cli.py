"""End-to-end CLI tests, including cross-validation with real git."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mygit-cli-")
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir(parents=True, exist_ok=True)
        helpers.run_cli(self.repo, "init")

    def tearDown(self):
        self._tmp.cleanup()

    # -- helpers -----------------------------------------------------------

    def cli(self, *args, check=True, extra_env=None):
        return helpers.run_cli(self.repo, *args, check=check, extra_env=extra_env)

    def git(self, *args, check=True):
        return helpers.run_git(self.repo, *args, check=check)

    def write(self, rel: str, text: str) -> None:
        helpers.write_text(self.repo / rel, text)

    def commit(self, message: str, day: int, hour: int = 12, allow_empty: bool = False):
        args = ["commit", "-m", message]
        if allow_empty:
            args.append("--allow-empty")
        return self.cli(*args, extra_env=helpers.commit_date(day, hour))


class HashAndCatFileTests(CliTestCase):
    def test_hash_object_matches_git_and_cat_file_roundtrip(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        helpers.write_bytes(self.repo / "hello.txt", b"hello world\n")
        our_hash = self.cli("hash-object", "hello.txt").stdout.strip()
        git_hash = self.git("hash-object", "--no-filters", "hello.txt").stdout.strip()
        self.assertEqual(our_hash, git_hash)
        self.assertEqual(len(our_hash), 40)

        written = self.cli("hash-object", "-w", "hello.txt").stdout.strip()
        self.assertEqual(written, our_hash)
        self.assertEqual(self.cli("cat-file", "-t", our_hash).stdout.strip(), "blob")
        self.assertEqual(self.cli("cat-file", "-p", our_hash).stdout, "hello world\n")
        self.assertEqual(self.cli("cat-file", "-s", our_hash).stdout.strip(), "12")
        self.assertEqual(self.cli("cat-file", "-p", our_hash[:6]).stdout, "hello world\n")
        # real git can read the object mygit wrote
        self.assertEqual(self.git("cat-file", "-p", our_hash).stdout, "hello world\n")
        self.assertEqual(self.git("cat-file", "-t", our_hash).stdout.strip(), "blob")

    def test_cat_file_commit_and_tree_match_real_git(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        self.write("a.txt", "alpha\n")
        self.write("src/b.py", "print(1)\n")
        self.cli("add", ".")
        self.commit("initial", 15)
        head = self.git("rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self.cli("cat-file", "-t", head).stdout.strip(), "commit")
        ours = self.cli("cat-file", "-p", head).stdout
        theirs = self.git("cat-file", "-p", head).stdout
        self.assertEqual(ours, theirs)
        self.assertEqual(self.cli("cat-file", "-s", head).stdout.strip(), str(len(theirs.encode("utf-8"))))

        tree_hash = re.search(r"^tree ([0-9a-f]{40})$", theirs, re.M).group(1)
        our_tree = self.cli("cat-file", "-p", tree_hash).stdout
        git_tree = self.git("ls-tree", tree_hash).stdout
        self.assertEqual(our_tree, git_tree)
        self.assertIn("a.txt", our_tree)
        self.assertIn("src", our_tree)

    def test_cat_file_errors(self):
        helpers.write_bytes(self.repo / "x.txt", b"x")
        sha = self.cli("hash-object", "-w", "x.txt").stdout.strip()
        missing = self.cli("cat-file", "-p", "0" * 40, check=False)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("not found", missing.stderr)
        too_short = self.cli("cat-file", "-p", "ab", check=False)
        self.assertEqual(too_short.returncode, 1)
        self.assertNotEqual(sha, "")


class WorkflowTests(CliTestCase):
    def test_full_workflow_and_git_interop(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        self.write("README.md", "# mygit demo\n")
        self.write("src/a.py", "print(1)\n")
        self.write("src/util.py", "def add(a, b):\n    return a + b\n")
        self.write("docs/中文 笔记.md", "# 笔记\n")

        self.cli("add", ".")
        status = self.cli("status").stdout
        self.assertIn("Changes to be committed:", status)
        self.assertIn("new file:   README.md", status)
        self.assertIn("new file:   src/a.py", status)
        self.assertNotIn("Untracked files:", status)
        self.commit("chore: initial commit", 15)
        self.assertIn("nothing to commit, working tree clean", self.cli("status").stdout)

        self.write("src/a.py", "print(2)\nprint(3)\n")
        status = self.cli("status").stdout
        self.assertIn("Changes not staged for commit:", status)
        self.assertIn("modified:   src/a.py", status)
        diff = self.cli("diff").stdout
        self.assertIn("diff --git a/src/a.py b/src/a.py", diff)
        self.assertIn("-print(1)", diff)
        self.assertIn("+print(2)", diff)
        self.assertIn("+print(3)", diff)
        self.cli("add", "src/a.py")
        staged_diff = self.cli("diff", "--staged").stdout
        self.assertIn("-print(1)", staged_diff)
        self.assertEqual(self.cli("diff").stdout, "")
        self.commit("feat: update a.py", 16)

        # Branch + checkout
        self.cli("branch", "feature")
        branches = self.cli("branch").stdout
        self.assertIn("* main", branches)
        self.assertIn("  feature", branches)
        self.cli("checkout", "feature")
        self.write("feature.txt", "only on feature\n")
        self.write("src/a.py", "print(99)\n")
        self.cli("add", ".")
        self.commit("feat: feature branch work", 17)
        self.cli("checkout", "main")
        self.assertTrue((self.repo / "README.md").exists())
        self.assertFalse((self.repo / "feature.txt").exists())
        self.assertEqual((self.repo / "src/a.py").read_text(encoding="utf-8"), "print(2)\nprint(3)\n")
        self.assertEqual(self.cli("diff").stdout, "")

        oneline = self.cli("log", "--oneline").stdout
        self.assertIn("feat: update a.py", oneline)
        self.assertNotIn("feature branch work", oneline)
        graph = self.cli("log", "--graph", "--oneline").stdout
        self.assertIn("*", graph)

        # Real git must be able to read everything mygit created.
        fsck = self.git("fsck")
        self.assertEqual(fsck.stderr.strip(), "", fsck.stderr)
        subjects = self.git("log", "--all", "--format=%s").stdout.splitlines()
        self.assertIn("feat: feature branch work", subjects)
        self.assertIn("feat: update a.py", subjects)
        self.assertIn("chore: initial commit", subjects)
        self.assertIn("feature", self.git("branch", "--format=%(refname:short)").stdout)
        tree_files = self.git(
            "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "HEAD"
        ).stdout.splitlines()
        self.assertIn("docs/中文 笔记.md", tree_files)
        self.assertIn("src/a.py", tree_files)
        show = self.git("show", "--stat", "--oneline", "HEAD").stdout
        self.assertIn("feat: update a.py", show)
        # Diff between two trees is also readable by real git.
        diff_git = self.git("diff", "HEAD~1", "HEAD").stdout
        self.assertIn("-print(1)", diff_git)
        self.assertIn("+print(3)", diff_git)

    def test_merge_commit_created_with_mygit_is_git_compatible(self):
        """Create a clean merge commit with mygit objects and verify git accepts it."""
        if not helpers.git_available():
            self.skipTest("git not available")
        self.write("base.txt", "base\n")
        self.cli("add", ".")
        self.commit("base", 10)
        base = self.git("rev-parse", "HEAD").stdout.strip()
        self.cli("branch", "topic")
        self.write("main.txt", "main\n")
        self.cli("add", ".")
        self.commit("main change", 11)
        main_tip = self.git("rev-parse", "HEAD").stdout.strip()
        self.cli("checkout", "topic")
        self.write("topic.txt", "topic\n")
        self.cli("add", ".")
        self.commit("topic change", 12)
        topic_tip = self.git("rev-parse", "HEAD").stdout.strip()

        # Build a merge commit using mygit's own object/ref helpers.
        from mygit.index import Index
        from mygit.objects import Person, encode_commit
        from mygit.repo import Repository

        repo = Repository.open(self.repo)
        old_main = repo.read_commit(main_tip).tree
        topic_tree = repo.read_commit(topic_tip).tree
        files = {}
        for tree_hash in (old_main, topic_tree):
            for path, entry in repo.flat_tree(tree_hash).items():
                files.setdefault(path, entry)
        index = Index(repo.git_dir)
        for path, (mode, sha) in files.items():
            index.set_entry(path, mode, sha)
        merge_tree = repo._write_tree_from_index(index)
        now = 1797663000
        commit_bytes = encode_commit(
            tree=merge_tree,
            parents=[main_tip, topic_tip],
            author=Person("kirito", "kirito@example.com"),
            committer=Person("kirito", "kirito@example.com"),
            author_ts=now,
            author_tz="+0800",
            committer_ts=now,
            committer_tz="+0800",
            message="Merge branch 'topic'",
        )
        merge_hash = repo.store.write_object("commit", commit_bytes)
        repo.refs.write_branch("main", merge_hash)
        repo.refs.write_head_symbolic("main")

        fsck = self.git("fsck")
        self.assertEqual(fsck.stderr.strip(), "", fsck.stderr)
        log = self.cli("log", "--oneline").stdout
        self.assertIn("Merge branch 'topic'", log)
        git_log = self.git("log", "--oneline", "--graph", "--all").stdout
        self.assertIn("Merge branch 'topic'", git_log)
        self.assertEqual(self.git("rev-list", "--count", "--all").stdout.strip(), "4")

    def test_unicode_paths_and_nested_dirs(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        self.write("资料/第一 章.txt", "内容\n")
        self.write("src/deep/nested/file.py", "x = 1\n")
        self.cli("add", ".")
        self.commit("add unicode files", 15)
        fsck = self.git("fsck")
        self.assertEqual(fsck.stderr.strip(), "", fsck.stderr)
        files = self.git(
            "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "HEAD"
        ).stdout.splitlines()
        self.assertIn("资料/第一 章.txt", files)
        self.assertIn("src/deep/nested/file.py", files)

    def test_gc_packed_repo_still_readable(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        self.write("big.txt", "line\n" * 100)
        self.cli("add", ".")
        self.commit("first", 15)
        self.write("big.txt", "line\n" * 99 + "changed\n")
        self.cli("add", ".")
        self.commit("second", 16)
        out = self.git("gc", "--prune=now", "--aggressive")
        self.assertEqual(out.returncode, 0)
        log = self.cli("log", "--oneline").stdout
        self.assertIn("second", log)
        self.assertIn("first", log)
        head = self.git("rev-parse", "HEAD").stdout.strip()
        parent = self.git("rev-parse", "HEAD~1").stdout.strip()
        self.assertEqual(self.cli("cat-file", "-t", head).stdout.strip(), "commit")
        # `mygit diff <rev>` compares a commit to the working tree, which is clean here.
        clean_diff = self.cli("diff", parent)
        self.assertIn("-line", clean_diff.stdout)
        self.assertIn("+changed", clean_diff.stdout)
        # Reading a packed commit object and its tree works.
        raw = self.cli("cat-file", "-p", head).stdout
        self.assertIn("tree ", raw)
        self.write("big.txt", "line\n" * 99 + "changed again\n")
        workdiff = self.cli("diff").stdout
        self.assertIn("-changed", workdiff)
        self.assertIn("+changed again", workdiff)


class StatusAndErrorsTests(CliTestCase):
    def test_status_sections(self):
        self.write("a.txt", "a1\n")
        self.write("b.txt", "b1\n")
        status = self.cli("status").stdout
        self.assertIn("No commits yet", status)
        self.assertIn("Untracked files:", status)
        self.assertIn("a.txt", status)
        self.cli("add", "a.txt")
        status = self.cli("status").stdout
        self.assertIn("Changes to be committed:", status)
        self.assertIn("new file:   a.txt", status)
        self.assertIn("Untracked files:", status)
        self.assertIn("b.txt", status)
        self.commit("add a", 15)
        self.cli("add", "b.txt")
        self.commit("add b", 16)

        self.write("a.txt", "a2\n")
        (self.repo / "b.txt").unlink()
        self.write("c.txt", "c1\n")
        status = self.cli("status").stdout
        self.assertIn("Changes not staged for commit:", status)
        self.assertIn("modified:   a.txt", status)
        self.assertIn("deleted:    b.txt", status)
        self.assertIn("Untracked files:", status)
        self.assertIn("c.txt", status)
        self.cli("add", "a.txt")
        status = self.cli("status").stdout
        self.assertIn("Changes to be committed:", status)
        self.assertIn("modified:   a.txt", status)
        self.assertIn("Changes not staged for commit:", status)
        self.assertIn("deleted:    b.txt", status)
        self.cli("add", "b.txt")
        self.commit("modify a and delete b", 17)
        self.cli("add", "c.txt")
        self.commit("add c", 18)
        self.assertIn("nothing to commit, working tree clean", self.cli("status").stdout)

    def test_empty_commit_and_error_cases(self):
        self.assertEqual(self.cli("commit", "-m", "nope", check=False).returncode, 1)
        empty = self.cli("commit", "--allow-empty", "-m", "empty root", extra_env=helpers.commit_date(15))
        self.assertIn("root-commit", empty.stdout)
        if helpers.git_available():
            self.assertEqual(self.git("fsck").stderr.strip(), "")
            self.assertEqual(self.git("rev-list", "--count", "HEAD").stdout.strip(), "1")

        again = self.cli("commit", "-m", "nothing", check=False)
        self.assertEqual(again.returncode, 1)
        self.assertIn("nothing to commit", again.stderr)

        missing = self.cli("add", "does-not-exist.txt", check=False)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("did not match", missing.stderr)

        bad_branch = self.cli("branch", "bad..name", check=False)
        self.assertEqual(bad_branch.returncode, 1)
        assert not (self.repo / ".git" / "refs" / "heads" / "bad..name").exists()

    def test_init_refuses_existing_repo(self):
        again = helpers.run_cli(self.repo, "init", check=False)
        self.assertEqual(again.returncode, 1)
        self.assertIn("already exists", again.stderr)

    def test_branch_before_commit(self):
        with tempfile.TemporaryDirectory(prefix="mygit-empty-") as tmp:
            helpers.run_cli(tmp, "init")
            result = helpers.run_cli(tmp, "branch", "feature", check=False)
            self.assertEqual(result.returncode, 1)
            self.assertIn("before the first commit", result.stderr)
            log = helpers.run_cli(tmp, "log", check=False)
            self.assertEqual(log.returncode, 1)
            self.assertIn("does not have any commits", log.stderr)


class DetachedHeadTests(CliTestCase):
    def test_detached_checkout_and_commit(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        self.write("a.txt", "v1\n")
        self.cli("add", ".")
        self.commit("v1", 15)
        self.write("a.txt", "v2\n")
        self.cli("add", ".")
        self.commit("v2", 16)
        first_hash = self.git("rev-parse", "HEAD~1").stdout.strip()
        main_tip = self.git("rev-parse", "main").stdout.strip()

        self.cli("checkout", first_hash)
        status = self.cli("status").stdout
        self.assertIn("HEAD detached at", status)
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "v1\n")
        self.write("a.txt", "detached change\n")
        self.cli("add", ".")
        result = self.cli("commit", "-m", "detached commit", extra_env=helpers.commit_date(17))
        self.assertIn("detached HEAD", result.stdout)
        # main must not move
        self.assertEqual(self.git("rev-parse", "main").stdout.strip(), main_tip)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), self.git("rev-parse", "HEAD").stdout.strip())
        fsck = self.git("fsck")
        self.assertEqual(fsck.stderr.strip(), "", fsck.stderr)

        self.cli("checkout", "main")
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertNotIn("HEAD detached", self.cli("status").stdout)
        # reflog-free checkout of a second branch with -b
        self.cli("checkout", "-b", "topic")
        self.assertIn("* topic", self.cli("branch").stdout)
        log = self.cli("log", "--oneline").stdout
        self.assertIn("v2", log)

    def test_checkout_untracked_conflict(self):
        self.write("a.txt", "v1\n")
        self.cli("add", ".")
        self.commit("v1", 15)
        self.cli("branch", "other")
        self.cli("checkout", "other")
        self.write("other.txt", "other\n")
        self.cli("add", ".")
        self.commit("other", 16)
        self.cli("checkout", "main")
        self.write("other.txt", "untracked local file\n")
        result = self.cli("checkout", "other", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("untracked working tree file", result.stderr)
        self.assertEqual(self.cli("status").stdout.count("other.txt"), 1)


class RealGitReadTests(CliTestCase):
    def test_read_real_git_repo(self):
        if not helpers.git_available():
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory(prefix="mygit-realgit-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            helpers.run_git(repo, "init", "-b", "main")
            helpers.write_text(repo / "README.md", "# real git\n")
            helpers.write_text(repo / "src" / "x.py", "print('hi')\n")
            helpers.run_git(repo, "add", ".")
            helpers.run_git(repo, "commit", "-m", "real commit 1", extra_env=helpers.commit_date(15))
            helpers.write_text(repo / "README.md", "# real git v2\n")
            helpers.run_git(repo, "add", ".")
            helpers.run_git(repo, "commit", "-m", "real commit 2", extra_env=helpers.commit_date(16))
            parent = helpers.run_git(repo, "rev-parse", "HEAD~1").stdout.strip()

            log = helpers.run_cli(repo, "log", "--oneline").stdout
            self.assertIn("real commit 2", log)
            self.assertIn("real commit 1", log)
            raw = helpers.run_cli(repo, "cat-file", "-p", "HEAD").stdout
            self.assertEqual(raw, helpers.run_git(repo, "cat-file", "-p", "HEAD").stdout)
            diff = helpers.run_cli(repo, "diff", parent).stdout
            self.assertIn("-# real git", diff)
            self.assertIn("+# real git v2", diff)
            # reading a real repo must not modify it
            self.assertFalse((repo / ".git" / "index.mygit.json").exists())


if __name__ == "__main__":
    unittest.main()
