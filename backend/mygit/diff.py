"""Text detection, unified diff generation and diff statistics."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from .objects import MAX_TEXT_BYTES, is_binary_blob


@dataclass
class PatchResult:
    binary: bool
    additions: int
    deletions: int
    patch: str
    truncated: bool


def decode_blob_text(data: bytes | None) -> str | None:
    """Return text for a blob, or None when the content is binary."""
    if data is None:
        return ""
    if is_binary_blob(data):
        return None
    return data.decode("utf-8")


def count_patch_lines(diff_lines: list[str]) -> tuple[int, int]:
    """Count additions/deletions from unified diff lines (ignoring headers)."""
    additions = 0
    deletions = 0
    in_hunk = False
    for line in diff_lines:
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return additions, deletions


def make_patch(
    old_data: bytes | None,
    new_data: bytes | None,
    path: str,
    *,
    old_path: str | None = None,
    old_mode: str | None = None,
    new_mode: str | None = None,
    include_patch: bool = True,
    budget: int = MAX_TEXT_BYTES,
) -> PatchResult:
    """Build a Git-style unified diff for one file change.

    ``old_data`` / ``new_data`` are ``None`` when the file did not exist on that
    side.  Binary files yield ``binary=True`` with zero line counts and an empty
    patch.  When ``include_patch`` is false only the statistics are computed.
    """
    old_binary = old_data is not None and is_binary_blob(old_data)
    new_binary = new_data is not None and is_binary_blob(new_data)
    if old_binary or new_binary:
        return PatchResult(binary=True, additions=0, deletions=0, patch="", truncated=False)

    old_text = "" if old_data is None else old_data.decode("utf-8")
    new_text = "" if new_data is None else new_data.decode("utf-8")
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()

    target_path = path
    source_path = old_path or path

    if old_text == new_text:
        return PatchResult(binary=False, additions=0, deletions=0, patch="", truncated=False)

    fromfile = "/dev/null" if old_data is None else f"a/{source_path}"
    tofile = "/dev/null" if new_data is None else f"b/{target_path}"
    body_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=fromfile,
            tofile=tofile,
            lineterm="",
            n=3,
        )
    )
    additions, deletions = count_patch_lines(body_lines)

    if not include_patch:
        return PatchResult(binary=False, additions=additions, deletions=deletions, patch="", truncated=False)

    header = [f"diff --git a/{source_path} b/{target_path}"]
    if old_data is None:
        header.append(f"new file mode {new_mode or '100644'}")
    elif new_data is None:
        header.append(f"deleted file mode {old_mode or '100644'}")
    elif old_mode and new_mode and old_mode != new_mode:
        header.append(f"old mode {old_mode}")
        header.append(f"new mode {new_mode}")

    patch = "\n".join(header + body_lines) + "\n"
    truncated = False
    encoded = patch.encode("utf-8")
    if len(encoded) > budget:
        patch = encoded[:budget].decode("utf-8", errors="ignore")
        truncated = True
    return PatchResult(
        binary=False,
        additions=additions,
        deletions=deletions,
        patch=patch,
        truncated=truncated,
    )
