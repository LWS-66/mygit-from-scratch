"""Repository model and the high-level mygit operations.

This module contains:
* repository discovery / initialization;
* object graph helpers (commits, trees, diffs);
* the read-only data layer used by the Web API;
* working-tree operations: add, status, commit, branch, checkout, diff.
"""

from __future__ import annotations

import heapq
import ntpath
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import config as config_mod
from .diff import make_patch
from .errors import CorruptObject, InvalidRequest, MyGitError, NotAGitRepo, NotFound
from .index import Index
from .objects import (
    MAX_TEXT_BYTES,
    CommitData,
    ObjectStore,
    Person,
    TreeEntry,
    encode_commit,
    encode_tree,
    is_binary_blob,
    object_hash,
    parse_commit,
    parse_tree,
)
from .refs import HeadState, RefStore, validate_branch_name

SHORT_LEN = 7


def short_hash(sha: str) -> str:
    return sha[:SHORT_LEN]


def normalize_repo_path(raw: str | None) -> str:
    """Normalize a repo-relative POSIX path from a query parameter."""
    if raw is None:
        return ""
    value = raw.strip()
    if not value:
        return ""
    if value.startswith("/") or value.startswith("\\"):
        raise InvalidRequest("Path must be relative to the repository root")
    normalized = value.replace("\\", "/")
    parts: list[str] = []
    for part in normalized.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise InvalidRequest("Path must not contain '..'")
        parts.append(part)
    return "/".join(parts)


def _join_path(prefix: str, name: str) -> str:
    return f"{prefix}/{name}" if prefix else name


def _is_reserved_path(rel: str) -> bool:
    """Return True when any component of a repo-relative path is ``.git``.

    A linked worktree has a ``.git`` *file* at its root, and nested ``.git``
    entries are just as unsafe. Git metadata must never be walked, staged,
    written into a tree, checked out or resolved as a user path.
    """
    parts = [part for part in rel.replace("\\", "/").split("/") if part not in ("", ".")]
    if os.name == "nt":
        return any(part.casefold() in (".git", "git~1", ".git~1") for part in parts)
    return ".git" in parts


_WINDOWS_DEVICE_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def _validate_checkout_path(rel: str, *, windows: bool | None = None) -> str:
    """Validate an index/tree path before any worktree mutation.

    Tree paths use ``/`` regardless of platform.  POSIX may legitimately store
    names containing backslashes or drive-like text, so Windows-only rules are
    applied only on Windows (or explicitly in tests).  The optional ``windows``
    argument keeps those rules testable on every development platform.
    """
    if windows is None:
        windows = os.name == "nt"
    if not isinstance(rel, str) or not rel or "\0" in rel:
        raise MyGitError(f"refusing unsafe repository path {rel!r}")
    if rel.startswith(("/", "\\")):
        raise MyGitError(f"refusing unsafe repository path {rel!r}")
    if windows and ntpath.splitdrive(rel)[0]:
        raise MyGitError(f"refusing unsafe repository path {rel!r}")
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            raise MyGitError(f"refusing unsafe repository path {rel!r}")
        if part == ".git" or (windows and part.casefold() in (".git", "git~1", ".git~1")):
            raise MyGitError(f"refusing reserved path {rel!r}")
        if not windows:
            continue
        if any(ord(char) < 0x20 or char in '<>:"/\\|?*' for char in part):
            raise MyGitError(f"refusing unsafe repository path {rel!r}")
        if part != part.rstrip(" ."):
            raise MyGitError(f"refusing unsafe repository path {rel!r}")
        device_name = part.rstrip(" .").split(".", 1)[0].upper()
        if device_name in _WINDOWS_DEVICE_NAMES:
            raise MyGitError(f"refusing unsafe repository path {rel!r}")
    return rel


@dataclass
class RepoLocation:
    root: Path
    git_dir: Path
    common_dir: Path
    is_bare: bool


@dataclass
class _CheckoutBackup:
    backup_dir: Path
    entries: dict[str, tuple[str, object]]
    original_dirs: dict[str, tuple[int, int, int]]
    index_backup: Path | None
    head_backup: Path
    branch_path: Path | None
    branch_backup: Path | None
    branch_existed: bool


def _parse_gitdir_file(git_file: Path) -> Path:
    try:
        text = git_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise NotAGitRepo(f"cannot read {git_file}: {exc}") from exc
    for line in text.splitlines():
        if line.lower().startswith("gitdir:"):
            target = line.split(":", 1)[1].strip()
            if not target:
                break
            candidate = Path(target)
            if not candidate.is_absolute():
                candidate = (git_file.parent / candidate).resolve()
            else:
                candidate = candidate.resolve()
            return candidate
    raise NotAGitRepo(f"malformed .git file: {git_file}")


def _common_dir_for(git_dir: Path) -> Path:
    common_file = git_dir / "commondir"
    if common_file.is_file():
        try:
            text = common_file.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            text = ""
        if text:
            candidate = Path(text)
            if not candidate.is_absolute():
                candidate = (git_dir / candidate).resolve()
            else:
                candidate = candidate.resolve()
            if candidate.is_dir():
                return candidate
    return git_dir


