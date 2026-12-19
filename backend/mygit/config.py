"""Minimal Git config + identity handling (stdlib only)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .objects import Person, format_tz, now_timestamp


def parse_config_file(path: Path) -> dict[str, str]:
    """Parse a small subset of Git's INI config into ``section.key -> value``."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    section = ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and "]" in line:
            section = line[1 : line.index("]")].strip().lower()
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().lower()
        value = value.strip()
        if value.startswith('"') and value.endswith('"') and len(value) >= 2:
            value = value[1:-1]
        # Drop trailing inline comments introduced by " #" or " ;".
        for marker in (" #", " ;"):
            if marker in value and not value.startswith(("'", '"')):
                value = value.split(marker, 1)[0].rstrip()
        if section:
            values[f"{section}.{key}"] = value
        else:
            values[key] = value
    return values


def global_config_paths() -> list[Path]:
    paths: list[Path] = []
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        paths.append(Path(xdg) / "git" / "config")
    try:
        paths.append(Path.home() / ".gitconfig")
    except RuntimeError:
        pass
    return paths


def load_config(common_dir: Path) -> dict[str, str]:
    config: dict[str, str] = {}
    for path in global_config_paths():
        config.update(parse_config_file(path))
    config.update(parse_config_file(Path(common_dir) / "config"))
    return config


def _parse_date_override(value: str | None) -> tuple[int, str] | None:
    if not value:
        return None
    text = value.strip()
    if re.fullmatch(r"\d+", text):
        return int(text), now_timestamp()[1]
    match = re.fullmatch(r"@?(\d+)\s+([+-]\d{4})", text)
    if match:
        return int(match.group(1)), match.group(2)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return int(parsed.timestamp()), format_tz(int(parsed.utcoffset().total_seconds()))
    except ValueError:
        return None


@dataclass
class Identity:
    author: Person
    committer: Person
    author_ts: int
    author_tz: str
    committer_ts: int
    committer_tz: str


def get_identity(common_dir: Path) -> Identity:
    config = load_config(common_dir)
    default_name = config.get("user.name") or "mygit"
    default_email = config.get("user.email") or "mygit@localhost"
    author_name = os.environ.get("GIT_AUTHOR_NAME") or default_name
    author_email = os.environ.get("GIT_AUTHOR_EMAIL") or default_email
    committer_name = os.environ.get("GIT_COMMITTER_NAME") or default_name
    committer_email = os.environ.get("GIT_COMMITTER_EMAIL") or default_email

    now_ts, now_tz = now_timestamp()
    author_ts, author_tz = _parse_date_override(os.environ.get("GIT_AUTHOR_DATE")) or (now_ts, now_tz)
    committer_ts, committer_tz = _parse_date_override(os.environ.get("GIT_COMMITTER_DATE")) or (now_ts, now_tz)
    return Identity(
        author=Person(author_name, author_email),
        committer=Person(committer_name, committer_email),
        author_ts=author_ts,
        author_tz=author_tz,
        committer_ts=committer_ts,
        committer_tz=committer_tz,
    )
