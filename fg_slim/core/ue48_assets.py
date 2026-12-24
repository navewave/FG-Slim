"""Shrinking textures and materials of UE 4.8 (Street Fighter V), one `.uasset` per file.

Taken over from SFV-Slim, whose results were tested in the game. Anything that does not match
the expected layout exactly raises ValueError and is meant to be left as it is.
"""

from __future__ import annotations

import re
import struct
from typing import List, NamedTuple, Optional, Tuple

from fg_slim.core import bcscale

SM5 = b"Platform=PCD3D_SM5"  # DirectX 11, the only one the game uses
SM4 = b"Platform=PCD3D_SM4"  # DirectX 10
_TAG = b"\xC1\x83\x2A\x9E"
_MIP = struct.Struct("<4iq2i")  # cooked, flags, elements, bytes, offset, width, height
_INLINE_LAST = (1, 0x40, 0x41)  # the flags seen on mips that sit at the end of the file


class _Package(NamedTuple):
    names: List[str]
    export_count: int
    serial_size_at: int
    serial_size: int
    serial_off: int
    bulk_start_at: int
    bulk_start: int

    @property
    def end(self) -> int:
        """Where the first export's data stops."""
        return self.serial_off + self.serial_size


class Mip(NamedTuple):
    flags: int
    size: int
    offset: int  # from the start of the pixel data
    width: int
    height: int


class Texture(NamedTuple):
    package: _Package
    format: str
    skip_at: int
    stripped: int  # how many of the largest sizes are already gone
    count_at: int
    mips: List[Mip]

    @property
    def mips_at(self) -> int:
        return self.count_at + 4

    @property
    def largest(self) -> int:
        return max(self.mips[0].width, self.mips[0].height)


def _i32(d: bytes, pos: int) -> int:
    return struct.unpack_from("<i", d, pos)[0]


def _fstring(d: bytes, pos: int) -> Tuple[str, int]:
    n = _i32(d, pos)
    pos += 4
    if n < 0:
        return d[pos : pos - 2 * n].decode("utf-16-le")[:-1], pos - 2 * n
    return d[pos : pos + n].decode("latin-1")[:-1], pos + n


def _parse_package(d: bytes) -> _Package:
    if d[:4] != _TAG or _i32(d, 4) != -5:
        raise ValueError("not a package of this engine version")
    folder, pos = _fstring(d, 0x1C)
    if folder != "None":
        raise ValueError("unexpected folder name")
    name_count, names_at, export_count, exports_at = struct.unpack_from("<4i", d, pos + 4)
    pos += 60  # to the generations, past imports, depends, references, thumbnails and the GUID
    pos += 4 + 8 * _i32(d, pos)
    _, pos = _fstring(d, pos + 10)  # the engine version it was saved with
    _compression, chunks, _source, extra = struct.unpack_from("<4i", d, pos)
    if chunks:
        raise ValueError("compressed chunks")
    pos += 16
    for _ in range(extra):
        _, pos = _fstring(d, pos)
    if _i32(d, pos):
        raise ValueError("texture allocations")
    bulk_start_at = pos + 8  # past the asset registry offset
    names = []
    pos = names_at
    for _ in range(name_count):
        name, pos = _fstring(d, pos)
        names.append(name)
    serial_size_at = exports_at + 24
    return _Package(
        names,
        export_count,
        serial_size_at,
        *struct.unpack_from("<ii", d, serial_size_at),
        bulk_start_at,
        *struct.unpack_from("<q", d, bulk_start_at),
    )


def parse_package(d: bytes) -> _Package:
    try:
        return _parse_package(d)
    except (struct.error, IndexError, UnicodeDecodeError) as exc:
        raise ValueError("package header is cut off or damaged") from exc


# ---------------------------------------------------------------- textures


def parse_texture(d: bytes) -> Texture:
    """The first 64 KB of the file are enough."""
    p = parse_package(d)
    if "Texture2D" not in p.names or p.export_count != 1:
        raise ValueError("not a single texture")
    if p.end != p.bulk_start:
        raise ValueError("the pixels do not follow the export")
    formats = [n for n in p.names if n.startswith("PF_")]
    if len(formats) != 1:
        raise ValueError("no clear pixel format")
    needle = struct.pack("<i", len(formats[0]) + 1) + formats[0].encode() + b"\0"
    at = d.find(needle, p.serial_off, p.end)
    if at < 0:
        raise ValueError("no pixel format in the export")
    count_at = at + len(needle) + 4
    try:
        stripped, count = struct.unpack_from("<ii", d, count_at - 4)
        if not 0 < count < 16:
            raise ValueError("unexpected number of sizes")
        mips = []
        expected = 0
        for i in range(count):
            cooked, flags, elements, size, offset, w, h = _MIP.unpack_from(d, count_at + 4 + i * _MIP.size)
            if cooked != 1 or elements != size or flags not in _INLINE_LAST or offset != expected:
                raise ValueError("unexpected mip layout")
            mips.append(Mip(flags, size, offset, w, h))
            expected += size
        if _i32(d, at - 16) != count_at + 4 + count * _MIP.size:
            raise ValueError("the skip offset is not where the mips end")
    except struct.error as exc:
        raise ValueError("texture is cut off") from exc
    return Texture(p, formats[0], at - 16, stripped, count_at, mips)


def _droppable(t: Texture, max_dim: int) -> int:
    big = 0
    while big < len(t.mips) - 1 and max(t.mips[big].width, t.mips[big].height) > max_dim:
        big += 1
    return big


def _scalable(t: Texture, max_dim: int) -> bool:
    """Stored in one size only, so it has to be resampled instead."""
    m = t.mips[0]
    return (
        len(t.mips) == 1
        and t.largest > max_dim
        and m.flags == 1
        and bcscale.available()
        and t.format in bcscale.BLOCK_BYTES
        and all(n >= 4 and n & (n - 1) == 0 for n in (m.width, m.height))
    )


