"""BLAKE3 hash (default 32-byte output), in plain Python - written from the BLAKE3 specification
(https://github.com/BLAKE3-team/BLAKE3-specs). Used to re-hash IoStore chunks (.utoc stores the first 20
bytes of each chunk's BLAKE3) after the CSS order is patched into a container. Not fast, but a container of
a few hundred KB takes a second or two."""
from __future__ import annotations

import struct

IV = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)
PERM = (2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8)
CHUNK_START, CHUNK_END, PARENT, ROOT = 1, 2, 4, 8
BLOCK, CHUNK = 64, 1024
M32 = 0xFFFFFFFF


def _schedules() -> list[tuple[int, ...]]:
    s = list(range(16))
    out = []
    for _ in range(7):
        out.append(tuple(s))
        s = [s[p] for p in PERM]
    return out


SCHEDULE = _schedules()


def compress(cv, block_words, counter: int, block_len: int, flags: int) -> list[int]:
    v = [cv[0], cv[1], cv[2], cv[3], cv[4], cv[5], cv[6], cv[7],
         IV[0], IV[1], IV[2], IV[3], counter & M32, (counter >> 32) & M32, block_len, flags]
    m = block_words
    for s in SCHEDULE:
        for a, b, c, d, i, j in ((0, 4, 8, 12, 0, 1), (1, 5, 9, 13, 2, 3), (2, 6, 10, 14, 4, 5),
                                 (3, 7, 11, 15, 6, 7), (0, 5, 10, 15, 8, 9), (1, 6, 11, 12, 10, 11),
                                 (2, 7, 8, 13, 12, 13), (3, 4, 9, 14, 14, 15)):
            va, vb, vc, vd = v[a], v[b], v[c], v[d]
            va = (va + vb + m[s[i]]) & M32
            vd ^= va
            vd = ((vd >> 16) | (vd << 16)) & M32
            vc = (vc + vd) & M32
            vb ^= vc
            vb = ((vb >> 12) | (vb << 20)) & M32
            va = (va + vb + m[s[j]]) & M32
            vd ^= va
            vd = ((vd >> 8) | (vd << 24)) & M32
            vc = (vc + vd) & M32
            vb ^= vc
            vb = ((vb >> 7) | (vb << 25)) & M32
            v[a], v[b], v[c], v[d] = va, vb, vc, vd
    for i in range(8):
        v[i] ^= v[i + 8]
        v[i + 8] ^= cv[i]
    return v


def _words(block: bytes) -> tuple[int, ...]:
    if len(block) < BLOCK:
        block = block + b"\0" * (BLOCK - len(block))
    return struct.unpack("<16I", block)


def _chunk_output(data: bytes, counter: int):
    """The chunk's last block, ready to compress (as a chaining value or as the root)."""
    cv = list(IV)
    n = max(1, (len(data) + BLOCK - 1) // BLOCK)
    for b in range(n - 1):
        flags = CHUNK_START if b == 0 else 0
        cv = compress(cv, _words(data[b * BLOCK:(b + 1) * BLOCK]), counter, BLOCK, flags)[:8]
    last = data[(n - 1) * BLOCK:]
    flags = CHUNK_END | (CHUNK_START if n == 1 else 0)
    return cv, _words(last), counter, len(last), flags


def _parent_output(left: list[int], right: list[int]):
    return list(IV), tuple(left) + tuple(right), 0, BLOCK, PARENT


def digest(data: bytes, length: int = 32) -> bytes:
    data = bytes(data)
    chunks = max(1, (len(data) + CHUNK - 1) // CHUNK)
    stack: list[list[int]] = []
    out = None
    for i in range(chunks):
        out = _chunk_output(data[i * CHUNK:(i + 1) * CHUNK], i)
        if i == chunks - 1:
            break
        cv = compress(*out)[:8]
        total = i + 1                     # merge completed subtrees (as many as trailing zero bits)
        while total & 1 == 0:
            cv = compress(*_parent_output(stack.pop(), cv))[:8]
            total >>= 1
        stack.append(cv)
    while stack:                           # fold the right edge into the root
        cv = compress(*out)[:8]
        out = _parent_output(stack.pop(), cv)
    cv, words, counter, block_len, flags = out
    res = b""
    n = 0
    while len(res) < length:
        res += struct.pack("<16I", *compress(cv, words, n, block_len, flags | ROOT))
        n += 1
    return res[:length]


def hexdigest(data: bytes, length: int = 32) -> str:
    return digest(data, length).hex()
