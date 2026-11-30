"""Minimal Unreal .pak writer (and reader) - version 11, uncompressed, unencrypted.

Only used for the merged text pak (a handful of .locres files), the same job Blue Star Manager gives repak.
If a repak executable is set in Settings, that is used instead.

Layout written:
  [entry header + data] ...            each file, preceded by its FPakEntry (offset 0 in the inline copy)
  index:  mount point, file count, path-hash seed, no path-hash index,
          full directory index (offset/size/sha1), encoded entries, 0 unencoded entries
  full directory index: {"dir/": {"file": offset into encoded entries}} incl. every parent directory
  footer (FPakInfo v11): key guid, encrypted flag, magic, version, index offset/size/sha1, 5 compression names
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from ..uasset.package import encode_fstring

MAGIC = 0x5A6F12E1
VERSION = 11
MOUNT = "../../../"


class PakError(Exception):
    pass


def _entry_header(size: int, sha1: bytes) -> bytes:
    # Offset, Size, UncompressedSize, CompressionMethodIndex, Hash, Flags (encrypted), CompressionBlockSize
    return struct.pack("<qqqI", 0, size, size, 0) + sha1 + struct.pack("<BI", 0, 0)


def _encoded(offset: int, size: int) -> bytes:
    flags = 0
    flags |= (1 << 31) if offset < 1 << 32 else 0
    flags |= (1 << 30) if size < 1 << 32 else 0
    flags |= (1 << 29) if size < 1 << 32 else 0
    out = struct.pack("<I", flags)
    out += struct.pack("<I" if offset < 1 << 32 else "<Q", offset)
    out += struct.pack("<I" if size < 1 << 32 else "<Q", size)
    return out


def write_pak(files: dict[str, bytes], dest, mount: str = MOUNT) -> Path:
    """files: {"UNION/Content/.../Game.locres": data}. Paths use '/', relative to the mount point."""
    dest = Path(dest)
    body = bytearray()
    encoded = bytearray()
    dirs: dict[str, dict[str, int]] = {"/": {}}
    for path in sorted(files, key=str.lower):
        data = files[path]
        rel = path.replace("\\", "/").lstrip("/")
        if not rel or ".." in rel.split("/"):
            raise PakError(f"bad path in pak: {path!r}")
        sha1 = hashlib.sha1(data).digest()
        offset = len(body)
        body += _entry_header(len(data), sha1) + data
        folder, _, name = rel.rpartition("/")
        dkey = (folder + "/") if folder else "/"
        parts = folder.split("/") if folder else []
        for i in range(1, len(parts) + 1):
            dirs.setdefault("/".join(parts[:i]) + "/", {})
        dirs.setdefault(dkey, {})[name] = len(encoded)
        encoded += _encoded(offset, len(data))

    index_offset = len(body)
    fdi = bytearray(struct.pack("<i", len(dirs)))
    for d in sorted(dirs):
        fdi += encode_fstring(d) + struct.pack("<i", len(dirs[d]))
        for name in sorted(dirs[d]):
            fdi += encode_fstring(name) + struct.pack("<i", dirs[d][name])

    def build_index(fdi_offset: int) -> bytes:
        idx = bytearray(encode_fstring(mount))
        idx += struct.pack("<iQ", len(files), 0)          # entry count, path hash seed
        idx += struct.pack("<i", 0)                       # no path hash index
        idx += struct.pack("<i", 1)                       # full directory index present
        idx += struct.pack("<qq", fdi_offset, len(fdi)) + hashlib.sha1(fdi).digest()
        idx += struct.pack("<i", len(encoded)) + encoded
        idx += struct.pack("<i", 0)                       # no unencodable entries
        return bytes(idx)

    probe = build_index(0)
    index = build_index(index_offset + len(probe))
    footer = bytes(16) + struct.pack("<BIiqq", 0, MAGIC, VERSION, index_offset, len(index))
    footer += hashlib.sha1(index).digest() + bytes(32 * 5)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(bytes(body) + index + bytes(fdi) + footer)
    return dest


def read_pak(path) -> tuple[str, dict[str, bytes]]:
    """Read a pak written by write_pak (v11, uncompressed, full directory index). For checks and tests."""
    b = Path(path).read_bytes()
    foot = 16 + 1 + 4 + 4 + 8 + 8 + 20 + 160
    if len(b) < foot:
        raise PakError("too small to be a pak")
    f = b[-foot:]
    enc, magic, version, ioff, isize = struct.unpack_from("<BIiqq", f, 16)
    if magic != MAGIC:
        raise PakError("not a pak (magic)")
    if version != VERSION or enc:
        raise PakError(f"unsupported pak version {version}")
    index = b[ioff:ioff + isize]
    if hashlib.sha1(index).digest() != f[16 + 1 + 4 + 4 + 16:16 + 1 + 4 + 4 + 16 + 20]:
        raise PakError("index hash mismatch")
    p = 0

    def fstr():
        nonlocal p
        n = struct.unpack_from("<i", index if src is index else src, p)[0]
        p += 4
        if n >= 0:
            s = (index if src is index else src)[p:p + n][:-1].decode("utf-8")
            p += n
        else:
            s = (index if src is index else src)[p:p - n * 2][:-2].decode("utf-16-le")
            p += -n * 2
        return s

    src = index
    mount = fstr()
    count, _seed = struct.unpack_from("<iQ", index, p)
    p += 12
    has_phi = struct.unpack_from("<i", index, p)[0]
    p += 4
    if has_phi:
        raise PakError("path hash index not supported by this reader")
    has_fdi = struct.unpack_from("<i", index, p)[0]
    p += 4
    if not has_fdi:
        raise PakError("no directory index")
    foff, fsize = struct.unpack_from("<qq", index, p)
    p += 16 + 20
    elen = struct.unpack_from("<i", index, p)[0]
    p += 4
    encoded = index[p:p + elen]
    fdi_bytes = b[foff:foff + fsize]
    src, p = fdi_bytes, 0
    ndirs = struct.unpack_from("<i", fdi_bytes, p)[0]
    p += 4
    out: dict[str, bytes] = {}
    for _ in range(ndirs):
        d = fstr()
        n = struct.unpack_from("<i", fdi_bytes, p)[0]
        p += 4
        for _ in range(n):
            name = fstr()
            eo = struct.unpack_from("<i", fdi_bytes, p)[0]
            p += 4
            flags = struct.unpack_from("<I", encoded, eo)[0]
            q = eo + 4
            if flags & (1 << 31):
                off = struct.unpack_from("<I", encoded, q)[0]
                q += 4
            else:
                off = struct.unpack_from("<Q", encoded, q)[0]
                q += 8
            if flags & (1 << 30):
                size = struct.unpack_from("<I", encoded, q)[0]
            else:
                size = struct.unpack_from("<Q", encoded, q)[0]
            start = off + 53
            out[(d if d != "/" else "") + name] = b[start:start + size]
    if len(out) != count:
        raise PakError("entry count mismatch")
    return mount, out
