"""Text detection, unified diff generation and diff statistics."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from .objects import MAX_TEXT_BYTES, is_binary_blob

_NO_NEWLINE_MARKER = "\\ No newline at end of file\n"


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
    """Count additions/deletions from unified diff lines.

    File headers (``diff --git``/``---``/``+++``), hunk headers and Git's
    ``\\ No newline at end of file`` markers are ignored; only ``+``/``-``
    content lines inside hunks are counted.  Lines may or may not carry their
    trailing newline.
    """
    additions = 0
    deletions = 0
    in_hunk = False
    for line in diff_lines:
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk or line.startswith("\\"):
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return additions, deletions


def _normalize_diff_lines(lines: list[str]) -> list[str]:
    """Turn ``difflib`` output into Git-style, newline-terminated diff lines.

    ``difflib.unified_diff`` keeps the original line endings when given lines
    from ``str.splitlines(keepends=True)``.  A final line without ``\\n`` is not
    terminated, so it would otherwise glue onto the next emitted diff line.
    Each content line is terminated here and Git's
    ``\\ No newline at end of file`` marker is inserted right after a line that
    lacked a trailing newline (``-`` lines for the old side, ``+`` lines for the
    new side, and context lines when both sides end without a newline).
    """
    normalized: list[str] = []
    in_hunk = False
    for line in lines:
        if not in_hunk and not line.startswith("@@"):
            # ``---`` / ``+++`` file headers: always emitted before the first hunk.
            normalized.append(line if line.endswith("\n") else line + "\n")
            continue
        if line.startswith("@@"):
            in_hunk = True
            normalized.append(line if line.endswith("\n") else line + "\n")
            continue
        if line.endswith("\n"):
            normalized.append(line)
        else:
            normalized.append(line + "\n" + _NO_NEWLINE_MARKER)
    return normalized


def _truncate_patch(patch: str, budget: int) -> tuple[str, bool]:
    """Truncate ``patch`` to at most ``budget`` UTF-8 bytes on a char boundary."""
    encoded = patch.encode("utf-8")
    if len(encoded) <= budget:
        return patch, False
    return encoded[:budget].decode("utf-8", errors="ignore"), True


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

    A change that only touches the file mode (same content) still yields a
    patch with ``old mode`` / ``new mode`` lines and no hunk, matching real
    Git.  Trailing-newline changes are represented with Git's
    ``\\ No newline at end of file`` marker.
    """
    old_binary = old_data is not None and is_binary_blob(old_data)
    new_binary = new_data is not None and is_binary_blob(new_data)
    if old_binary or new_binary:
        return PatchResult(binary=True, additions=0, deletions=0, patch="", truncated=False)

    old_text = "" if old_data is None else old_data.decode("utf-8")
    new_text = "" if new_data is None else new_data.decode("utf-8")

    target_path = path
    source_path = old_path or path
    mode_changed = (
        old_data is not None
        and new_data is not None
        and bool(old_mode)
        and bool(new_mode)
        and old_mode != new_mode
    )

    if old_text == new_text:
        if not mode_changed:
            return PatchResult(binary=False, additions=0, deletions=0, patch="", truncated=False)
        body_lines: list[str] = []
        additions = 0
        deletions = 0
    else:
        old_lines = old_text.splitlines(keepends=True)
        new_lines = new_text.splitlines(keepends=True)
        fromfile = "/dev/null" if old_data is None else f"a/{source_path}"
        tofile = "/dev/null" if new_data is None else f"b/{target_path}"
        raw_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=fromfile,
                tofile=tofile,
                lineterm="\n",
                n=3,
            )
        )
        body_lines = _normalize_diff_lines(raw_lines)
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

    patch = "".join(line + "\n" for line in header) + "".join(body_lines)
    patch, truncated = _truncate_patch(patch, budget)
    return PatchResult(
        binary=False,
        additions=additions,
        deletions=deletions,
        patch=patch,
        truncated=truncated,
    )
