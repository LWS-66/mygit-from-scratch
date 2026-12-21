"""Git object storage: hashing, loose objects, packfiles and object parsing.

Everything in this module is implemented with the Python standard library only.
The on-disk formats follow Git's own formats so that repositories created by
mygit can be read by the real ``git`` binary (and vice versa).
"""

from __future__ import annotations

import hashlib
import re
import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .errors import AmbiguousHash, CorruptObject, InvalidRequest, NotFound, UnsupportedRepository

# ---------------------------------------------------------------------------
# Object types
# ---------------------------------------------------------------------------

TYPE_COMMIT = "commit"
TYPE_TREE = "tree"
TYPE_BLOB = "blob"
TYPE_TAG = "tag"
VALID_TYPES = (TYPE_COMMIT, TYPE_TREE, TYPE_BLOB, TYPE_TAG)

_PACK_TYPE_NAMES = {1: TYPE_COMMIT, 2: TYPE_TREE, 3: TYPE_BLOB, 4: TYPE_TAG}
_PACK_TYPE_NUMBERS = {v: k for k, v in _PACK_TYPE_NAMES.items()}

MAX_TEXT_BYTES = 200_000
_HEX_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")


def is_hex(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-fA-F]+", value or ""))


def object_hash(obj_type: str, data: bytes) -> str:
    """Return the SHA-1 content address for a Git object."""
    if obj_type not in VALID_TYPES:
        raise ValueError(f"invalid object type: {obj_type!r}")
    header = f"{obj_type} {len(data)}".encode("ascii") + b"\0"
    return hashlib.sha1(header + data).hexdigest()


def is_binary_blob(data: bytes) -> bool:
    """A blob is treated as text when it is valid UTF-8 and contains no NUL."""
    if b"\0" in data:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


# ---------------------------------------------------------------------------
# Parsed objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    name: str
    email: str


@dataclass
class CommitData:
    tree: str
    parents: list[str] = field(default_factory=list)
    author: Person = field(default_factory=lambda: Person("", ""))
    committer: Person = field(default_factory=lambda: Person("", ""))
    author_ts: int = 0
    author_tz: str = "+0000"
    committer_ts: int = 0
    committer_tz: str = "+0000"
    message: str = ""
    subject: str = ""

    @property
    def author_date(self) -> str:
        return format_iso_date(self.author_ts, self.author_tz)

    @property
    def commit_date(self) -> str:
        return format_iso_date(self.committer_ts, self.committer_tz)


@dataclass(frozen=True)
class TreeEntry:
    mode: str
    name: str
    hash: str

    @property
    def type(self) -> str:
        if self.mode in ("40000", "040000"):
            return TYPE_TREE
        if self.mode == "160000":
            return TYPE_COMMIT  # gitlink / submodule
        return TYPE_BLOB

    @property
    def is_tree(self) -> bool:
        return self.type == TYPE_TREE

    @property
    def is_gitlink(self) -> bool:
        return self.type == TYPE_COMMIT

    @property
    def display_mode(self) -> str:
        mode = self.mode
        if mode.startswith("0") and len(mode) > 1:
            mode = mode.lstrip("0") or "0"
        return mode


_IDENT_RE = re.compile(r"^(.*?) <([^>]*)> (\d+) ([+-]\d{4})$")


def parse_ident(value: str) -> tuple[str, str, int, str]:
    """Parse ``Name <email> 1700000000 +0800`` -> (name, email, ts, tz)."""
    match = _IDENT_RE.match(value.strip())
    if match:
        name, email, ts, tz = match.groups()
        return name, email, int(ts), tz
    # Tolerate malformed identities from hand-crafted commits.
    if "<" in value and ">" in value:
        name, rest = value.split("<", 1)
        email = rest.split(">", 1)[0]
        return name.strip(), email.strip(), 0, "+0000"
    return value.strip(), "", 0, "+0000"