class Repository:
    def __init__(self, root: Path, git_dir: Path, common_dir: Path, is_bare: bool) -> None:
        self.root = Path(root).resolve()
        self.git_dir = Path(git_dir).resolve()
        self.common_dir = Path(common_dir).resolve()
        self.is_bare = is_bare
        self.worktree: Path | None = None if is_bare else self.root
        self.store = ObjectStore(self.common_dir / "objects")
        self.refs = RefStore(self.common_dir, self.git_dir, self.store)
        self._commit_cache: dict[str, CommitData] = {}
        self._flat_cache: dict[tuple[str, bool], dict[str, tuple[str, str]]] = {}

    # ------------------------------------------------------------------
    # Discovery / initialization
    # ------------------------------------------------------------------

    @classmethod
    def init(cls, path: str | Path | None = None) -> "Repository":
        root = Path(path or os.getcwd()).resolve()
        if root.exists() and not root.is_dir():
            raise MyGitError(f"cannot create repository at '{root}': not a directory")
        root.mkdir(parents=True, exist_ok=True)
        git_dir = root / ".git"
        if git_dir.exists():
            raise MyGitError(f"a Git repository already exists at '{root}'")
        for sub in ("objects/info", "objects/pack", "refs/heads", "refs/tags", "info"):
            (git_dir / sub).mkdir(parents=True, exist_ok=True)
        (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8", newline="\n")
        (git_dir / "config").write_text(
            "[core]\n"
            "\trepositoryformatversion = 0\n"
            "\tfilemode = true\n"
            "\tbare = false\n"
            "\tlogallrefupdates = true\n",
            encoding="utf-8",
            newline="\n",
        )
        (git_dir / "description").write_text(
            "Unnamed repository; edit this file 'description' to name the repository.\n",
            encoding="utf-8",
            newline="\n",
        )
        return cls(root, git_dir, git_dir, False)

    @classmethod
    def open(cls, path: str | Path | None = None, *, search_parents: bool = False) -> "Repository":
        start = Path(path or os.getcwd()).resolve()
        if start.is_file():
            start = start.parent
        if search_parents:
            current = start
            while True:
                repo = cls._try_open(current)
                if repo is not None:
                    return repo
                if current.parent == current:
                    break
                current = current.parent
            raise NotAGitRepo(f"'{start}' is not a Git repository")
        if not start.exists():
            raise NotAGitRepo(f"'{start}' does not exist")
        repo = cls._try_open(start)
        if repo is None:
            raise NotAGitRepo(f"'{start}' is not a Git repository")
        return repo

    @classmethod
    def discover(cls, start: str | Path | None = None) -> "Repository":
        return cls.open(start or os.getcwd(), search_parents=True)

    @classmethod
    def _try_open(cls, path: Path) -> "Repository | None":
        git_entry = path / ".git"
        if git_entry.is_dir():
            git_dir = git_entry.resolve()
            common_dir = _common_dir_for(git_dir)
            return cls(path, git_dir, common_dir, False)
        if git_entry.is_file():
            git_dir = _parse_gitdir_file(git_entry)
            if not git_dir.is_dir():
                raise NotAGitRepo(f"gitdir '{git_dir}' does not exist")
            common_dir = _common_dir_for(git_dir)
            return cls(path, git_dir, common_dir, False)
        if (path / "HEAD").is_file() and (path / "objects").is_dir():
            git_dir = path
            common_dir = _common_dir_for(git_dir)
            if path.name == ".git" and path.parent != path:
                return cls(path.parent, git_dir, common_dir, False)
            return cls(path, git_dir, common_dir, True)
        return None

    # ------------------------------------------------------------------
    # Basic helpers
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return self.root.name or str(self.root)

    def _require_worktree(self) -> Path:
        if self.worktree is None:
            raise MyGitError("this operation must be run in a work tree")
        return self.worktree

    def load_index(self) -> Index:
        index = Index(self.git_dir)
        existed = index.path.is_file()
        index.load()
        if not existed:
            # A real Git repository may not have mygit's private JSON index yet.
            # Treat HEAD as the in-memory baseline instead of interpreting the
            # missing file as an empty staging area.  The baseline is persisted
            # only by a subsequent mutation, and an explicitly empty JSON index
            # remains meaningful (for example, after staging deletion of all
            # tracked files).  Real Git's binary index/staged changes are not
            # read or inferred.
            state = self.refs.head()
            if state.commit:
                tree = self.read_commit(state.commit).tree
                entries = self.flat_tree(tree, include_gitlinks=True)
                if any(mode == "160000" for mode, _sha in entries.values()):
                    raise MyGitError(
                        "cannot initialize the mygit index from HEAD because it contains "
                        "submodule/gitlink entries; this operation is refused rather than "
                        "silently dropping them"
                    )
                for path, (mode, sha) in entries.items():
                    index.set_entry(path, mode, sha)
        return index

    def read_commit(self, sha: str) -> CommitData:
        sha = sha.lower()
        if sha in self._commit_cache:
            return self._commit_cache[sha]
        obj_type, data = self.store.read_object(sha)
        if obj_type != "commit":
            raise NotFound(f"Commit '{sha}' not found")
        parsed = parse_commit(data)
        self._commit_cache[sha] = parsed
        return parsed

    def read_blob(self, sha: str) -> bytes:
        obj_type, data = self.store.read_object(sha)
        if obj_type != "blob":
            raise CorruptObject(f"object '{sha}' is not a blob")
        return data

    def flat_tree(self, tree_hash: str, *, include_gitlinks: bool = False) -> dict[str, tuple[str, str]]:
        """Flatten a tree into ``path -> (mode, hash)``.

        Gitlinks are skipped for the normal Web/diff view, but can be included
        when checking whether an index baseline is complete.
        """
        cache_key = (tree_hash, include_gitlinks)
        cached = self._flat_cache.get(cache_key)
        if cached is not None:
            return cached
        result: dict[str, tuple[str, str]] = {}
        for entry in parse_tree(self._read_tree_raw(tree_hash)):
            if entry.is_gitlink:
                if include_gitlinks:
                    result[entry.name] = (entry.display_mode, entry.hash)
                continue
            if entry.is_tree:
                sub = self.flat_tree(entry.hash, include_gitlinks=include_gitlinks)
                for sub_path, value in sub.items():
                    result[f"{entry.name}/{sub_path}"] = value
            else:
                result[entry.name] = (entry.display_mode, entry.hash)
        self._flat_cache[cache_key] = result
        return result

    def _read_tree_raw(self, tree_hash: str) -> bytes:
        obj_type, data = self.store.read_object(tree_hash)
        if obj_type != "tree":
            raise CorruptObject(f"object '{tree_hash}' is not a tree")
        return data

    def _head_flat(self) -> dict[str, tuple[str, str]]:
        state = self.refs.head()
        if not state.commit:
            return {}
        return self.flat_tree(self.read_commit(state.commit).tree)

    # ------------------------------------------------------------------
    # Web data layer
    # ------------------------------------------------------------------

    def repo_info(self) -> dict:
        state = self.refs.head()
        branches = [
            {"name": name, "hash": commit, "short": short_hash(commit), "is_head": name == state.branch}
            for name, commit in self.refs.list_branches()
        ]
        tags = [
            {"name": name, "hash": commit, "short": short_hash(commit)}
            for name, commit in self.refs.list_tags()
        ]
        return {
            "name": self.name,
            "path": str(self.root),
            "git_dir": str(self.git_dir),
            "is_bare": self.is_bare,
            "head": {
                "branch": state.branch,
                "commit": state.commit,
                "detached": state.detached,
                "unborn": state.unborn,
            },
            "branches": branches,
            "tags": tags,
        }

    def _walk_commits(self, start: str) -> dict[str, CommitData]:
        result: dict[str, CommitData] = {start: self.read_commit(start)}
        stack = list(result[start].parents)
        while stack:
            sha = stack.pop()
            if sha in result:
                continue
            try:
                data = self.read_commit(sha)
            except (NotFound, CorruptObject):
                continue
            result[sha] = data
            stack.extend(data.parents)
        return result

    @staticmethod
    def _topo_order(commits: dict[str, CommitData], start: str) -> list[str]:
        """Topological order: children before parents; newer author date first."""
        if start not in commits:
            return []
        child_count = {sha: 0 for sha in commits}
        for sha, data in commits.items():
            for parent in data.parents:
                if parent in child_count:
                    child_count[parent] += 1
        heap: list[tuple[int, int, str]] = [
            (-commits[start].author_ts, -int(start, 16), start)
        ]
        heapq.heapify(heap)
        order: list[str] = []
        while heap:
            _neg_ts, _neg_hash, sha = heapq.heappop(heap)
            order.append(sha)
            for parent in commits[sha].parents:
                if parent not in child_count:
                    continue
                child_count[parent] -= 1
                if child_count[parent] == 0:
                    data = commits[parent]
                    heapq.heappush(heap, (-data.author_ts, -int(parent, 16), parent))
        if len(order) != len(commits):
            # Defensive fallback for malformed/cyclic histories.
            remaining = sorted(
                (sha for sha in commits if sha not in set(order)),
                key=lambda sha: (-commits[sha].author_ts, sha),
            )
            order.extend(remaining)
        return order

    def commits(self, branch: str | None = None, limit: int = 50) -> dict:
        state = self.refs.head()
        branch_names = {name for name, _hash in self.refs.list_branches()}
        requested = (branch or "").strip() or None
        if requested is None:
            target = state.commit
            label = state.branch
            if target is None:
                return {
                    "branch": label,
                    "head": None,
                    "total": 0,
                    "limit": limit,
                    "has_more": False,
                    "commits": [],
                }
        elif requested == "HEAD":
            if not state.commit:
                raise NotFound("HEAD does not point to a commit yet")
            target = state.commit
            label = state.branch
        else:
            target = self.refs.resolve_commit(requested)
            if requested in branch_names:
                label = requested
            elif requested.startswith("refs/heads/") and requested[len("refs/heads/") :] in branch_names:
                label = requested[len("refs/heads/") :]
            else:
                label = None

        reachable = self._walk_commits(target)
        order = self._topo_order(reachable, target)
        total = len(order)
        selected = order[:limit]
        refs_map = self.refs.refs_by_commit()
        head_commit = state.commit
        summaries = []
        for sha in selected:
            data = reachable[sha]
            summaries.append(
                {
                    "hash": sha,
                    "short": short_hash(sha),
                    "parents": list(data.parents),
                    "author": {"name": data.author.name, "email": data.author.email},
                    "date": data.author_date,
                    "subject": data.subject,
                    "refs": refs_map.get(sha, []),
                    "is_head": sha == head_commit,
                }
            )
        return {
            "branch": label,
            "head": target,
            "total": total,
            "limit": limit,
            "has_more": total > len(selected),
            "commits": summaries,
        }

    def _changed_files(self, commit_hash: str, data: CommitData) -> list[dict]:
        old_flat: dict[str, tuple[str, str]] = {}
        if data.parents:
            try:
                parent = self.read_commit(data.parents[0])
                old_flat = self.flat_tree(parent.tree)
            except (NotFound, CorruptObject):
                old_flat = {}
        new_flat = self.flat_tree(data.tree)
        results: list[dict] = []
        for path in sorted(set(old_flat) | set(new_flat)):
            old_entry = old_flat.get(path)
            new_entry = new_flat.get(path)
            if old_entry is None and new_entry is None:
                continue
            if old_entry is not None and new_entry is not None and old_entry == new_entry:
                continue
            old_mode = old_entry[0] if old_entry else None
            old_hash = old_entry[1] if old_entry else None
            new_mode = new_entry[0] if new_entry else None
            new_hash = new_entry[1] if new_entry else None
            status = "added" if old_entry is None else "deleted" if new_entry is None else "modified"
            old_data = self.read_blob(old_hash) if old_hash else None
            new_data = self.read_blob(new_hash) if new_hash else None
            patch = make_patch(
                old_data,
                new_data,
                path,
                old_mode=old_mode,
                new_mode=new_mode,
                include_patch=False,
            )
            results.append(
                {
                    "path": path,
                    "old_path": None,
                    "status": status,
                    "additions": patch.additions,
                    "deletions": patch.deletions,
                    "binary": patch.binary,
                    "old_hash": old_hash,
                    "new_hash": new_hash,
                    "old_mode": old_mode,
                    "new_mode": new_mode,
                }
            )
        return results

    def commit_detail(self, rev: str) -> dict:
        commit_hash = self.refs.resolve_commit(rev)
        data = self.read_commit(commit_hash)
        raw_files = self._changed_files(commit_hash, data)
        files = [
            {
                "path": item["path"],
                "old_path": item["old_path"],
                "status": item["status"],
                "additions": item["additions"],
                "deletions": item["deletions"],
                "binary": item["binary"],
                "old_hash": item["old_hash"],
                "new_hash": item["new_hash"],
            }
            for item in raw_files
        ]
        insertions = sum(item["additions"] for item in raw_files)
        deletions = sum(item["deletions"] for item in raw_files)
        state = self.refs.head()
        refs_map = self.refs.refs_by_commit()
        return {
            "hash": commit_hash,
            "short": short_hash(commit_hash),
            "tree": data.tree,
            "parents": list(data.parents),
            "author": {"name": data.author.name, "email": data.author.email},
            "committer": {"name": data.committer.name, "email": data.committer.email},
            "author_date": data.author_date,
            "commit_date": data.commit_date,
            "subject": data.subject,
            "message": data.message,
            "refs": refs_map.get(commit_hash, []),
            "is_head": commit_hash == state.commit,
            "stats": {
                "files_changed": len(raw_files),
                "insertions": insertions,
                "deletions": deletions,
            },
            "files": files,
        }

    def commit_file_diff(self, rev: str, path: str) -> dict:
        normalized = normalize_repo_path(path)
        if not normalized:
            raise InvalidRequest("Query parameter 'path' is required")
        commit_hash = self.refs.resolve_commit(rev)
        data = self.read_commit(commit_hash)
        raw_files = self._changed_files(commit_hash, data)
        match = next((item for item in raw_files if item["path"] == normalized), None)
        if match is None:
            raise NotFound(f"Path '{normalized}' was not changed in commit {short_hash(commit_hash)}")
        old_data = self.read_blob(match["old_hash"]) if match["old_hash"] else None
        new_data = self.read_blob(match["new_hash"]) if match["new_hash"] else None
        patch = make_patch(
            old_data,
            new_data,
            match["path"],
            old_path=match["old_path"],
            old_mode=match["old_mode"],
            new_mode=match["new_mode"],
            include_patch=True,
        )
        return {
            "rev": commit_hash,
            "path": match["path"],
            "old_path": match["old_path"],
            "status": match["status"],
            "binary": patch.binary,
            "truncated": patch.truncated,
            "additions": patch.additions,
            "deletions": patch.deletions,
            "patch": patch.patch,
        }

    def tree_listing(self, rev: str, path: str = "") -> dict:
        normalized = normalize_repo_path(path)
        commit_hash = self.refs.resolve_commit(rev)
        data = self.read_commit(commit_hash)
        current_hash = data.tree
        current_entries: list[TreeEntry] = parse_tree(self._read_tree_raw(current_hash))
        if normalized:
            parts = normalized.split("/")
            for index, part in enumerate(parts):
                match = next((entry for entry in current_entries if entry.name == part), None)
                if match is None or match.is_gitlink:
                    raise NotFound(f"Path '{normalized}' not found at commit {short_hash(commit_hash)}")
                if not match.is_tree:
                    raise InvalidRequest(f"Path '{normalized}' is not a directory")
                current_hash = match.hash
                current_entries = parse_tree(self._read_tree_raw(current_hash))
        entries: list[dict] = []
        for entry in current_entries:
            if entry.is_gitlink:
                continue
            entry_path = _join_path(normalized, entry.name)
            if entry.is_tree:
                entries.append(
                    {
                        "name": entry.name,
                        "path": entry_path,
                        "type": "tree",
                        "mode": entry.display_mode,
                        "hash": entry.hash,
                        "short": short_hash(entry.hash),
                        "size": None,
                    }
                )
            else:
                blob_data = self.read_blob(entry.hash)
                entries.append(
                    {
                        "name": entry.name,
                        "path": entry_path,
                        "type": "blob",
                        "mode": entry.display_mode,
                        "hash": entry.hash,
                        "short": short_hash(entry.hash),
                        "size": len(blob_data),
                    }
                )
        entries.sort(key=lambda item: (0 if item["type"] == "tree" else 1, item["name"]))
        return {
            "rev": commit_hash,
            "path": normalized,
            "hash": current_hash,
            "entries": entries,
        }

    def object_view(self, hash_prefix: str) -> dict:
        full_hash = self.store.resolve_prefix(hash_prefix)
        obj_type, data = self.store.read_object(full_hash)
        size = len(data)
        binary = False
        truncated = False
        text: str | None
        if obj_type == "blob":
            if is_binary_blob(data):
                binary = True
                text = None
            else:
                text = data.decode("utf-8")
        elif obj_type == "tree":
            lines = []
            for entry in parse_tree(data):
                lines.append(f"{entry.display_mode} {entry.type} {entry.hash}\t{entry.name}\n")
            text = "".join(lines)
        else:
            text = data.decode("utf-8", errors="replace")
        if text is not None:
            encoded = text.encode("utf-8")
            if len(encoded) > MAX_TEXT_BYTES:
                text = encoded[:MAX_TEXT_BYTES].decode("utf-8", errors="ignore")
                truncated = True
        return {
            "hash": full_hash,
            "short": short_hash(full_hash),
            "type": obj_type,
            "size": size,
            "binary": binary,
            "truncated": truncated,
            "text": text,
        }

    # ------------------------------------------------------------------
    # Index / tree helpers
    # ------------------------------------------------------------------

    def _write_tree_from_index(self, index: Index) -> str:
        root: dict = {}
        for entry in index.sorted_entries():
            if _is_reserved_path(entry.path):
                raise MyGitError(f"refusing to write reserved path '{entry.path}' to a tree")
            _validate_checkout_path(entry.path)
            parts = entry.path.split("/")
            node = root
            for part in parts[:-1]:
                child = node.setdefault(part, {})
                if not isinstance(child, dict):
                    raise MyGitError(f"path conflict in index: '{entry.path}'")
                node = child
            last = parts[-1]
            if isinstance(node.get(last), dict):
                raise MyGitError(f"path conflict in index: '{entry.path}'")
            node[last] = (entry.mode, entry.hash)
        return self._write_tree_node(root)

    def _write_tree_node(self, node: dict) -> str:
        entries: list[tuple[str, str, str]] = []
        for name, value in node.items():
            if isinstance(value, dict):
                sub_hash = self._write_tree_node(value)
                entries.append(("40000", name, sub_hash))
            else:
                mode, sha = value
                entries.append((mode, name, sha))
        return self.store.write_object("tree", encode_tree(entries))

    # ------------------------------------------------------------------
    # Working tree operations
    # ------------------------------------------------------------------

    @staticmethod
    def _read_worktree_file(path: Path) -> tuple[str, bytes]:
        if path.is_symlink():
            target = os.readlink(path)
            data = os.fsencode(target) if isinstance(target, str) else target
            return "120000", data
        data = path.read_bytes()
        mode = "100644"
        if os.name != "nt":
            try:
                if path.stat().st_mode & 0o111:
                    mode = "100755"
            except OSError:
                pass
        return mode, data

    @staticmethod
    def _worktree_mode_and_hash(path: Path) -> tuple[str, str]:
        mode, data = Repository._read_worktree_file(path)
        return mode, object_hash("blob", data)

    @staticmethod
    def _walk_tree(root: Path, worktree: Path) -> dict[str, Path]:
        """Return ``rel -> absolute`` for every non-reserved file under ``root``.

        Any ``.git`` component (file or directory, at any depth) is skipped.
        Symbolic links are returned as entries themselves; a link to a
        directory is never followed into its target.
        """
        result: dict[str, Path] = {}
        for dirpath, dirnames, filenames in os.walk(root):
            base = Path(dirpath)
            kept_dirs: list[str] = []
            for name in sorted(dirnames):
                if _is_reserved_path(name):
                    continue
                full = base / name
                if full.is_symlink():
                    try:
                        rel = full.relative_to(worktree).as_posix()
                    except ValueError:
                        continue
                    if not _is_reserved_path(rel):
                        result[rel] = full
                    continue
                kept_dirs.append(name)
            dirnames[:] = kept_dirs
            for filename in sorted(filenames):
                full = base / filename
                try:
                    rel = full.relative_to(worktree).as_posix()
                except ValueError:
                    continue
                if _is_reserved_path(rel):
                    continue
                result[rel] = full
        return result

    def _walk_worktree(self) -> dict[str, Path]:
        worktree = self._require_worktree()
        return self._walk_tree(worktree, worktree)

    def _resolve_worktree_path(self, raw: str) -> str:
        """Map a CLI pathspec to a repo-relative path without following a final link.

        Only the parent directory is resolved (and checked to stay inside the
        worktree); the last path component is kept as-is, so ``add link`` stages
        the link itself whether it points inside, outside or nowhere. Any path
        touching a ``.git`` component is rejected.
        """
        worktree = self._require_worktree()
        candidate = Path(raw)
        if not candidate.is_absolute():
            # Resolve the working directory first: CI runners and Windows
            # short paths may spell it differently from self.worktree.  Only
            # the parent is canonicalized here; the final component remains
            # untouched so ``add link`` still stages the link itself.
            candidate = Path.cwd().resolve(strict=False) / candidate
        normalized = Path(os.path.abspath(str(candidate)))
        if normalized == worktree:
            return ""
        name = normalized.name
        if not name:
            raise MyGitError(f"path '{raw}' is outside the repository")
        parent = normalized.parent
        try:
            parent_real = parent.resolve(strict=False)
        except OSError as exc:
            raise MyGitError(f"cannot resolve path '{raw}': {exc}") from exc
        if parent_real != worktree and worktree not in parent_real.parents:
            raise MyGitError(f"path '{raw}' is outside the repository")
        rel = (parent_real.relative_to(worktree) / name).as_posix()
        if _is_reserved_path(rel):
            raise MyGitError(f"path '{raw}' is reserved: '.git' cannot be added or tracked")
        return rel

    def _add_file(self, rel: str, absolute: Path, index: Index) -> None:
        if _is_reserved_path(rel):
            raise MyGitError(f"refusing to add reserved path '{rel}'")
        mode, data = self._read_worktree_file(absolute)
        sha = self.store.write_object("blob", data)
        index.set_entry(rel, mode, sha)

    def add(self, paths: list[str] | None = None) -> None:
        worktree = self._require_worktree()
        index = self.load_index()
        targets = paths or ["."]
        for raw in targets:
            rel = self._resolve_worktree_path(raw)
            absolute = worktree / rel if rel else worktree
            if absolute.is_symlink():
                # Stage the link itself; never follow it into a file or directory.
                self._add_file(rel, absolute, index)
            elif absolute.is_dir():
                present = self._walk_tree(absolute, worktree)
                for child_rel in sorted(present):
                    self._add_file(child_rel, present[child_rel], index)
                # Directory pathspecs (`.` and `sub`) also stage deletions of
                # tracked entries whose files no longer exist in that scope.
                if rel:
                    scoped = [
                        path
                        for path in index.entries
                        if path == rel or path.startswith(f"{rel}/")
                    ]
                else:
                    scoped = list(index.entries)
                for path in scoped:
                    if path not in present:
                        index.remove_entry(path)
            elif absolute.exists():
                self._add_file(rel, absolute, index)
            else:
                had_entry = rel in index.entries
                nested = [path for path in index.entries if path.startswith(f"{rel}/")]
                if not had_entry and not nested:
                    raise MyGitError(f"pathspec '{raw}' did not match any files")
                for path in nested:
                    index.remove_entry(path)
                if had_entry:
                    index.remove_entry(rel)
        index.save()

    def status(self) -> dict:
        self._require_worktree()
        index = self.load_index()
        state = self.refs.head()
        head_flat = self._head_flat()
        index_map = {e.path: (e.mode, e.hash) for e in index.entries.values()}

        staged: list[dict] = []
        for path in sorted(set(head_flat) | set(index_map)):
            old_entry = head_flat.get(path)
            new_entry = index_map.get(path)
            if old_entry is None and new_entry is not None:
                staged.append({"path": path, "status": "added"})
            elif old_entry is not None and new_entry is None:
                staged.append({"path": path, "status": "deleted"})
            elif old_entry != new_entry:
                staged.append({"path": path, "status": "modified"})

        worktree_files = self._walk_worktree()
        unstaged: list[dict] = []
        for entry in index.sorted_entries():
            absolute = self.worktree / entry.path
            if not absolute.exists() and not absolute.is_symlink():
                unstaged.append({"path": entry.path, "status": "deleted"})
                continue
            if absolute.is_dir() and not absolute.is_symlink():
                unstaged.append({"path": entry.path, "status": "deleted"})
                continue
            try:
                mode, sha = self._worktree_mode_and_hash(absolute)
            except OSError:
                unstaged.append({"path": entry.path, "status": "deleted"})
                continue
            if sha != entry.hash or mode != entry.mode:
                unstaged.append({"path": entry.path, "status": "modified"})

        untracked = sorted(path for path in worktree_files if path not in index_map)
        return {
            "head": {
                "branch": state.branch,
                "commit": state.commit,
                "detached": state.detached,
                "unborn": state.unborn,
            },
            "staged": staged,
            "unstaged": unstaged,
            "untracked": untracked,
            "clean": not staged and not unstaged and not untracked,
        }

    def commit(self, message: str, *, allow_empty: bool = False) -> dict:
        self._require_worktree()
        if message is None or not message.strip():
            raise MyGitError("aborting commit due to empty commit message")
        message = message.rstrip("\n")
        index = self.load_index()
        state = self.refs.head()
        parent_hash = state.commit
        parent_data = self.read_commit(parent_hash) if parent_hash else None
        tree_hash = self._write_tree_from_index(index)
        if not allow_empty and parent_data is not None and tree_hash == parent_data.tree:
            raise MyGitError("nothing to commit, working tree clean")
        if not allow_empty and parent_data is None and not index.entries:
            raise MyGitError("nothing to commit (no files staged)")

        identity = config_mod.get_identity(self.common_dir)
        parents = [parent_hash] if parent_hash else []
        commit_bytes = encode_commit(
            tree=tree_hash,
            parents=parents,
            author=identity.author,
            committer=identity.committer,
            author_ts=identity.author_ts,
            author_tz=identity.author_tz,
            committer_ts=identity.committer_ts,
            committer_tz=identity.committer_tz,
            message=message,
        )
        new_hash = self.store.write_object("commit", commit_bytes)

        if state.detached:
            self.refs.write_head_detached(new_hash)
            branch_label = None
        else:
            branch = state.branch or "main"
            self.refs.write_branch(branch, new_hash)
            self.refs.write_head_symbolic(branch)
            branch_label = branch

        is_root = parent_hash is None
        subject = message.split("\n", 1)[0]
        self._commit_cache[new_hash] = parse_commit(commit_bytes)
        return {
            "hash": new_hash,
            "short": short_hash(new_hash),
            "branch": branch_label,
            "detached": state.detached,
            "is_root": is_root,
            "subject": subject,
            "parents": parents,
            "tree": tree_hash,
        }

    # -- branches / checkout ----------------------------------------------

    def branch_list(self) -> list[dict]:
        state = self.refs.head()
        return [
            {"name": name, "hash": commit, "short": short_hash(commit), "is_head": name == state.branch}
            for name, commit in self.refs.list_branches()
        ]

    def create_branch(self, name: str) -> dict:
        validate_branch_name(name)
        state = self.refs.head()
        if not state.commit:
            raise MyGitError("cannot create a branch before the first commit")
        if self.refs.branch_exists(name):
            raise MyGitError(f"branch '{name}' already exists")
        self.refs.write_branch(name, state.commit)
        return {"name": name, "hash": state.commit, "short": short_hash(state.commit)}

    @staticmethod
    def _symlink_error(rel: str | None = None) -> MyGitError:
        subject = f"symbolic link '{rel}'" if rel else "symbolic links"
        return MyGitError(
            f"cannot create {subject}: this platform or user cannot create symlinks; "
            "refusing to write the link target as a regular file"
        )

    def _probe_symlink_support(self) -> None:
        """Fail before touching the worktree when 120000 entries cannot be written."""
        probe = self.git_dir / f".mygit-symlink-probe-{os.getpid()}"
        counter = 0
        while probe.exists() or probe.is_symlink():
            counter += 1
            probe = self.git_dir / f".mygit-symlink-probe-{os.getpid()}-{counter}"
        try:
            os.symlink("probe", probe)
        except OSError as exc:
            raise self._symlink_error() from exc
        try:
            probe.unlink()
        except OSError as exc:
            raise MyGitError(f"cannot clean up symlink probe '{probe}': {exc}") from exc

    def _write_symlink_file(self, rel: str, absolute: Path, data: bytes) -> None:
        target = data.decode("utf-8", errors="surrogateescape")
        try:
            absolute.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise MyGitError(f"cannot create parent directory for symlink '{rel}': {exc}") from exc
        existed = absolute.exists() or absolute.is_symlink()
        if existed and absolute.is_dir() and not absolute.is_symlink():
            raise MyGitError(f"cannot overwrite directory '{rel}' with a symbolic link")
        if not existed:
            try:
                os.symlink(target, absolute)
            except OSError as exc:
                raise self._symlink_error(rel) from exc
            return
        # Create the replacement link next to the old path first: if link
        # creation is not permitted, the existing file/symlink is left intact.
        temp = absolute.parent / f".{absolute.name}.mygit-link-{os.getpid()}"
        counter = 0
        while temp.exists() or temp.is_symlink():
            counter += 1
            temp = absolute.parent / f".{absolute.name}.mygit-link-{os.getpid()}-{counter}"
        try:
            os.symlink(target, temp)
        except OSError as exc:
            raise self._symlink_error(rel) from exc
        try:
            os.replace(temp, absolute)
        except OSError as exc:
            try:
                temp.unlink()
            except OSError:
                pass
            raise MyGitError(f"cannot replace '{rel}' with a symbolic link: {exc}") from exc

    def _checkout_absolute(self, rel: str) -> Path:
        """Resolve a checkout target without allowing its parent to escape."""
        worktree = self._require_worktree()
        _validate_checkout_path(rel)
        absolute = worktree / rel
        try:
            parent_real = absolute.parent.resolve(strict=False)
        except OSError as exc:
            raise MyGitError(f"cannot resolve checkout path '{rel}': {exc}") from exc
        if parent_real != worktree and worktree not in parent_real.parents:
            raise MyGitError(f"refusing checkout path outside the worktree: '{rel}'")
        return absolute

    @staticmethod
    def _has_removed_ancestor(rel: str, removed_paths: set[str]) -> bool:
        """Whether a current entry will be removed below this target path."""
        return any(rel.startswith(f"{removed}/") for removed in removed_paths)

    def _write_worktree_file(self, rel: str, mode: str, sha: str) -> None:
        if _is_reserved_path(rel):
            raise MyGitError(f"refusing to write reserved path '{rel}'")
        absolute = self._checkout_absolute(rel)
        data = self.read_blob(sha)
        if mode == "120000":
            absolute.parent.mkdir(parents=True, exist_ok=True)
            absolute = self._checkout_absolute(rel)
            self._write_symlink_file(rel, absolute, data)
            return
        absolute.parent.mkdir(parents=True, exist_ok=True)
        absolute = self._checkout_absolute(rel)
        if absolute.exists() or absolute.is_symlink():
            if absolute.is_dir() and not absolute.is_symlink():
                raise MyGitError(f"cannot overwrite directory '{rel}' with a file")
            absolute.unlink()
        absolute.write_bytes(data)
        if mode == "100755" and os.name != "nt":
            try:
                absolute.chmod(0o755)
            except OSError:
                pass

    def _remove_empty_dirs(self, start: Path) -> None:
        worktree = self._require_worktree()
        current = start
        while current != worktree and worktree in current.parents:
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent

    def _begin_checkout_backup(self, index: Index, branch_path: Path | None) -> _CheckoutBackup:
        """Snapshot everything checkout can mutate, before its first write."""
        worktree = self._require_worktree()
        backup_dir = Path(tempfile.mkdtemp(prefix=".mygit-checkout-backup-", dir=self.git_dir))
        try:
            files_root = backup_dir / "files"
            files_root.mkdir()
            entries: dict[str, tuple[str, object]] = {}
            for rel in index.entries:
                absolute = worktree / rel
                if absolute.is_symlink():
                    kind = "symlink_dir" if absolute.is_dir() else "symlink"
                    entries[rel] = (kind, os.readlink(absolute))
                elif absolute.is_file():
                    saved = files_root.joinpath(*rel.split("/"))
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(absolute, saved)
                    entries[rel] = ("file", saved)
                else:
                    entries[rel] = ("missing", None)

            original_dirs: dict[str, tuple[int, int, int]] = {}
            for dirpath, dirnames, _filenames in os.walk(worktree):
                base = Path(dirpath)
                kept: list[str] = []
                for name in dirnames:
                    candidate = base / name
                    if _is_reserved_path(name) or candidate.is_symlink():
                        continue
                    kept.append(name)
                    info = candidate.stat()
                    original_dirs[candidate.relative_to(worktree).as_posix()] = (
                        stat.S_IMODE(info.st_mode),
                        info.st_atime_ns,
                        info.st_mtime_ns,
                    )
                dirnames[:] = kept

            metadata_root = backup_dir / "metadata"
            metadata_root.mkdir()
            head_backup = metadata_root / "HEAD"
            shutil.copy2(self.git_dir / "HEAD", head_backup)
            index_path = self.git_dir / "index.mygit.json"
            index_backup: Path | None = None
            if index_path.is_file():
                index_backup = metadata_root / "index.mygit.json"
                shutil.copy2(index_path, index_backup)
            branch_existed = bool(branch_path and (branch_path.exists() or branch_path.is_symlink()))
            branch_backup: Path | None = None
            if branch_path is not None and branch_existed:
                branch_backup = metadata_root / "branch"
                shutil.copy2(branch_path, branch_backup)
            return _CheckoutBackup(
                backup_dir=backup_dir,
                entries=entries,
                original_dirs=original_dirs,
                index_backup=index_backup,
                head_backup=head_backup,
                branch_path=branch_path,
                branch_backup=branch_backup,
                branch_existed=branch_existed,
            )
        except BaseException:
            shutil.rmtree(backup_dir, ignore_errors=True)
            raise

    def _rollback_checkout(self, backup: _CheckoutBackup, target_flat: dict[str, tuple[str, str]]) -> None:
        """Best-effort restore of worktree, index, HEAD and a newly created branch."""
        worktree = self._require_worktree()
        errors: list[str] = []

        # Remove files/symlinks written for the target, deepest first.  A path
        # that is still an original directory (failure happened before its
        # replacement) is left for normal restoration below.
        for rel in sorted(target_flat, key=lambda value: (value.count("/"), len(value)), reverse=True):
            try:
                absolute = self._checkout_absolute(rel)
                if absolute.is_symlink() or absolute.is_file():
                    absolute.unlink()
            except Exception as exc:
                errors.append(f"remove target '{rel}': {exc}")

        target_dirs: set[str] = set()
        for rel in target_flat:
            for parent in Path(rel).parents:
                if str(parent) != ".":
                    target_dirs.add(parent.as_posix())
        for rel_dir in sorted(target_dirs, key=lambda value: (value.count("/"), len(value)), reverse=True):
            if rel_dir in backup.original_dirs:
                continue
            try:
                absolute = worktree / rel_dir
                if absolute.is_dir() and not absolute.is_symlink():
                    absolute.rmdir()
            except OSError:
                # It may still contain an original directory/file that was not
                # removed yet; restoration below is authoritative.
                pass

        for rel_dir in sorted(backup.original_dirs, key=lambda value: (value.count("/"), len(value))):
            try:
                (worktree / rel_dir).mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                errors.append(f"restore directory '{rel_dir}': {exc}")

        for rel, (kind, saved) in sorted(backup.entries.items(), key=lambda item: (item[0].count("/"), item[0])):
            if kind == "missing":
                continue
            try:
                absolute = self._checkout_absolute(rel)
                if absolute.is_symlink() or absolute.is_file():
                    absolute.unlink()
                elif absolute.is_dir():
                    raise OSError("a directory still occupies the original file path")
                absolute.parent.mkdir(parents=True, exist_ok=True)
                if kind == "file":
                    shutil.copy2(saved, absolute)
                elif kind in ("symlink", "symlink_dir"):
                    os.symlink(saved, absolute, target_is_directory=(kind == "symlink_dir"))
            except Exception as exc:
                errors.append(f"restore original '{rel}': {exc}")

        # Restore directory permissions and timestamps only after children
        # exist: restrictive modes such as 0500/0700 must not block rollback
        # writes, and creating children changes their parent's mtime.
        for rel_dir in sorted(
            backup.original_dirs, key=lambda value: (value.count("/"), len(value)), reverse=True
        ):
            mode, atime_ns, mtime_ns = backup.original_dirs[rel_dir]
            absolute = worktree / rel_dir
            try:
                os.chmod(absolute, mode)
            except Exception as exc:
                errors.append(f"restore directory mode '{rel_dir}': {exc}")
            try:
                os.utime(absolute, ns=(atime_ns, mtime_ns))
            except Exception as exc:
                errors.append(f"restore directory times '{rel_dir}': {exc}")

        index_path = self.git_dir / "index.mygit.json"
        try:
            if backup.index_backup is None:
                index_path.unlink(missing_ok=True)
            else:
                shutil.copy2(backup.index_backup, index_path)
        except Exception as exc:
            errors.append(f"restore index: {exc}")
        try:
            shutil.copy2(backup.head_backup, self.git_dir / "HEAD")
        except Exception as exc:
            errors.append(f"restore HEAD: {exc}")
        if backup.branch_path is not None and not backup.branch_existed:
            try:
                branch_path = backup.branch_path
                if branch_path.exists() or branch_path.is_symlink():
                    branch_path.unlink()
                heads = self.common_dir / "refs" / "heads"
                current = branch_path.parent
                while current != heads and heads in current.parents:
                    try:
                        current.rmdir()
                    except OSError:
                        break
                    current = current.parent
            except Exception as exc:
                errors.append(f"remove newly created branch: {exc}")
        elif backup.branch_path is not None and backup.branch_backup is not None:
            try:
                shutil.copy2(backup.branch_backup, backup.branch_path)
            except Exception as exc:
                errors.append(f"restore branch ref: {exc}")

        if errors:
            raise MyGitError(
                "checkout rollback was incomplete; backup retained at "
                f"'{backup.backup_dir}': " + "; ".join(errors)
            )
        shutil.rmtree(backup.backup_dir, ignore_errors=True)

    def checkout(self, target: str, *, create: bool = False) -> dict:
        self._require_worktree()
        state = self.refs.head()
        if create:
            validate_branch_name(target)
            if self.refs.branch_exists(target):
                raise MyGitError(f"branch '{target}' already exists")
            if not state.commit:
                raise MyGitError("cannot create a branch before the first commit")
            branch_name: str | None = target
            commit_hash = state.commit
            already = False
        else:
            branch_names = {name for name, _hash in self.refs.list_branches()}
            if target in branch_names:
                branch_name = target
                if state.branch == target and not state.detached:
                    return {
                        "target": target,
                        "branch": target,
                        "commit": state.commit,
                        "detached": False,
                        "already": True,
                    }
                commit_hash = self.refs.resolve_commit(target)
                already = False
            else:
                branch_name = None
                commit_hash = self.refs.resolve_commit(target)
                already = False

        data = self.read_commit(commit_hash)
        target_flat = self.flat_tree(data.tree)
        index = self.load_index()
        current_index = {e.path: (e.mode, e.hash) for e in index.entries.values()}
        removed_paths = set(current_index) - set(target_flat)
        for path in target_flat:
            if _is_reserved_path(path):
                raise MyGitError(
                    f"refusing to check out reserved path '{path}' from commit "
                    f"{short_hash(commit_hash)}"
                )
            _validate_checkout_path(path)
            # A symlink that is about to be removed may currently point outside
            # the worktree.  If the target replaces it with a directory, checking
            # against the pre-checkout filesystem would reject a valid switch.
            # The actual writer re-runs containment after the removal phase.
            if not self._has_removed_ancestor(path, removed_paths):
                self._checkout_absolute(path)

        # An index left polluted by an older mygit (or edited by hand) may
        # contain `.git`. A "clean" status would otherwise let the removal loop
        # below delete the worktree's `.git` file, breaking a linked worktree.
        for path in current_index:
            if _is_reserved_path(path):
                raise MyGitError(
                    f"refusing to switch branches: index contains reserved path '{path}'; "
                    "remove it from the index first"
                )
            self._checkout_absolute(path)

        # v0.1 never carries local work across branches: refuse to switch while
        # anything is staged or modified. Every check (dirty state, untracked
        # conflicts, symlink support, target tree read) happens before any
        # ref, HEAD, index or working-tree write.
        current = self.status()
        if current["staged"] or current["unstaged"]:
            raise MyGitError(
                "cannot switch branches: you have local changes; commit or discard them first"
            )

        for path in target_flat:
            if path not in current_index:
                if self._has_removed_ancestor(path, removed_paths):
                    continue
                absolute = self._checkout_absolute(path)
                if absolute.exists() or absolute.is_symlink():
                    raise MyGitError(
                        f"untracked working tree file '{path}' would be overwritten by checkout"
                    )

        if any(mode == "120000" for mode, _sha in target_flat.values()):
            self._probe_symlink_support()

        # ---- all validation is done; mutations start here -----------------
        branch_path = (
            self.common_dir.joinpath("refs", "heads", *branch_name.split("/"))
            if create and branch_name is not None
            else None
        )
        backup = self._begin_checkout_backup(index, branch_path)
        try:
            # Remove files tracked on the current side that do not exist on
            # the target side first, so a file can be replaced by a directory
            # (or vice versa) without tripping over the old worktree layout.
            for path in sorted(removed_paths):
                if _is_reserved_path(path):
                    raise MyGitError(f"refusing to remove reserved path '{path}'")
                absolute = self._checkout_absolute(path)
                if absolute.exists() or absolute.is_symlink():
                    try:
                        absolute.unlink()
                    except OSError as exc:
                        raise MyGitError(f"cannot remove tracked file '{path}': {exc}") from exc
                    self._remove_empty_dirs(absolute.parent)

            for path, (mode, sha) in target_flat.items():
                self._write_worktree_file(path, mode, sha)

            index.clear()
            for path, (mode, sha) in target_flat.items():
                index.set_entry(path, mode, sha)
            index.save()

            # `checkout -b` creates the branch only after the worktree and
            # index were updated, so a failed checkout never leaves a new
            # branch behind.
            if create and branch_name is not None:
                self.refs.write_branch(branch_name, commit_hash)
            if branch_name is not None:
                self.refs.write_head_symbolic(branch_name)
            else:
                self.refs.write_head_detached(commit_hash)
        except BaseException as exc:
            try:
                self._rollback_checkout(backup, target_flat)
            except Exception as rollback_exc:
                raise MyGitError(
                    f"checkout failed ({exc}) and could not be fully rolled back: {rollback_exc}"
                ) from exc
            raise
        else:
            shutil.rmtree(backup.backup_dir, ignore_errors=True)

        return {
            "target": target,
            "branch": branch_name,
            "commit": commit_hash,
            "short": short_hash(commit_hash),
            "subject": data.subject,
            "detached": branch_name is None,
            "already": already,
        }

    # -- diff --------------------------------------------------------------

    def _worktree_data(self, rel: str) -> tuple[str, bytes] | None:
        """Read a working-tree file as ``(mode, data)``; None if absent."""
        worktree = self._require_worktree()
        absolute = worktree / rel
        if not absolute.exists() and not absolute.is_symlink():
            return None
        if absolute.is_dir() and not absolute.is_symlink():
            return None
        try:
            return self._read_worktree_file(absolute)
        except OSError:
            return None

    def _stored_data_map(self, flat: dict[str, tuple[str, str]]) -> dict[str, tuple[str, bytes | None]]:
        return {path: (mode, self.read_blob(sha)) for path, (mode, sha) in flat.items()}

    def _diff_data_maps(
        self,
        old_map: dict[str, tuple[str, bytes | None]],
        new_map: dict[str, tuple[str, bytes | None]],
    ) -> str:
        chunks: list[str] = []
        for path in sorted(set(old_map) | set(new_map)):
            old_entry = old_map.get(path)
            new_entry = new_map.get(path)
            if old_entry is not None and new_entry is not None and old_entry == new_entry:
                continue
            old_data = old_entry[1] if old_entry else None
            new_data = new_entry[1] if new_entry else None
            result = make_patch(
                old_data,
                new_data,
                path,
                old_mode=old_entry[0] if old_entry else None,
                new_mode=new_entry[0] if new_entry else None,
                include_patch=True,
            )
            if result.patch:
                chunks.append(result.patch)
        return "".join(chunks)

    def diff(self, rev: str | None = None, *, staged: bool = False) -> str:
        self._require_worktree()
        index = self.load_index()
        index_map: dict[str, tuple[str, bytes | None]] = {}
        for entry in index.sorted_entries():
            index_map[entry.path] = (entry.mode, self.read_blob(entry.hash))

        if staged:
            old_map = self._stored_data_map(self._head_flat())
            return self._diff_data_maps(old_map, index_map)

        if rev is None:
            new_map: dict[str, tuple[str, bytes | None]] = {}
            for path in index_map:
                work = self._worktree_data(path)
                if work is not None:
                    new_map[path] = work
            return self._diff_data_maps(index_map, new_map)

        commit_hash = self.refs.resolve_commit(rev)
        data = self.read_commit(commit_hash)
        old_map = self._stored_data_map(self.flat_tree(data.tree))
        candidates = set(old_map) | set(index_map)
        new_map: dict[str, tuple[str, bytes | None]] = {}
        for path in sorted(candidates):
            work = self._worktree_data(path)
            if work is not None:
                new_map[path] = work
        return self._diff_data_maps(old_map, new_map)

    # -- log ---------------------------------------------------------------

    def log_entries(self, limit: int | None = None) -> list[tuple[str, CommitData]]:
        state = self.refs.head()
        if not state.commit:
            return []
        reachable = self._walk_commits(state.commit)
        order = self._topo_order(reachable, state.commit)
        if limit is not None:
            order = order[:limit]
        return [(sha, reachable[sha]) for sha in order]