def _halvings(m: Mip, max_dim: int) -> int:
    k = 0
    while max(m.width, m.height) >> k > max_dim and min(m.width, m.height) >> k > 4:
        k += 1
    return k


def texture_saving(t: Texture, max_dim: int) -> int:
    """How many bytes of pixels `limit_texture` would remove."""
    if drop := _droppable(t, max_dim):
        return sum(m.size for m in t.mips[:drop])
    if _scalable(t, max_dim):
        size = t.mips[0].size
        return size - (size >> 2 * _halvings(t.mips[0], max_dim))
    return 0


def limit_texture(d: bytes, max_dim: int) -> Optional[bytes]:
    """`d` with no size larger than `max_dim`, or None if there is nothing to do.

    This is how the game's own smaller stage textures are stored: the nominal size stays, and
    the number after the pixel format counts the sizes that are gone.
    """
    t = parse_texture(d)
    p = t.package
    drop = _droppable(t, max_dim)
    if not drop and not _scalable(t, max_dim):
        return None
    if len(d) != p.bulk_start + sum(m.size for m in t.mips) + 4 or d[-4:] != _TAG:
        raise ValueError("unexpected end of file")

    if not drop:
        m = t.mips[0]
        k = _halvings(m, max_dim)
        if not k:
            return None
        pixels = bcscale.shrink(d[p.bulk_start : p.bulk_start + m.size], t.format, m.width, m.height, 1 << k)
        out = bytearray(d[: p.bulk_start]) + pixels + d[p.bulk_start + m.size :]
        _MIP.pack_into(out, t.mips_at, 1, m.flags, len(pixels), len(pixels), 0, m.width >> k, m.height >> k)
        struct.pack_into("<i", out, t.count_at - 4, t.stripped + k)
        return bytes(out)

    gone = t.mips[drop].offset
    cut = drop * _MIP.size
    out = bytearray(d[: t.mips_at])
    for m in t.mips[drop:]:
        out += _MIP.pack(1, m.flags, m.size, m.size, m.offset - gone, m.width, m.height)
    out += d[t.mips_at + len(t.mips) * _MIP.size : p.bulk_start]
    out += d[p.bulk_start + gone :]
    struct.pack_into("<ii", out, t.count_at - 4, t.stripped + drop, len(t.mips) - drop)
    struct.pack_into("<i", out, t.skip_at, _i32(d, t.skip_at) - cut)
    struct.pack_into("<i", out, p.serial_size_at, p.serial_size - cut)
    struct.pack_into("<q", out, p.bulk_start_at, p.bulk_start - cut)
    return bytes(out)


# ---------------------------------------------------------------- materials


def _skip_properties(d: bytes, pos: int, names: List[str]) -> int:
    while True:
        name = names[_i32(d, pos)]
        pos += 8
        if name == "None":
            return pos
        kind, size = names[_i32(d, pos)], _i32(d, pos + 8)
        pos += 16 + size
        if kind in ("StructProperty", "ByteProperty", "ArrayProperty"):
            pos += 8
        elif kind == "BoolProperty":
            pos += 1


def _shader_sets(d: bytes, p: _Package) -> List[Tuple[int, int]]:
    """Places that look like "two sets follow, and this is the first": (count's position, level)."""
    try:
        start = _skip_properties(d, p.serial_off, p.names)
    except (struct.error, IndexError) as exc:
        raise ValueError("properties could not be read") from exc
    # The count, then the first set: cooked, valid, 0, its GUID, quality, feature level.
    found = []
    for m in re.finditer(re.escape(struct.pack("<3i", 2, 1, 1)), d[start : min(p.end, start + 65548)]):
        at = start + m.start()
        if at + 40 <= len(d) and (level := _i32(d, at + 36)) in (2, 3):
            found.append((at, level))
    return found


def may_have_dx10(head: bytes) -> bool:
    """Whether a material seems to hold both shader sets, judged from its first 64 KB."""
    if SM5 not in head and SM4 not in head:
        return False
    try:
        p = parse_package(head)
        return p.export_count == 1 and bool(_shader_sets(head, p))
    except ValueError:
        return False


def strip_dx10(d: bytes) -> Optional[bytes]:
    """`d` without its DirectX 10 shaders, or None if it has none."""
    if SM4 not in d:
        return None
    p = parse_package(d)
    if p.export_count != 1:
        raise ValueError("more than one export")
    if p.bulk_start not in (p.end, 0) or len(d) != p.end + 4:
        raise ValueError("unexpected end of file")
    for count_at, level in _shader_sets(d, p):
        first = count_at + 4
        # The second set starts the same way, but with the other feature level (3 is DirectX 11).
        twin = d[first : first + 32] + struct.pack("<i", 5 - level)
        second = d.find(twin)
        if second > first and d.find(twin, second + 1) < 0:
            break
    else:
        raise ValueError("the two shader sets were not found")
    start, end = (second, p.end) if level == 3 else (first, second)
    gone, kept = d[start:end], d[first:second] if level == 3 else d[second : p.end]
    if SM5 not in kept or SM4 in kept or SM4 not in gone or SM5 in gone:
        raise ValueError("shader sets are not split as expected")
    out = bytearray(d[:start] + d[end:])
    struct.pack_into("<i", out, count_at, 1)
    struct.pack_into("<i", out, p.serial_size_at, p.serial_size - len(gone))
    if p.bulk_start:
        struct.pack_into("<q", out, p.bulk_start_at, p.bulk_start - len(gone))
    if SM4 in out:
        raise ValueError("DirectX 10 shaders were left over")
    return bytes(out)
