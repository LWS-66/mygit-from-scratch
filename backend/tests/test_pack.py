"""Reading real Git repositories: packfiles, packed-refs, merges, worktrees, bare."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers

from mygit.repo import Repository

GIT = helpers.git_available()


@unittest.skipUnless(GIT, "git binary is required for packfile tests")
class PackedRepoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="mygit-pack-")
        root = Path(cls._tmp.name)
        cls.repo = root / "repo"
        cls.repo.mkdir()
        helpers.run_git(cls.repo, "init", "-b", "main")
        helpers.write_text(cls.repo / "README.md", "# Packed Repo\n")
        story = "".join(f"line {i:03d} of the story\n" for i in range(1, 121))
        helpers.write_text(cls.repo / "story.txt", story)
        helpers.write_text(cls.repo / "src" / "core.py", "def core():\n    return 1\n")
        helpers.run_git(cls.repo, "add", ".")
        helpers.run_git(
            cls.repo, "commit", "-m", "initial: story and core", extra_env=helpers.commit_date(10)
        )

        helpers.run_git(cls.repo, "checkout", "-b", "feature")
        story_feature = story.replace("line 060 of the story", "line 060 (feature edit) of the story")
        story_feature += "feature epilogue\n"
        helpers.write_text(cls.repo / "story.txt", story_feature)
        helpers.write_text(cls.repo / "src" / "graph.py", "def layout():\n    return []\n")
        helpers.run_git(cls.repo, "add", ".")
        helpers.run_git(
            cls.repo, "commit", "-m", "feat: graph and story edit", extra_env=helpers.commit_date(11)
        )
        cls.feature_tip = helpers.run_git(cls.repo, "rev-parse", "HEAD").stdout.strip()

        helpers.run_git(cls.repo, "checkout", "main")
        helpers.write_text(cls.repo / "docs" / "main-notes.md", "main only\n")
        helpers.run_git(cls.repo, "add", ".")
        helpers.run_git(
            cls.repo, "commit", "-m", "docs: main notes", extra_env=helpers.commit_date(12)
        )
        cls.main_tip = helpers.run_git(cls.repo, "rev-parse", "HEAD").stdout.strip()

        helpers.run_git(
            cls.repo,
            "merge",
            "--no-ff",
            "feature",
            "-m",
            "Merge branch 'feature'",
            extra_env=helpers.commit_date(13),
        )
        cls.merge_tip = helpers.run_git(cls.repo, "rev-parse", "HEAD").stdout.strip()
        helpers.run_git(cls.repo, "tag", "-a", "v0.1.0", "-m", "release 0.1.0")
        cls.tag_object = helpers.run_git(cls.repo, "rev-parse", "v0.1.0").stdout.strip()

        helpers.run_git(cls.repo, "gc", "--prune=now", "--aggressive")
        cls.pack_dir = cls.repo / ".git" / "objects" / "pack"
        cls.worktree = root / "repo-wt"
        helpers.run_git(cls.repo, "worktree", "add", str(cls.worktree), "feature")
        cls.bare = root / "bare.git"
        helpers.run_git(root, "clone", "--bare", str(cls.repo), str(cls.bare))

        cls.repository = Repository.open(cls.repo)
        cls.server, cls.port = helpers.start_server(cls.repository, frontend_dir=root / "no-dist")

    @classmethod
    def tearDownClass(cls):
        helpers.stop_server(cls.server)
        try:
            helpers.run_git(cls.repo, "worktree", "remove", "--force", str(cls.worktree), check=False)
        except Exception:
            pass
        cls._tmp.cleanup()

    def json_get(self, path):
        return helpers.http_json(self.port, path)

    # -- packfile basics ---------------------------------------------------

    def test_objects_are_actually_packed(self):
        self.assertTrue(self.pack_dir.is_dir())
        self.assertTrue(list(self.pack_dir.glob("*.pack")))
        self.assertTrue(list(self.pack_dir.glob("*.idx")))
        loose_dirs = [
            p
            for p in (self.repo / ".git" / "objects").iterdir()
            if p.is_dir() and len(p.name) == 2
        ]
        # After gc there should be no loose object directories with content.
        loose_count = sum(1 for d in loose_dirs for _ in d.iterdir())
        self.assertEqual(loose_count, 0, "gc should have packed everything")
        packed_refs = self.repo / ".git" / "packed-refs"
        self.assertTrue(packed_refs.is_file())
        self.assertIn("refs/heads/main", packed_refs.read_text(encoding="utf-8"))

    def test_repo_info_and_commits_over_http(self):
        status, _headers, repo_info = self.json_get("/api/repo")
        self.assertEqual(status, 200)
        self.assertEqual(repo_info["head"]["branch"], "main")
        self.assertEqual(repo_info["head"]["commit"], self.merge_tip)
        self.assertFalse(repo_info["is_bare"])
        self.assertEqual([b["name"] for b in repo_info["branches"]], ["feature", "main"])
        self.assertEqual([t["name"] for t in repo_info["tags"]], ["v0.1.0"])
        self.assertEqual(repo_info["tags"][0]["hash"], self.merge_tip)

        status, _headers, payload = self.json_get("/api/commits?branch=main")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 4)
        self.assertEqual(payload["commits"][0]["hash"], self.merge_tip)
        self.assertEqual(
            payload["commits"][0]["parents"], [self.main_tip, self.feature_tip]
        )
        self.assertEqual(
            payload["commits"][0]["refs"],
            [{"type": "branch", "name": "main"}, {"type": "tag", "name": "v0.1.0"}],
        )
        self.assertTrue(payload["commits"][0]["is_head"])
        hashes = [c["hash"] for c in payload["commits"]]
        self.assertEqual(set(hashes), {self.merge_tip, self.main_tip, self.feature_tip, hashes[-1]})
        # Topological order: children before parents.
        for commit in payload["commits"]:
            for parent in commit["parents"]:
                if parent in hashes:
                    self.assertLess(hashes.index(commit["hash"]), hashes.index(parent))

        status, _headers, payload = self.json_get("/api/commits?branch=feature")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["commits"][0]["hash"], self.feature_tip)
        self.assertEqual(payload["commits"][0]["refs"], [{"type": "branch", "name": "feature"}])

    def test_merge_commit_detail_and_diff_over_http(self):
        status, _headers, detail = self.json_get(f"/api/commits/{self.merge_tip}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["parents"], [self.main_tip, self.feature_tip])
        self.assertEqual(detail["subject"], "Merge branch 'feature'")
        self.assertIn({"type": "branch", "name": "main"}, detail["refs"])
        self.assertIn({"type": "tag", "name": "v0.1.0"}, detail["refs"])
        by_path = {f["path"]: f for f in detail["files"]}
        # Diff is computed against the first parent (main tip).
        self.assertEqual(sorted(by_path), ["src/graph.py", "story.txt"])
        self.assertEqual(by_path["src/graph.py"]["status"], "added")
        self.assertEqual(by_path["story.txt"]["status"], "modified")
        self.assertEqual(
            detail["stats"]["insertions"], sum(f["additions"] for f in detail["files"])
        )

        quote = urllib.parse.quote
        status, _headers, diff = self.json_get(
            f"/api/commits/{self.merge_tip}/diff?path={quote('story.txt', safe='')}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(diff["status"], "modified")
        self.assertIn("(feature edit)", diff["patch"])
        self.assertIn("+feature epilogue", diff["patch"])

        # Cross-check the diff with real git.
        git_diff = helpers.run_git(self.repo, "diff", f"{self.main_tip}", f"{self.merge_tip}", "--", "story.txt").stdout
        self.assertIn("(feature edit)", git_diff)
        git_show = helpers.run_git(self.repo, "show", "--stat", "--oneline", self.merge_tip).stdout
        self.assertIn("Merge branch 'feature'", git_show)

    def test_packed_blob_commit_tree_reads(self):
        # Blob content matches real git (story.txt is likely delta-compressed).
        quote = urllib.parse.quote
        status, _headers, tree = self.json_get(
            f"/api/tree/{self.merge_tip}?path={quote('src', safe='')}"
        )
        self.assertEqual(status, 200)
        graph = next(e for e in tree["entries"] if e["name"] == "graph.py")
        status, _headers, obj = self.json_get(f"/api/objects/{graph['hash']}")
        self.assertEqual(status, 200)
        self.assertEqual(obj["type"], "blob")
        self.assertEqual(obj["text"], "def layout():\n    return []\n")
        self.assertEqual(
            obj["text"],
            helpers.run_git(self.repo, "cat-file", "-p", f"{self.merge_tip}:src/graph.py").stdout,
        )

        # A blob that only lives in the feature commit and is likely a delta base.
        status, _headers, tree = self.json_get(f"/api/tree/{self.merge_tip}")
        self.assertEqual(status, 200)
        story_hash = next(e for e in tree["entries"] if e["name"] == "story.txt")["hash"]
        status, _headers, story = self.json_get(f"/api/objects/{story_hash}")
        self.assertEqual(status, 200)
        git_story = helpers.run_git(self.repo, "cat-file", "-p", f"{self.merge_tip}:story.txt").stdout
        self.assertEqual(story["text"], git_story)
        self.assertIn("(feature edit)", story["text"])

        # Commit object raw text matches git exactly.
        status, _headers, commit_obj = self.json_get(f"/api/objects/{self.merge_tip}")
        self.assertEqual(status, 200)
        self.assertEqual(commit_obj["type"], "commit")
        self.assertEqual(
            commit_obj["text"],
            helpers.run_git(self.repo, "cat-file", "-p", self.merge_tip).stdout,
        )

        # Annotated tag object itself is readable.
        status, _headers, tag_obj = self.json_get(f"/api/objects/{self.tag_object}")
        self.assertEqual(status, 200)
        self.assertEqual(tag_obj["type"], "tag")
        self.assertTrue(tag_obj["text"].startswith("object "))
        self.assertIn("release 0.1.0", tag_obj["text"])

    def test_commit_detail_matches_real_git_file_hashes(self):
        status, _headers, detail = self.json_get(f"/api/commits/{self.merge_tip}")
        self.assertEqual(status, 200)
        story = next(f for f in detail["files"] if f["path"] == "story.txt")
        real_new = helpers.run_git(self.repo, "rev-parse", f"{self.merge_tip}:story.txt").stdout.strip()
        real_old = helpers.run_git(self.repo, "rev-parse", f"{self.main_tip}:story.txt").stdout.strip()
        self.assertEqual(story["new_hash"], real_new)
        self.assertEqual(story["old_hash"], real_old)
        added = next(f for f in detail["files"] if f["path"] == "src/graph.py")
        self.assertIsNone(added["old_hash"])
        real_added = helpers.run_git(self.repo, "rev-parse", f"{self.merge_tip}:src/graph.py").stdout.strip()
        self.assertEqual(added["new_hash"], real_added)

    # -- cat-file / ref resolution on packed objects ------------------------

    def test_packed_annotated_tag_cat_file_matches_git(self):
        self.assertTrue((self.repo / ".git" / "packed-refs").is_file())
        # v0.1.0 is an annotated tag whose ref and tag object are both packed.
        for rev in ("v0.1.0", "refs/tags/v0.1.0", self.tag_object):
            with self.subTest(rev=rev):
                ours_type = helpers.run_cli(self.repo, "cat-file", "-t", rev).stdout.strip()
                theirs_type = helpers.run_git(self.repo, "cat-file", "-t", rev).stdout.strip()
                self.assertEqual(ours_type, "tag")
                self.assertEqual(ours_type, theirs_type)
                ours_pretty = helpers.run_cli(self.repo, "cat-file", "-p", rev).stdout
                theirs_pretty = helpers.run_git(self.repo, "cat-file", "-p", rev).stdout
                self.assertEqual(ours_pretty, theirs_pretty)
                self.assertTrue(theirs_pretty.startswith("object "))
                self.assertIn("release 0.1.0", theirs_pretty)
                ours_size = helpers.run_cli(self.repo, "cat-file", "-s", rev).stdout.strip()
                theirs_size = helpers.run_git(self.repo, "cat-file", "-s", rev).stdout.strip()
                self.assertEqual(ours_size, theirs_size)
                self.assertEqual(int(ours_size), len(theirs_pretty.encode("utf-8")))
        # A short object-id prefix still addresses the tag object itself.
        self.assertEqual(
            helpers.run_cli(self.repo, "cat-file", "-t", self.tag_object[:10]).stdout.strip(),
            "tag",
        )

    def test_resolve_ref_object_and_commit_on_packed_refs(self):
        refs = self.repository.refs
        # resolve_ref_object stops at the direct ref target (no tag peeling).
        self.assertEqual(refs.resolve_ref_object("HEAD"), self.merge_tip)
        self.assertEqual(refs.resolve_ref_object("main"), self.merge_tip)
        self.assertEqual(refs.resolve_ref_object("feature"), self.feature_tip)
        self.assertEqual(refs.resolve_ref_object("refs/heads/main"), self.merge_tip)
        self.assertEqual(refs.resolve_ref_object("v0.1.0"), self.tag_object)
        self.assertEqual(refs.resolve_ref_object("refs/tags/v0.1.0"), self.tag_object)
        self.assertEqual(refs.resolve_ref_object(self.tag_object), self.tag_object)
        self.assertEqual(refs.resolve_ref_object(self.tag_object[:10]), self.tag_object)
        # resolve_commit (used by log/diff/checkout/web) still peels to a commit.
        self.assertEqual(refs.resolve_commit("v0.1.0"), self.merge_tip)
        self.assertEqual(refs.resolve_commit("refs/tags/v0.1.0"), self.merge_tip)
        self.assertEqual(refs.resolve_commit(self.tag_object), self.merge_tip)
        self.assertEqual(refs.resolve_commit("HEAD"), self.merge_tip)
        self.assertEqual(self.repository.commit_detail("v0.1.0")["hash"], self.merge_tip)

    def test_cat_file_lightweight_and_nested_tags_match_git(self):
        with tempfile.TemporaryDirectory(prefix="mygit-tags-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            helpers.run_git(repo, "init", "-b", "main")
            helpers.write_text(repo / "a.txt", "alpha\n")
            helpers.run_git(repo, "add", ".")
            helpers.run_git(repo, "commit", "-m", "initial", extra_env=helpers.commit_date(15))
            commit = helpers.run_git(repo, "rev-parse", "HEAD").stdout.strip()
            helpers.run_git(repo, "tag", "light")
            helpers.run_git(repo, "tag", "-a", "inner", "-m", "inner release")
            helpers.run_git(repo, "tag", "-a", "outer", "-m", "outer release", "inner")
            inner_object = helpers.run_git(repo, "rev-parse", "inner").stdout.strip()
            outer_object = helpers.run_git(repo, "rev-parse", "outer").stdout.strip()
            # Pack both objects and refs before reading them through mygit.
            helpers.run_git(repo, "gc", "--prune=now", "--aggressive")
            self.assertIn("refs/tags/outer", (repo / ".git" / "packed-refs").read_text(encoding="utf-8"))

            cases = (
                ("light", commit, "commit"),
                ("refs/tags/light", commit, "commit"),
                ("inner", inner_object, "tag"),
                ("refs/tags/inner", inner_object, "tag"),
                ("outer", outer_object, "tag"),
                ("refs/tags/outer", outer_object, "tag"),
            )
            for rev, expected_object, expected_type in cases:
                with self.subTest(rev=rev):
                    ours_type = helpers.run_cli(repo, "cat-file", "-t", rev).stdout.strip()
                    self.assertEqual(ours_type, expected_type)
                    self.assertEqual(
                        ours_type,
                        helpers.run_git(repo, "cat-file", "-t", rev).stdout.strip(),
                    )
                    ours_pretty = helpers.run_cli(repo, "cat-file", "-p", rev).stdout
                    theirs_pretty = helpers.run_git(repo, "cat-file", "-p", rev).stdout
                    self.assertEqual(ours_pretty, theirs_pretty)
                    ours_size = helpers.run_cli(repo, "cat-file", "-s", rev).stdout.strip()
                    self.assertEqual(
                        ours_size,
                        helpers.run_git(repo, "cat-file", "-s", rev).stdout.strip(),
                    )
                    self.assertEqual(int(ours_size), len(theirs_pretty.encode("utf-8")))
                    # The direct object id resolves to the same object and type.
                    self.assertEqual(
                        helpers.run_cli(repo, "cat-file", "-t", expected_object).stdout.strip(),
                        expected_type,
                    )
                    self.assertEqual(
                        helpers.run_cli(repo, "cat-file", "-t", expected_object[:10]).stdout.strip(),
                        expected_type,
                    )

            outer_raw = helpers.run_cli(repo, "cat-file", "-p", "outer").stdout
            self.assertIn(f"object {inner_object}\n", outer_raw)
            self.assertIn("type tag\n", outer_raw)
            self.assertIn("outer release", outer_raw)

            # Peeling still lands on the commit for log/diff/API callers.
            repository = Repository.open(repo, search_parents=False)
            self.assertEqual(repository.refs.resolve_ref_object("outer"), outer_object)
            self.assertEqual(repository.refs.resolve_ref_object("light"), commit)
            self.assertEqual(repository.refs.resolve_commit("outer"), commit)
            self.assertEqual(repository.refs.resolve_commit("light"), commit)
            self.assertEqual(repository.commit_detail("outer")["hash"], commit)
            self.assertIn("initial", helpers.run_cli(repo, "log", "--oneline").stdout)

    # -- worktree / bare ---------------------------------------------------

    def test_linked_worktree_gitdir_file(self):
        self.assertTrue((self.worktree / ".git").is_file())
        worktree_repo = Repository.open(self.worktree, search_parents=False)
        info = worktree_repo.repo_info()
        self.assertEqual(info["name"], "repo-wt")
        self.assertEqual(info["head"]["branch"], "feature")
        self.assertEqual(info["head"]["commit"], self.feature_tip)
        self.assertFalse(info["is_bare"])
        self.assertIn("worktrees", info["git_dir"])
        # Branches/tags come from the common dir; feature logs only its ancestry.
        self.assertEqual([b["name"] for b in info["branches"]], ["feature", "main"])
        graph = worktree_repo.commits()
        self.assertEqual(graph["total"], 2)
        self.assertEqual(graph["commits"][0]["hash"], self.feature_tip)
        self.assertNotIn("docs: main notes", [c["subject"] for c in graph["commits"]])
        tree = worktree_repo.tree_listing("HEAD", "src")
        self.assertIn("graph.py", [e["name"] for e in tree["entries"]])

    def test_bare_repository(self):
        bare_repo = Repository.open(self.bare, search_parents=False)
        info = bare_repo.repo_info()
        self.assertTrue(info["is_bare"])
        self.assertEqual(Path(info["path"]), self.bare.resolve())
        self.assertEqual(Path(info["git_dir"]), self.bare.resolve())
        self.assertEqual(info["head"]["branch"], "main")
        self.assertEqual(info["head"]["commit"], self.merge_tip)
        graph = bare_repo.commits()
        self.assertEqual(graph["total"], 4)
        detail = bare_repo.commit_detail(self.merge_tip)
        self.assertEqual(detail["subject"], "Merge branch 'feature'")
        tree = bare_repo.tree_listing("HEAD", "")
        self.assertIn("story.txt", [e["name"] for e in tree["entries"]])


if __name__ == "__main__":
    unittest.main()
