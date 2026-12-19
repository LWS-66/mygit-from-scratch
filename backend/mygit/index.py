"""A deliberately simple staging area (JSON) for mygit v0.1.

Real Git stores its index in a binary ``.git/index`` file (DIRC format). For
v0.1 mygit uses its own JSON file (``.git/index.mygit.json``), which keeps the
implementation approachable. Commit objects and refs are fully Git-compatible,
so ``git log`` / ``git cat-file`` / ``git fsck`` still work on mygit repos;
``git status`` simply does not understand this staging format.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .errors import MyGitError

INDEX_FILENAME = "index.mygit.json"


@dataclass
class IndexEntry:
    path: str
    mode: str
    hash: str


class Index:
    def __init__(self, git_dir: Path) -> None:
        self.path = Path(git_dir) / INDEX_FILENAME
        self.entries: dict[str, IndexEntry] = {}

    def load(self) -> "Index":
        self.entries = {}
        if not self.path.is_file():
            return self
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MyGitError(f"cannot read index {self.path}: {exc}") from exc
        for item in data.get("entries", []):
            try:
                entry = IndexEntry(path=str(item["path"]), mode=str(item["mode"]), hash=str(item["hash"]))
            except (KeyError, TypeError):
                continue
            self.entries[entry.path] = entry
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "entries": [
                {"path": entry.path, "mode": entry.mode, "hash": entry.hash}
                for entry in self.sorted_entries()
            ],
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def sorted_entries(self) -> list[IndexEntry]:
        return [self.entries[key] for key in sorted(self.entries)]

    def set_entry(self, path: str, mode: str, sha: str) -> None:
        self.entries[path] = IndexEntry(path=path, mode=mode, hash=sha)

    def remove_entry(self, path: str) -> None:
        self.entries.pop(path, None)

    def clear(self) -> None:
        self.entries = {}