def parse_commit(data: bytes) -> CommitData:
    """Parse a commit object's content (without the ``commit <size>\\0`` header)."""
    header_bytes, sep, message_bytes = data.partition(b"\n\n")
    if not sep:
        header_bytes, message_bytes = data, b""

    tree = ""
    parents: list[str] = []
    author = Person("", "")
    committer = Person("", "")
    author_ts, author_tz = 0, "+0000"
    committer_ts, committer_tz = 0, "+0000"

    for raw_line in header_bytes.split(b"\n"):
        if not raw_line or raw_line.startswith(b" "):
            # Continuation line (e.g. gpgsig) — not needed by mygit.
            continue
        line = raw_line.decode("utf-8", errors="replace")
        key, _, value = line.partition(" ")
        if key == "tree":
            tree = value.strip()
        elif key == "parent":
            parents.append(value.strip())
        elif key == "author":
            name, email, ts, tz = parse_ident(value)
            author = Person(name, email)
            author_ts, author_tz = ts, tz
        elif key == "committer":
            name, email, ts, tz = parse_ident(value)
            committer = Person(name, email)
            committer_ts, committer_tz = ts, tz

    if not tree:
        raise CorruptObject("commit object has no tree")

    message = message_bytes.decode("utf-8", errors="replace").rstrip("\n")
    subject = message.split("\n", 1)[0] if message else ""
    return CommitData(
        tree=tree,
        parents=parents,
        author=author,
        committer=committer,
        author_ts=author_ts,
        author_tz=author_tz,
        committer_ts=committer_ts,
        committer_tz=committer_tz,
        message=message,
        subject=subject,
    )


def encode_commit(
    *,
    tree: str,
    parents: list[str],
    author: Person,
    committer: Person,
    author_ts: int,
    author_tz: str,
    committer_ts: int,
    committer_tz: str,
    message: str,
) -> bytes:
    lines = [f"tree {tree}"]
    lines.extend(f"parent {parent}" for parent in parents)
    lines.append(f"author {author.name} <{author.email}> {author_ts} {author_tz}")
    lines.append(f"committer {committer.name} <{committer.email}> {committer_ts} {committer_tz}")
    body = message if message.endswith("\n") else message + "\n"
    return ("\n".join(lines) + "\n\n").encode("utf-8") + body.encode("utf-8")


def parse_tree(data: bytes) -> list[TreeEntry]:
    """Parse a tree object's content into entries, preserving Git's order."""
    entries: list[TreeEntry] = []
    pos = 0
    size = len(data)
    while pos < size:
        space = data.find(b" ", pos)
        if space < 0:
            raise CorruptObject("malformed tree: missing mode separator")
        nul = data.find(b"\0", space + 1)
        if nul < 0 or nul + 21 > size:
            raise CorruptObject("malformed tree: truncated entry")
        mode = data[pos:space].decode("ascii", errors="replace")
        name = data[space + 1 : nul].decode("utf-8", errors="replace")
        if not name or name in (".", "..") or "/" in name:
            raise CorruptObject(f"malformed tree: invalid entry name {name!r}")
        sha = data[nul + 1 : nul + 21].hex()
        entries.append(TreeEntry(mode=mode, name=name, hash=sha))
        pos = nul + 21
    return entries


def tree_sort_key(name: str, is_tree: bool) -> bytes:
    """Git sorts tree entries byte-wise, treating directories as ``name/``."""
    return name.encode("utf-8", errors="replace") + (b"/" if is_tree else b"")


def encode_tree(entries: list[tuple[str, str, str]]) -> bytes:
    """Encode ``[(mode, name, hash), ...]`` into a Git tree object's content."""
    prepared = []
    for mode, name, sha in entries:
        display_mode = mode.lstrip("0") or "0" if mode.startswith("0") and len(mode) > 1 else mode
        is_tree = display_mode in ("40000", "040000")
        prepared.append((display_mode, name, sha, is_tree))
    prepared.sort(key=lambda item: tree_sort_key(item[1], item[3]))
    chunks: list[bytes] = []
    for mode, name, sha, _is_tree in prepared:
        chunks.append(f"{mode} {name}".encode("utf-8") + b"\0" + bytes.fromhex(sha))
    return b"".join(chunks)


def parse_tag_target(data: bytes) -> str | None:
    """Return the target hash of a tag object (the ``object`` header)."""
    for raw_line in data.split(b"\n", 10):
        if raw_line.startswith(b"object "):
            value = raw_line[len(b"object ") :].decode("ascii", errors="ignore").strip()
            if len(value) == 40 and is_hex(value):
                return value.lower()
            return None
        if not raw_line:
            break
    return None


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------


def tz_to_offset(tz: str) -> int:
    """``+0800`` -> 28800 seconds (best effort; invalid -> 0)."""
    if not tz or len(tz) < 5 or tz[0] not in "+-":
        return 0
    try:
        hours = int(tz[1:3])
        minutes = int(tz[3:5])
    except ValueError:
        return 0
    sign = 1 if tz[0] == "+" else -1
    return sign * (hours * 3600 + minutes * 60)


