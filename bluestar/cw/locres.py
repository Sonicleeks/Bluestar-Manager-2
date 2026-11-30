"""Unreal Engine .locres (text localisation resource) reader and writer.

Format (FTextLocalizationResource): an optional 16-byte magic GUID + version byte
(0 Legacy, 1 Compact, 2 Optimized_CRC32, 3 Optimized_CityHash64_UTF16), then for Compact+ an int64 offset
to the string table, for Optimized+ a uint32 entry count, then namespaces -> keys. Each key has a source
string hash and either the string (Legacy) or an index into the string table (Compact+, where Optimized+
also stores a reference count per string). Optimized+ also stores a uint32 hash before every namespace and
key name; those are kept from the file as read, since text mods only change existing entries.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..uasset.package import encode_fstring

MAGIC = struct.pack("<IIII", 0x7574140E, 0xFC034A67, 0x9D90154A, 0x1B7F37C3)
LEGACY, COMPACT, OPTIMIZED_CRC32, OPTIMIZED_CITYHASH = 0, 1, 2, 3


class LocresError(Exception):
    pass


class _R:
    def __init__(self, b: bytes):
        self.b, self.p = b, 0

    def take(self, n):
        if self.p + n > len(self.b):
            raise LocresError("unexpected end of .locres")
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def u8(self):
        return self.take(1)[0]

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def i32(self):
        return struct.unpack("<i", self.take(4))[0]

    def i64(self):
        return struct.unpack("<q", self.take(8))[0]

    def fstr(self) -> str:
        n = self.i32()
        if n == 0:
            return ""
        if n > 0:
            if n > 1 << 24:
                raise LocresError("bad string length")
            return self.take(n)[:-1].decode("utf-8", errors="replace")
        n = -n
        if n > 1 << 24:
            raise LocresError("bad string length")
        return self.take(n * 2)[:-2].decode("utf-16-le", errors="replace")


@dataclass
class Entry:
    key: str
    source_hash: int
    value: str
    key_hash: int = 0


@dataclass
class Namespace:
    name: str
    entries: list[Entry] = field(default_factory=list)
    name_hash: int = 0

    def get(self, key: str) -> Optional[Entry]:
        return next((e for e in self.entries if e.key == key), None)


@dataclass
class Locres:
    version: int = OPTIMIZED_CITYHASH
    namespaces: list[Namespace] = field(default_factory=list)
    raw: bytes = b""          # file as read (written back untouched if nothing changed)
    dirty: bool = False

    # ---- access -------------------------------------------------------- #
    def ns(self, name: str) -> Optional[Namespace]:
        return next((n for n in self.namespaces if n.name == name), None)

    def get(self, namespace: str, key: str) -> Optional[str]:
        n = self.ns(namespace)
        e = n.get(key) if n else None
        return e.value if e else None

    def set(self, namespace: str, key: str, value: str) -> bool:
        """Change an existing entry. Returns False when the namespace/key isn't in this file."""
        n = self.ns(namespace)
        e = n.get(key) if n else None
        if e is None:
            return False
        if e.value != value:
            e.value = value
            self.dirty = True
        return True

    def rows(self):
        for n in self.namespaces:
            for e in n.entries:
                yield n.name, e.key, e.value

    def __len__(self) -> int:
        return sum(len(n.entries) for n in self.namespaces)

    # ---- reading ------------------------------------------------------- #
    @classmethod
    def load(cls, path) -> "Locres":
        return cls.from_bytes(Path(path).read_bytes())

    @classmethod
    def from_bytes(cls, b: bytes) -> "Locres":
        r = _R(b)
        version = LEGACY
        if len(b) >= 16 and b[:16] == MAGIC:
            r.p = 16
            version = r.u8()
            if version > OPTIMIZED_CITYHASH:
                raise LocresError(f"unsupported .locres version {version}")
        strings: list[str] = []
        if version >= COMPACT:
            off = r.i64()
            if off != -1:
                back = r.p
                if not 0 <= off <= len(b):
                    raise LocresError("bad string table offset")
                r.p = off
                count = r.i32()
                if not 0 <= count < 10_000_000:
                    raise LocresError("bad string table size")
                for _ in range(count):
                    strings.append(r.fstr())
                    if version >= OPTIMIZED_CRC32:
                        r.i32()  # ref count (recomputed on save)
                r.p = back
        if version >= OPTIMIZED_CRC32:
            r.u32()  # total entry count (recomputed on save)
        loc = cls(version=version, raw=b)
        ns_count = r.u32()
        if ns_count > 1_000_000:
            raise LocresError("bad namespace count")
        for _ in range(ns_count):
            nh = r.u32() if version >= OPTIMIZED_CRC32 else 0
            ns = Namespace(r.fstr(), name_hash=nh)
            for _ in range(r.u32()):
                kh = r.u32() if version >= OPTIMIZED_CRC32 else 0
                key = r.fstr()
                src = r.u32()
                if version >= COMPACT:
                    idx = r.i32()
                    if not 0 <= idx < len(strings):
                        raise LocresError(f"bad string index {idx}")
                    value = strings[idx]
                else:
                    value = r.fstr()
                ns.entries.append(Entry(key, src, value, kh))
            loc.namespaces.append(ns)
        return loc

    # ---- writing ------------------------------------------------------- #
    def to_bytes(self) -> bytes:
        if self.raw and not self.dirty:
            return self.raw
        v = self.version
        out = bytearray()
        if v >= COMPACT:
            out += MAGIC + bytes([v])
            off_pos = len(out)
            out += struct.pack("<q", -1)
        if v >= OPTIMIZED_CRC32:
            out += struct.pack("<I", len(self))
        table: list[str] = []
        index: dict[str, int] = {}
        refs: list[int] = []
        out += struct.pack("<I", len(self.namespaces))
        for ns in self.namespaces:
            if v >= OPTIMIZED_CRC32:
                out += struct.pack("<I", ns.name_hash)
            out += encode_fstring(ns.name)
            out += struct.pack("<I", len(ns.entries))
            for e in ns.entries:
                if v >= OPTIMIZED_CRC32:
                    out += struct.pack("<I", e.key_hash)
                out += encode_fstring(e.key)
                out += struct.pack("<I", e.source_hash)
                if v >= COMPACT:
                    i = index.get(e.value)
                    if i is None:
                        i = index[e.value] = len(table)
                        table.append(e.value)
                        refs.append(0)
                    refs[i] += 1
                    out += struct.pack("<i", i)
                else:
                    out += encode_fstring(e.value)
        if v >= COMPACT:
            struct.pack_into("<q", out, off_pos, len(out))
            out += struct.pack("<i", len(table))
            for s, n in zip(table, refs):
                out += encode_fstring(s)
                if v >= OPTIMIZED_CRC32:
                    out += struct.pack("<i", n)
        return bytes(out)

    def save(self, path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.to_bytes())
        return path

    # ---- LocResUtility / Blue Star JSON export --------------------------- #
    def to_export_json(self, culture: str = "") -> dict:
        """The {"Items": [{"Culture", "Namespaces": [{"Name", "Strings": [{"Key", "Value"}]}]}]} layout."""
        return {"Items": [{"Culture": culture, "Namespaces": [
            {"Name": n.name, "Strings": [{"Key": e.key, "Value": e.value} for e in n.entries]}
            for n in self.namespaces]}]}


def rows_from_export_json(obj) -> list[tuple[str, str, str]]:
    """(namespace, key, value) rows from a LocResUtility/Blue Star base-text JSON (several layouts)."""
    rows: list[tuple[str, str, str]] = []
    if isinstance(obj, dict) and isinstance(obj.get("Items"), list):
        for item in obj["Items"]:
            for ns in (item or {}).get("Namespaces") or []:
                for s in (ns or {}).get("Strings") or []:
                    rows.append((str(ns.get("Name") or ""), str(s.get("Key") or ""), str(s.get("Value") or "")))
        return rows
    if isinstance(obj, dict):
        strings = obj.get("strings")
        if not isinstance(strings, dict):
            strings = next((v.get("strings") for v in obj.values() if isinstance(v, dict) and
                            isinstance(v.get("strings"), dict)), None)
        if isinstance(strings, dict):
            for ns, arr in strings.items():
                for s in arr if isinstance(arr, list) else []:
                    if isinstance(s, dict):
                        rows.append((str(ns), str(s.get("Key") or ""), str(s.get("Value") or "")))
    return rows
