"""Name-map hashes, ported from UAssetAPI's CRCGenerator.cs (MIT, (c) atenfyr).

Each name-map entry is followed by a uint32: the low 16 bits are UE's Strihash_DEPRECATED of the
upper-cased name and the high 16 bits are StrCrc32 of the name as written (0 when the asset was saved
without case-preserving hashes).
"""
from __future__ import annotations


def _deprecated_table() -> list[int]:
    # MSB-first CRC-32 table (poly 0x04C11DB7) - UE's CRCTable_DEPRECATED
    out = []
    for i in range(256):
        c = i << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x04C11DB7) if c & 0x80000000 else (c << 1)
        out.append(c & 0xFFFFFFFF)
    return out


def _sb8_table() -> list[int]:
    # standard reflected CRC-32 table (poly 0xEDB88320) - the first of UE's CRCTablesSB8
    out = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        out.append(c)
    return out


_DEP = _deprecated_table()
_SB8 = _sb8_table()


def _to_upper(ch: str) -> str:
    o = ord(ch)
    return chr(o - 32) if 0x61 <= o <= 0x7A else ch


def _encode_char(ch: str, wide: bool) -> bytes:
    return ch.encode("utf-16-le") if wide else ch.encode("utf-8")


def strihash_deprecated(text: str, wide: bool = False) -> int:
    h = 0
    for ch in text:
        for b in _encode_char(_to_upper(ch), wide):
            h = ((h >> 8) & 0x00FFFFFF) ^ _DEP[(h ^ b) & 0xFF]
    return h & 0xFFFFFFFF


def str_crc32(text: str) -> int:
    crc = 0xFFFFFFFF
    units = text.encode("utf-16-le")
    for k in range(0, len(units), 2):  # C# strings are UTF-16 code units
        c = units[k] | (units[k + 1] << 8)
        for _ in range(4):  # UE hashes each TCHAR as 4 bytes
            crc = (crc >> 8) ^ _SB8[(crc ^ c) & 0xFF]
            c >>= 8
    return (~crc) & 0xFFFFFFFF


def name_hash(text: str, case_preserving: bool = True) -> int:
    wide = any(ord(c) > 127 for c in text)
    a = strihash_deprecated(text, wide)
    b = str_crc32(text) if case_preserving else 0
    return (a & 0xFFFF) | ((b & 0xFFFF) << 16)
