"""Dropping the largest mips of UE4 textures whose data sits inside one `.uasset` (UE 4.14, TEKKEN 7)."""

from __future__ import annotations

import re
import struct
from typing import Optional

_TAG = b"\xC1\x83\x2A\x9E"
_INLINE = 0x40
_HEAD = re.compile(rb"(?=(.{16})(PF_\w+)\x00(.{8}))", re.S)


def drop_mips(data: bytes, max_dim: int, min_mips: int = 4) -> Optional[bytes]:
    """`data` without the mips larger than `max_dim`, or None if there is nothing to drop.

    Unreal has a field for this (FirstMip); some of the game's own textures already use it. The
    texture's nominal size stays as it was.
    """
    if data[:4] != _TAG or data[-4:] != _TAG:
        return None
    (header,) = struct.unpack_from("<i", data, 24)
    for m in _HEAD.finditer(data, 0, header + 4096):
        sx, sy, _slices, n = struct.unpack("<4i", m[1])
        first, count = struct.unpack("<ii", m[3])
        if n == len(m[2]) + 1 and 0 < sx <= 16384 and 0 < sy <= 16384 and 0 < count < 16 and 0 <= first < 16:
            break
    else:
        return None

    at = m.start()
    mips_at = at + 16 + n + 8
    pos = mips_at
    mips = []  # (start, end, width, height)
    for _ in range(count):
        _cooked, flags, size, on_disk, offset = struct.unpack_from("<iiiiq", data, pos)
        body = pos + 24
        if not flags & _INLINE or size != on_disk or offset != body:
            return None
        end = body + size + 8
        mips.append((pos, end, *struct.unpack_from("<ii", data, body + size)))
        pos = end
    # What remains is the end of the export's data, and the skip offset points right at it.
    if len(data) - pos != 12 or struct.unpack_from("<i", data, at - 4)[0] != pos:
        return None

    drop = sum(1 for _s, _e, w, h in mips if max(w, h) > max_dim)
    if not drop or count - drop < min_mips:
        return None
    cut = mips[drop][0] - mips_at

    # The header holds the export's size once and the end-of-package position; both shrink.
    head = bytearray(data[:mips_at])
    serial = struct.pack("<ii", len(data) - 4 - header, header)
    if data.count(serial, 0, header) != 1:
        return None
    struct.pack_into("<i", head, data.index(serial, 0, header), len(data) - 4 - header - cut)
    total = struct.pack("<q", len(data) - 4)
    where = data.find(total, 0, header)
    if where < 0 or data.find(total, where + 1, header) >= 0:
        return None
    struct.pack_into("<q", head, where, len(data) - 4 - cut)
    struct.pack_into("<i", head, at - 4, pos - cut)
    struct.pack_into("<ii", head, mips_at - 8, first + drop, count - drop)

    out = bytearray(head)
    for s, e, _w, _h in mips[drop:]:
        part = bytearray(data[s:e])
        struct.pack_into("<q", part, 16, s + 24 - cut)
        out += part
    return bytes(out + data[pos:])


def droppable_bytes(start: bytes, max_dim: int, min_mips: int = 4) -> int:
    """About how much `drop_mips` would remove, judged from the first few KB of the file."""
    for m in _HEAD.finditer(start):
        sx, sy, _slices, n = struct.unpack("<4i", m[1])
        first, count = struct.unpack("<ii", m[3])
        at = m.start() + 16 + n + 8
        if n != len(m[2]) + 1 or not (0 < sx <= 16384 and 0 < sy <= 16384 and 0 < count < 16 and 0 <= first < 16):
            continue
        if at + 24 > len(start):
            return 0
        (size,) = struct.unpack_from("<i", start, at + 8)
        dim, total = max(sx, sy) >> first, 0
        while dim > max_dim and count > min_mips:
            total += size
            size, dim, count = size // 4, dim // 2, count - 1
        return total if dim <= max_dim else 0
    return 0