def format_iso_date(timestamp: int, tz: str) -> str:
    """Format a Git timestamp + tz as ISO 8601 with numeric offset."""
    try:
        tzinfo = timezone(timedelta(seconds=tz_to_offset(tz)))
        return datetime.fromtimestamp(int(timestamp), tz=tzinfo).isoformat()
    except (OverflowError, OSError, ValueError):
        return datetime.fromtimestamp(0, tz=timezone.utc).isoformat()


def format_tz(offset_seconds: int) -> str:
    sign = "+" if offset_seconds >= 0 else "-"
    minutes = abs(int(offset_seconds)) // 60
    return f"{sign}{minutes // 60:02d}{minutes % 60:02d}"


def now_timestamp() -> tuple[int, str]:
    now = datetime.now().astimezone()
    offset = now.utcoffset() or timedelta(0)
    return int(now.timestamp()), format_tz(int(offset.total_seconds()))


# ---------------------------------------------------------------------------
# Packfile support (read-only)
# ---------------------------------------------------------------------------


def _read_delta_varint(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise CorruptObject("truncated delta header")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            break
        shift += 7
        if shift > 63:
            raise CorruptObject("delta header too large")
    return result, pos


def apply_delta(base: bytes, delta: bytes) -> bytes:
    """Apply a Git delta stream to a base object."""
    src_size, pos = _read_delta_varint(delta, 0)
    dst_size, pos = _read_delta_varint(delta, pos)
    if src_size != len(base):
        raise CorruptObject("delta source size mismatch")
    out = bytearray()
    size = len(delta)
    while pos < size:
        cmd = delta[pos]
        pos += 1
        if cmd & 0x80:
            copy_offset = 0
            copy_size = 0
            if cmd & 0x01:
                copy_offset |= delta[pos]
                pos += 1
            if cmd & 0x02:
                copy_offset |= delta[pos] << 8
                pos += 1
            if cmd & 0x04:
                copy_offset |= delta[pos] << 16
                pos += 1
            if cmd & 0x08:
                copy_offset |= delta[pos] << 24
                pos += 1
            if cmd & 0x10:
                copy_size |= delta[pos]
                pos += 1
            if cmd & 0x20:
                copy_size |= delta[pos] << 8
                pos += 1
            if cmd & 0x40:
                copy_size |= delta[pos] << 16
                pos += 1
            if copy_size == 0:
                copy_size = 0x10000
            if copy_offset + copy_size > len(base):
                raise CorruptObject("delta copy out of range")
            out.extend(base[copy_offset : copy_offset + copy_size])
        elif cmd:
            if pos + cmd > size:
                raise CorruptObject("delta insert out of range")
            out.extend(delta[pos : pos + cmd])
            pos += cmd
        else:
            raise CorruptObject("invalid delta opcode 0")
    if len(out) != dst_size:
        raise CorruptObject("delta result size mismatch")
    return bytes(out)


class _PackIndex:
    """Read-only parser for ``.idx`` files (v1 and v2)."""

    def __init__(self, idx_path: Path) -> None:
        self.path = idx_path
        self.pack_path = idx_path.with_suffix(".pack")
        self.hashes: list[str] = []
        self.offsets: dict[str, int] = {}
        self.offset_to_hash: dict[int, str] = {}
        self._load()

    def _load(self) -> None:
        data = self.path.read_bytes()
        if data[:4] == b"\xfftOc":
            version = struct.unpack(">I", data[4:8])[0]
            if version != 2:
                raise UnsupportedRepository(f"unsupported pack index version {version}: {self.path.name}")
            fanout = struct.unpack(">256I", data[8:8 + 1024])
            count = fanout[255]
            pos = 8 + 1024
            raw_hashes = data[pos : pos + count * 20]
            pos += count * 20
            pos += count * 4  # CRC32 table
            raw_offsets = struct.unpack(f">{count}I", data[pos : pos + count * 4]) if count else ()
            pos += count * 4
            large_count = sum(1 for value in raw_offsets if value & 0x80000000)
            large_offsets = struct.unpack(f">{large_count}Q", data[pos : pos + large_count * 8]) if large_count else ()
            hashes = [raw_hashes[i * 20 : (i + 1) * 20].hex() for i in range(count)]
            offsets = []
            for value in raw_offsets:
                if value & 0x80000000:
                    big_index = value & 0x7FFFFFFF
                    if big_index >= len(large_offsets):
                        raise CorruptObject(f"bad large offset in {self.path.name}")
                    offsets.append(large_offsets[big_index])
                else:
                    offsets.append(value)
        else:
            # Version 1 layout: fanout table + (offset, hash) pairs.
            fanout = struct.unpack(">256I", data[:1024])
            count = fanout[255]
            pos = 1024
            hashes = []
            offsets = []
            for _ in range(count):
                offset = struct.unpack(">I", data[pos : pos + 4])[0]
                sha = data[pos + 4 : pos + 24].hex()
                pos += 24
                hashes.append(sha)
                offsets.append(offset)
        for sha, offset in zip(hashes, offsets):
            self.hashes.append(sha)
            self.offsets[sha] = offset
            self.offset_to_hash[offset] = sha

    def offset_for(self, sha: str) -> int | None:
        return self.offsets.get(sha)


class _PackFile:
    """Read objects from a single ``.pack`` file, resolving delta chains."""

    def __init__(self, pack_path: Path, index: _PackIndex) -> None:
        self.path = pack_path
        self.index = index
        self._cache: dict[int, tuple[str, bytes]] = {}

    def read_at(self, offset: int, store: "ObjectStore") -> tuple[str, bytes]:
        if offset in self._cache:
            return self._cache[offset]
        with self.path.open("rb") as handle:
            handle.seek(offset)
            first = handle.read(1)
            if not first:
                raise CorruptObject(f"pack offset out of range: {offset}")
            byte = first[0]
            obj_type = (byte >> 4) & 0x07
            size = byte & 0x0F
            shift = 4
            while byte & 0x80:
                raw = handle.read(1)
                if not raw:
                    raise CorruptObject("truncated pack object header")
                byte = raw[0]
                size |= (byte & 0x7F) << shift
                shift += 7
                if shift > 63:
                    raise CorruptObject("pack object size too large")

            base_offset: int | None = None
            base_hash: str | None = None
            if obj_type == 6:  # OFS_DELTA
                raw = handle.read(1)
                if not raw:
                    raise CorruptObject("truncated OFS_DELTA header")
                byte = raw[0]
                delta_offset = byte & 0x7F
                while byte & 0x80:
                    raw = handle.read(1)
                    if not raw:
                        raise CorruptObject("truncated OFS_DELTA header")
                    byte = raw[0]
                    delta_offset = ((delta_offset + 1) << 7) | (byte & 0x7F)
                base_offset = offset - delta_offset
            elif obj_type == 7:  # REF_DELTA
                raw = handle.read(20)
                if len(raw) < 20:
                    raise CorruptObject("truncated REF_DELTA header")
                base_hash = raw.hex()
            elif obj_type not in (1, 2, 3, 4):
                raise CorruptObject(f"unsupported pack object type {obj_type}")

            decompressor = zlib.decompressobj()
            chunks: list[bytes] = []
            while not decompressor.eof:
                chunk = handle.read(65536)
                if not chunk:
                    break
                chunks.append(decompressor.decompress(chunk))
            data = b"".join(chunks)
            if decompressor.unconsumed_tail:
                # Extremely unlikely for well-formed packs; retry with the tail.
                chunks.append(decompressor.decompress(decompressor.unconsumed_tail))
                data = b"".join(chunks)
            if len(data) != size:
                raise CorruptObject(
                    f"pack object size mismatch at {offset}: expected {size}, got {len(data)}"
                )

        if obj_type in _PACK_TYPE_NAMES:
            result = (_PACK_TYPE_NAMES[obj_type], data)
        elif obj_type == 6:
            assert base_offset is not None
            base_type, base_data = self.read_at(base_offset, store)
            result = (base_type, apply_delta(base_data, data))
        else:
            assert base_hash is not None
            base_type, base_data = store.read_object(base_hash)
            result = (base_type, apply_delta(base_data, data))

        self._cache[offset] = result
        return result


class ObjectStore:
    """Read/write access to a Git object database (loose + packed objects)."""

    def __init__(self, objects_dir: Path) -> None:
        self.objects_dir = Path(objects_dir)
        self._cache: dict[str, tuple[str, bytes]] = {}
        self._packs: list[tuple[_PackIndex, _PackFile]] | None = None

    # -- packfiles ---------------------------------------------------------

    def _load_packs(self) -> list[tuple[_PackIndex, _PackFile]]:
        if self._packs is not None:
            return self._packs
        packs: list[tuple[_PackIndex, _PackFile]] = []
        pack_dir = self.objects_dir / "pack"
        if pack_dir.is_dir():
            for idx_path in sorted(pack_dir.glob("*.idx")):
                try:
                    index = _PackIndex(idx_path)
                except (OSError, CorruptObject, UnsupportedRepository, struct.error):
                    continue
                if not index.pack_path.is_file():
                    continue
                packs.append((index, _PackFile(index.pack_path, index)))
        self._packs = packs
        return packs

    # -- reading -----------------------------------------------------------

    def _loose_path(self, sha: str) -> Path:
        return self.objects_dir / sha[:2] / sha[2:]

    def has_object(self, sha: str) -> bool:
        sha = sha.lower()
        if self._loose_path(sha).is_file():
            return True
        for index, _pack in self._load_packs():
            if sha in index.offsets:
                return True
        return False

    def read_object(self, sha: str) -> tuple[str, bytes]:
        """Return ``(type, content)`` for a full 40-char object hash."""
        sha = sha.lower()
        if sha in self._cache:
            return self._cache[sha]
        loose = self._loose_path(sha)
        if loose.is_file():
            result = self._read_loose(loose)
            self._cache[sha] = result
            return result
        for index, pack in self._load_packs():
            offset = index.offset_for(sha)
            if offset is not None:
                try:
                    result = pack.read_at(offset, self)
                except (OSError, zlib.error) as exc:
                    raise CorruptObject(f"failed to read packed object {sha}: {exc}") from exc
                self._cache[sha] = result
                return result
        raise NotFound(f"Object '{sha}' not found")

    @staticmethod
    def _read_loose(path: Path) -> tuple[str, bytes]:
        try:
            raw = zlib.decompress(path.read_bytes())
        except (OSError, zlib.error) as exc:
            raise CorruptObject(f"cannot read loose object {path.name}: {exc}") from exc
        header, sep, content = raw.partition(b"\0")
        if not sep:
            raise CorruptObject(f"malformed loose object {path.name}")
        try:
            type_name, size_text = header.decode("ascii").split(" ", 1)
            expected = int(size_text)
        except (UnicodeDecodeError, ValueError) as exc:
            raise CorruptObject(f"malformed loose object header {path.name}") from exc
        if type_name not in VALID_TYPES:
            raise CorruptObject(f"unknown object type {type_name!r}")
        if len(content) != expected:
            raise CorruptObject(f"object size mismatch for {path.name}")
        return type_name, content

    # -- writing -----------------------------------------------------------

    def write_object(self, obj_type: str, data: bytes) -> str:
        sha = object_hash(obj_type, data)
        target = self._loose_path(sha)
        if target.is_file():
            return sha
        target.parent.mkdir(parents=True, exist_ok=True)
        header = f"{obj_type} {len(data)}".encode("ascii") + b"\0"
        payload = header + data
        compressed = zlib.compress(payload, level=6)
        temp = target.with_name(target.name + f".tmp-{id(data)}")
        try:
            temp.write_bytes(compressed)
            temp.replace(target)
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass
        self._cache[sha] = (obj_type, data)
        return sha

    # -- prefix resolution -------------------------------------------------

    def iter_hashes(self) -> set[str]:
        hashes: set[str] = set()
        if self.objects_dir.is_dir():
            for entry in self.objects_dir.iterdir():
                if not entry.is_dir() or len(entry.name) != 2:
                    continue
                prefix = entry.name.lower()
                if not is_hex(prefix):
                    continue
                try:
                    for child in entry.iterdir():
                        if child.is_file() and len(child.name) == 38:
                            h = child.name.lower()
                            if is_hex(h):
                                hashes.add(prefix + h)
                except OSError:
                    continue
        for index, _pack in self._load_packs():
            hashes.update(index.hashes)
        return hashes

    def resolve_prefix(self, prefix: str) -> str:
        """Resolve a full hash or a unique >= 4 hex prefix to a full object hash."""
        candidate = (prefix or "").strip().lower()
        if not candidate or not is_hex(candidate):
            raise InvalidRequest(f"Invalid object hash '{prefix}'")
        if len(candidate) < 4 or len(candidate) > 40:
            raise InvalidRequest("Object hash prefix must be 4-40 hexadecimal characters")
        if len(candidate) == 40:
            if self.has_object(candidate):
                return candidate
            raise NotFound(f"Object '{candidate}' not found")
        matches: set[str] = set()
        loose_dir = self.objects_dir / candidate[:2]
        if loose_dir.is_dir():
            try:
                for child in loose_dir.iterdir():
                    if child.is_file() and len(child.name) == 38 and child.name.startswith(candidate[2:]):
                        matches.add(candidate[:2] + child.name.lower())
            except OSError:
                pass
        for index, _pack in self._load_packs():
            for sha in index.hashes:
                if sha.startswith(candidate):
                    matches.add(sha)
        if not matches:
            raise NotFound(f"Object prefix '{prefix}' not found")
        if len(matches) > 1:
            raise AmbiguousHash(f"Ambiguous object prefix '{prefix}' ({len(matches)} matches)")
        return next(iter(matches))
