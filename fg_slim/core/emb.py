"""Street Fighter IV texture containers (.emb): a list of DDS pictures, made half as large.

Layout: "#EMB", the number of files at 12, where their table starts at 24 and the names' at 28.
A table row is an offset, counted from the row itself, and a size.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import List, Optional, Tuple

from fg_slim.core import bcscale

_FORMATS = {b"DXT1": "PF_DXT1", b"DXT5": "PF_DXT5"}
_BLOCK = {b"DXT1": 8, b"DXT3": 16, b"DXT5": 16}
SMALLEST = 1024  # pictures below this stay as they are
_DONE = b"FGSL"  # left in an unused part of the DDS header, so no picture is halved twice
_DONE_AT = 32


def _files(data: bytes) -> Optional[Tuple[int, List[Tuple[int, int]]]]:
    if data[:4] != b"#EMB" or len(data) < 32:
        return None
    count, table = struct.unpack_from("<I", data, 12)[0], struct.unpack_from("<I", data, 24)[0]
    rows = []
    for i in range(count):
        at = table + 8 * i
        off, size = struct.unpack_from("<II", data, at)
        if at + off + size > len(data):
            return None
        rows.append((at + off, size))
    return table, rows


def _size(kind: bytes, w: int, h: int) -> int:
    return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * _BLOCK[kind]


def _picture(dds: bytes, length: int) -> Optional[Tuple[bytes, int, int, int]]:
    """(format, width, height, sizes stored), or None for a kind that is left alone.

    Only needs the first 128 bytes of the `length` the picture has.
    """
    if dds[:4] != b"DDS " or len(dds) < 128 or dds[_DONE_AT : _DONE_AT + 4] == _DONE:
        return None
    h, w = struct.unpack_from("<II", dds, 12)
    mips, kind = max(1, struct.unpack_from("<I", dds, 28)[0]), dds[84:88]
    if kind not in _BLOCK or max(w, h) < SMALLEST or min(w, h) < 8 or w & (w - 1) or h & (h - 1):
        return None
    if length != 128 + sum(_size(kind, max(1, w >> i), max(1, h >> i)) for i in range(mips)):
        return None
    if mips == 1 and not (kind in _FORMATS and bcscale.available()):
        return None
    return kind, w, h, mips


def halve_dds(dds: bytes) -> bytes:
    """The picture at half its width and height; unchanged if it is small or unusual."""
    pic = _picture(dds, len(dds))
    if not pic:
        return dds
    kind, w, h, mips = pic
    top = _size(kind, w, h)
    if mips > 1:
        body = dds[128 + top :]
    else:
        body = bcscale.shrink(dds[128:], _FORMATS[kind], w, h, 2)
    head = bytearray(dds[:128])
    struct.pack_into("<III", head, 12, h // 2, w // 2, _size(kind, w // 2, h // 2))
    if mips > 1:
        struct.pack_into("<I", head, 28, mips - 1)
    head[_DONE_AT : _DONE_AT + 4] = _DONE
    return bytes(head) + body


def saving(path: Path) -> float:
    """The share of a container's size that halve() would free, from its headers alone."""
    with open(path, "rb") as f:
        head = f.read(32)
        if head[:4] != b"#EMB" or len(head) < 32:
            return 0.0
        count, table = struct.unpack_from("<I", head, 12)[0], struct.unpack_from("<I", head, 24)[0]
        f.seek(table)
        rows = f.read(8 * count)
        freed = 0
        for i in range(len(rows) // 8):
            off, size = struct.unpack_from("<II", rows, 8 * i)
            f.seek(table + 8 * i + off)
            pic = _picture(f.read(128), size)
            if pic:
                kind, w, h, mips = pic
                top = _size(kind, w, h)
                freed += top if mips > 1 else top - _size(kind, w // 2, h // 2)
        return freed / max(1, f.seek(0, 2))


def halve(data: bytes) -> Optional[bytes]:
    """The container with every large picture halved, or None if nothing changes."""
    found = _files(data)
    if not found or not found[1]:
        return None
    table, rows = found
    names = struct.unpack_from("<I", data, 28)[0]
    end = max(at + size for at, size in rows)
    out, places, changed = bytearray(data[: min(at for at, _ in rows)]), [], False
    for at, size in rows:
        new = halve_dds(data[at : at + size])
        changed |= len(new) != size
        # Keeps each picture as well aligned as it was, up to 64 bytes.
        step = next(n for n in (64, 32, 16, 4, 1) if at % n == 0)
        out += bytes(-len(out) % step)
        places.append((len(out), len(new)))
        out += new
    if not changed:
        return None
    for i, (at, size) in enumerate(places):
        struct.pack_into("<II", out, table + 8 * i, at - (table + 8 * i), size)
    if names:
        if names < end:
            return None if any(at < names < at + size for at, size in rows) else bytes(out)
        out += bytes(-len(out) % 4)
        moved, count = len(out) - names, len(rows)
        strings = list(struct.unpack_from(f"<{count}I", data, names))
        struct.pack_into("<I", out, 28, len(out))
        out += struct.pack(f"<{count}I", *(n + moved if n else 0 for n in strings))
        out += data[names + 4 * count :]
    return bytes(out)
