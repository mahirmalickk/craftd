"""Minecraft's NBT format, read and written with every tag's type kept, so a file Craftd changes (a world's name
in level.dat, the server list in servers.dat) comes back byte-for-byte the same except for what was changed.

A value is a Tag(type, value):
    TAG_Byte..TAG_Double  → int / float          TAG_String → str
    TAG_Byte_Array        → bytes                TAG_Int_Array / TAG_Long_Array → list[int]
    TAG_List              → List(item_type, [values])      (values are plain, all of item_type)
    TAG_Compound          → dict[str, Tag] (in file order)
"""

from __future__ import annotations

import gzip
import struct
from dataclasses import dataclass, field
from pathlib import Path

END, BYTE, SHORT, INT, LONG, FLOAT, DOUBLE, BYTE_ARRAY, STRING, LIST, COMPOUND, INT_ARRAY, LONG_ARRAY = range(13)
_FMT = {BYTE: ">b", SHORT: ">h", INT: ">i", LONG: ">q", FLOAT: ">f", DOUBLE: ">d"}


class NBTError(ValueError):
    pass


@dataclass
class List:
    item_type: int
    items: list = field(default_factory=list)


@dataclass
class Tag:
    type: int
    value: object

    # handy for compounds
    def get(self, key: str, default=None):
        if self.type == COMPOUND and isinstance(self.value, dict) and key in self.value:
            return self.value[key]
        return default

    def __getitem__(self, key: str) -> "Tag":
        return self.value[key]


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise NBTError("The file ends too early")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self) -> str:
        return self.take(self.unpack(">H")).decode("utf-8", errors="surrogateescape")

    def payload(self, tag: int, depth: int = 0):
        if depth > 512:
            raise NBTError("Nested too deeply")
        if tag in _FMT:
            return self.unpack(_FMT[tag])
        if tag == BYTE_ARRAY:
            return self.take(self.unpack(">i"))
        if tag == STRING:
            return self.string()
        if tag == LIST:
            inner, count = self.unpack(">b"), self.unpack(">i")
            return List(inner, [self.payload(inner, depth + 1) for _ in range(max(count, 0))])
        if tag == COMPOUND:
            out: dict[str, Tag] = {}
            while True:
                inner = self.unpack(">b")
                if inner == END:
                    return out
                key = self.string()
                out[key] = Tag(inner, self.payload(inner, depth + 1))
        if tag == INT_ARRAY:
            n = self.unpack(">i")
            return list(struct.unpack(f">{n}i", self.take(4 * n))) if n > 0 else []
        if tag == LONG_ARRAY:
            n = self.unpack(">i")
            return list(struct.unpack(f">{n}q", self.take(8 * n))) if n > 0 else []
        raise NBTError(f"Unknown tag type {tag}")


def _write(out: bytearray, tag: int, value) -> None:
    if tag in _FMT:
        out += struct.pack(_FMT[tag], value)
    elif tag == BYTE_ARRAY:
        out += struct.pack(">i", len(value)) + bytes(value)
    elif tag == STRING:
        raw = value.encode("utf-8", errors="surrogateescape")
        out += struct.pack(">H", len(raw)) + raw
    elif tag == LIST:
        out += struct.pack(">bi", value.item_type, len(value.items))
        for item in value.items:
            _write(out, value.item_type, item)
    elif tag == COMPOUND:
        for key, child in value.items():
            out += struct.pack(">b", child.type)
            _write(out, STRING, key)
            _write(out, child.type, child.value)
        out += b"\x00"
    elif tag == INT_ARRAY:
        out += struct.pack(f">i{len(value)}i", len(value), *value)
    elif tag == LONG_ARRAY:
        out += struct.pack(f">i{len(value)}q", len(value), *value)
    else:
        raise NBTError(f"Unknown tag type {tag}")


def loads(data: bytes) -> tuple[str, Tag, bool]:
    """(root name, root compound, was gzipped)."""
    gzipped = data[:2] == b"\x1f\x8b"
    if gzipped:
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError) as exc:
            raise NBTError(f"Not readable: {exc}") from None
    r = _Reader(data)
    if r.unpack(">b") != COMPOUND:
        raise NBTError("Doesn't start with a compound tag")
    name = r.string()
    return name, Tag(COMPOUND, r.payload(COMPOUND)), gzipped


def dumps(root: Tag, name: str = "", gzipped: bool = False) -> bytes:
    out = bytearray(b"\x0a")
    _write(out, STRING, name)
    _write(out, COMPOUND, root.value)
    data = bytes(out)
    return gzip.compress(data, mtime=0) if gzipped else data


def load(path: Path) -> tuple[str, Tag, bool]:
    return loads(Path(path).read_bytes())


def save(path: Path, root: Tag, name: str = "", gzipped: bool = False) -> None:
    """Write next to it first, then swap in: a crash halfway never leaves a broken file."""
    path = Path(path)
    tmp = path.with_name(path.name + ".craftd-tmp")
    tmp.write_bytes(dumps(root, name, gzipped))
    tmp.replace(path)


def plain(tag: Tag):
    """The same data as plain Python values (dicts, lists), for reading."""
    if tag.type == COMPOUND:
        return {k: plain(v) for k, v in tag.value.items()}
    if tag.type == LIST:
        return [plain(Tag(tag.value.item_type, item)) for item in tag.value.items]
    return tag.value
