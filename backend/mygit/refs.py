"""References: HEAD, branches, tags, packed-refs and revision resolution."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import AmbiguousHash, InvalidRequest, MyGitError, NotFound
from .objects import ObjectStore, is_hex, parse_tag_target

_PACKED_REF_NAMES = ("refs/heads/", "refs/tags/")


@dataclass
class HeadState:
    branch: str | None
    commit: str | None
    detached: bool
    unborn: bool


def validate_branch_name(name: str) -> str:
    if not isinstance(name, str) or not name:
        raise MyGitError("branch name must not be empty")
    if name == "HEAD":
        raise MyGitError("branch name must not be 'HEAD'")
    if name.startswith("-") or name.startswith("/") or name.endswith("/") or name.endswith("."):
        raise MyGitError(f"invalid branch name: {name}")
    bad_fragments = ("..", "~", "^", ":", "?", "*", "[", "\\", " ", "@{", "//")
    if any(fragment in name for fragment in bad_fragments):
        raise MyGitError(f"invalid branch name: {name}")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in name):
        raise MyGitError(f"invalid branch name: {name}")
    parts = name.split("/")
    if any(not part or part.startswith(".") or part.endswith(".lock") for part in parts):
        raise MyGitError(f"invalid branch name: {name}")
    return name


class RefStore:
    def __init__(self, common_dir: Path, git_dir: Path, store: ObjectStore) -> None:
        self.common_dir = Path(common_dir)
        self.git_dir = Path(git_dir)
        self.store = store

    # -- low level ---------------------------------------------------------

    def _read_packed(self) -> dict[str, str]:
        packed_path = self.common_dir / "packed-refs"
        refs: dict[str, str] = {}
        if not packed_path.is_file():
            return refs
        try:
            text = packed_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return refs
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith("^"):
                continue
            parts = line.split(" ", 1)
            if len(parts) != 2 or not is_hex(parts[0]) or len(parts[0]) != 40:
                continue
            refs[parts[1].strip()] = parts[0].lower()
        return refs

    def _read_ref_file(self, path: Path, depth: int = 0) -> str | None:
        if depth > 8 or not path.is_file():
            return None
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        if text.startswith("ref: "):
            target = text[5:].strip()
            return self._lookup_ref(target, _packed_cache={}, _depth=depth + 1)
        if is_hex(text) and len(text) == 40:
            return text.lower()
        return None

    def _lookup_ref(self, refname: str, _packed_cache: dict[str, str] | None = None, _depth: int = 0) -> str | None:
        if _depth > 8:
            return None
        path = self.common_dir / refname
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                text = ""
            if text.startswith("ref: "):
                return self._lookup_ref(text[5:].strip(), _packed_cache, _depth + 1)
            if is_hex(text) and len(text) == 40:
                return text.lower()
            return None
        packed = _packed_cache if _packed_cache is not None else self._read_packed()
        return packed.get(refname)

    def all_refs(self) -> dict[str, str]:
        refs = self._read_packed()
        for base in ("refs",):
            base_dir = self.common_dir / base
            if not base_dir.is_dir():
                continue
            for path in sorted(base_dir.rglob("*")):
                if not path.is_file():
                    continue
                try:
                    refname = path.relative_to(self.common_dir).as_posix()
                except ValueError:
                    continue
                if refname.endswith(".lock"):
                    continue
                value = self._lookup_ref(refname)
                if value:
                    refs[refname] = value
        return refs

    # -- HEAD --------------------------------------------------------------

    def head(self) -> HeadState:
        head_path = self.git_dir / "HEAD"
        try:
            text = head_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return HeadState(branch=None, commit=None, detached=False, unborn=True)
        if text.startswith("ref: "):
            refname = text[5:].strip()
            branch = refname[len("refs/heads/") :] if refname.startswith("refs/heads/") else None
            target = self._lookup_ref(refname)
            if not target:
                return HeadState(branch=branch, commit=None, detached=False, unborn=True)
            commit = self.peel_to_commit(target)
            return HeadState(branch=branch, commit=commit, detached=False, unborn=commit is None)
        if is_hex(text) and len(text) == 40:
            commit = self.peel_to_commit(text.lower())
            return HeadState(branch=None, commit=commit, detached=True, unborn=False)
        return HeadState(branch=None, commit=None, detached=False, unborn=True)

    # -- peeling / resolution ---------------------------------------------

    def _head_target(self) -> str | None:
        """Return the object id ``HEAD`` points at directly (no tag peeling)."""
        head_path = self.git_dir / "HEAD"
        try:
            text = head_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        if text.startswith("ref: "):
            return self._lookup_ref(text[5:].strip())
        if is_hex(text) and len(text) == 40:
            return text.lower()
        return None

    def peel_to_commit(self, sha: str) -> str | None:
        current = sha.lower()
        for _ in range(16):
            try:
                obj_type, data = self.store.read_object(current)
            except NotFound:
                return None
            if obj_type == "commit":
                return current
            if obj_type == "tag":
                target = parse_tag_target(data)
                if not target:
                    return None
                current = target
                continue
            return None
        return None

    def resolve_ref_object(self, rev: str) -> str:
        """Resolve HEAD / branch / tag / ``refs/...`` / hash to an object id.

        The *direct* target of the ref is returned without peeling annotated
        tags, which is what ``cat-file`` needs (``git cat-file -t <tag>`` shows
        ``tag``).  ``resolve_commit`` layers peeling on top for callers that
        need a commit.
        """
        if rev is None:
            raise InvalidRequest("Revision must not be empty")
        value = rev.strip()
        if not value:
            raise InvalidRequest("Revision must not be empty")
        if value == "HEAD":
            target = self._head_target()
            if not target:
                raise NotFound("HEAD does not point to a commit yet")
            return target

        refs = self.all_refs()
        # Branches take precedence over tags with the same short name.
        candidates = [f"refs/heads/{value}", f"refs/tags/{value}"]
        if value.startswith("refs/"):
            candidates.append(value)
        for refname in candidates:
            if refname in refs:
                return refs[refname]

        if is_hex(value):
            if len(value) < 4:
                raise InvalidRequest("Revision prefix must be at least 4 hexadecimal characters")
            try:
                return self.store.resolve_prefix(value)
            except AmbiguousHash as exc:
                raise AmbiguousHash(f"Ambiguous revision '{value}'") from exc
            except NotFound as exc:
                raise NotFound(f"Commit '{value}' not found") from exc

        raise NotFound(f"Revision '{value}' not found")

    def resolve_commit(self, rev: str) -> str:
        """Resolve HEAD / branch / tag / hash / short hash to a commit hash.

        Annotated tags (including tag-to-tag chains) are peeled to a commit.
        """
        value = rev.strip() if rev is not None else ""
        target = self.resolve_ref_object(rev)
        commit = self.peel_to_commit(target)
        if commit:
            return commit
        if value == "HEAD":
            # Preserve the historical error for an unborn/non-commit HEAD.
            raise NotFound("HEAD does not point to a commit yet")
        raise NotFound(f"Revision '{value}' does not point to a commit")

    # -- listing -----------------------------------------------------------

    def list_branches(self) -> list[tuple[str, str]]:
        refs = self.all_refs()
        result: list[tuple[str, str]] = []
        for refname, target in refs.items():
            if not refname.startswith("refs/heads/"):
                continue
            commit = self.peel_to_commit(target)
            if commit:
                result.append((refname[len("refs/heads/") :], commit))
        result.sort(key=lambda item: item[0])
        return result

    def list_tags(self) -> list[tuple[str, str]]:
        refs = self.all_refs()
        result: list[tuple[str, str]] = []
        for refname, target in refs.items():
            if not refname.startswith("refs/tags/"):
                continue
            commit = self.peel_to_commit(target)
            if commit:
                result.append((refname[len("refs/tags/") :], commit))
        result.sort(key=lambda item: item[0])
        return result

    def refs_by_commit(self) -> dict[str, list[dict[str, str]]]:
        """Map commit hash -> [{'type': 'branch'|'tag', 'name': ...}] (branches first)."""
        mapping: dict[str, list[dict[str, str]]] = {}
        for name, commit in self.list_branches():
            mapping.setdefault(commit, []).append({"type": "branch", "name": name})
        for name, commit in self.list_tags():
            mapping.setdefault(commit, []).append({"type": "tag", "name": name})
        return mapping

    # -- writing -----------------------------------------------------------

    def _write_ref_file(self, refname: str, value: str) -> None:
        path = self.common_dir / refname
        path.parent.mkdir(parents=True, exist_ok=True)
        # Refs and HEAD must use bare LF even on Windows; Git rejects CRLF here.
        path.write_text(value.strip() + "\n", encoding="utf-8", newline="\n")

    def write_branch(self, name: str, commit_hash: str) -> None:
        validate_branch_name(name)
        self._write_ref_file(f"refs/heads/{name}", commit_hash.lower())

    def write_head_symbolic(self, branch: str) -> None:
        validate_branch_name(branch)
        self.git_dir.mkdir(parents=True, exist_ok=True)
        (self.git_dir / "HEAD").write_text(
            f"ref: refs/heads/{branch}\n", encoding="utf-8", newline="\n"
        )

    def write_head_detached(self, commit_hash: str) -> None:
        self.git_dir.mkdir(parents=True, exist_ok=True)
        (self.git_dir / "HEAD").write_text(
            commit_hash.lower() + "\n", encoding="utf-8", newline="\n"
        )

    def branch_exists(self, name: str) -> bool:
        return any(branch == name for branch, _hash in self.list_branches())
