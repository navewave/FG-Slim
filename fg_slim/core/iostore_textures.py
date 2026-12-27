"""Dropping the largest sizes of UE5 textures inside IoStore containers, in place.

A cooked texture holds the same picture at many sizes (mips), largest first. Removing the
first ones only needs its small header changed; no picture is re-encoded.
"""

from __future__ import annotations

import bisect
import os
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from fg_slim.core import gentle, sparse
from fg_slim.core.iostore import Container
from fg_slim.core.pak_io import OodleCodec

_INLINE = 0x40
_SEPARATE = 0x100
_EXPORT = 1
_BULK = 2


def available() -> bool:
    """Whether packed textures can be read on this PC."""
    return OodleCodec().available


def drop_mips(d: bytes, drop: int, min_dim: int) -> Optional[Tuple[bytes, int]]:
    """Remove up to `drop` of the largest sizes, never going below `min_dim` pixels.

    Returns the new package and how many bytes at the start of its .ubulk are now unused,
    or None if this is not a plain 2D texture or is small already.
    """
    if len(d) < 200:
        return None
    versioned, header = struct.unpack_from("<II", d, 0)
    export_at, bundles_at = struct.unpack_from("<II", d, 32)
    if versioned or bundles_at - export_at != 72 or header >= len(d):
        return None  # more than one object in the package
    if struct.unpack_from("<Q", d, export_at + 8)[0] != len(d) - header:
        return None
    names, name_bytes = struct.unpack_from("<II", d, 44)
    map_at = 44 + 8 + 8 + names * 10 + name_bytes
    map_size, = struct.unpack_from("<q", d, map_at)
    map_at += 8
    if map_size <= 0 or map_size % 32 or map_at + map_size > header:
        return None
    count = map_size // 32

    fmt = d.find(b"PF_", header)
    if fmt < header + 40 or d.find(b"PF_", fmt + 3, fmt + 64) != -1:
        return None
    skip_at = fmt - 40
    skip, = struct.unpack_from("<q", d, skip_at)
    sx, sy, packed, fmt_len = struct.unpack_from("<4i", d, fmt - 16)
    if skip_at + skip != len(d) - 8 or packed != 1 or not 4 <= fmt_len <= 32:
        return None
    p = fmt + fmt_len
    first, num = struct.unpack_from("<ii", d, p)
    if not 0 <= first < 16 or not 2 <= num <= count:
        return None
    gone = count - num  # sizes removed by an earlier run; the rest kept their numbers
    mips_at = p = p + 8
    mips: List[Tuple[int, int, int, int]] = []  # position, flags, width, height
    for i in range(num):
        index, = struct.unpack_from("<i", d, p)
        off, _dup, size, flags = struct.unpack_from("<qqqI", d, map_at + (gone + i) * 32)
        if index != gone + i:
            return None
        q = p + 4
        if flags & _INLINE:
            if off != q - header:
                return None
            q += size
        elif not flags & _SEPARATE:
            return None
        w, h, z = struct.unpack_from("<iii", d, q)
        if z != 1 or w != max(1, sx >> first + i) or h != max(1, sy >> first + i):
            return None
        mips.append((p, flags, w, h))
        p = q + 12

    k = 0
    while k < drop and k + 1 < num and max(mips[k + 1][2:]) >= min_dim:
        k += 1
    if k == 0:
        return None
    cut = mips[k][0] - mips_at
    out = bytearray(d[:mips_at] + d[mips[k][0] :])
    struct.pack_into("<q", out, export_at + 8, len(out) - header)
    struct.pack_into("<q", out, skip_at, skip - cut)
    # The full size stays in the header and "first mip" says how many sizes are left out: the
    # game's own files do the same.
    struct.pack_into("<ii", out, mips_at - 8, first + k, num - k)

    # The list of picture data keeps its length; the unused entries repeat the new largest one.
    # The sizes that stay keep their numbers.
    for i in range(k, num):
        if mips[i][1] & _INLINE:
            at = map_at + (gone + i) * 32
            struct.pack_into("<q", out, at, struct.unpack_from("<q", d, at)[0] - cut)
    top_at = map_at + (gone + k) * 32
    out[map_at:top_at] = bytes(out[top_at : top_at + 32]) * (gone + k)

    freed = 0
    if mips[0][1] & _SEPARATE:
        if mips[k][1] & _SEPARATE:
            freed, = struct.unpack_from("<q", d, top_at)
        else:
            freed = 1 << 62
    return bytes(out), freed


@dataclass
class _Job:
    chunk: int
    bulk: Optional[int]


def _span(c: Container, i: int) -> Optional[Tuple[int, int]]:
    """Where a chunk lies in the .ucas, if its blocks follow each other."""
    blocks = [c.blocks[b] for b in c.chunk_blocks(i)]
    if not blocks or any(a[0] + a[1] > b[0] for a, b in zip(blocks, blocks[1:])):
        return None
    return blocks[0][0], blocks[-1][0] + (blocks[-1][1] + 15) // 16 * 16


def read_chunk(c: Container, i: int, raw: bytes, base: int, oodle: OodleCodec) -> bytes:
    out = bytearray()
    for b in c.chunk_blocks(i):
        off, packed, size, method = c.blocks[b]
        part = raw[off - base : off - base + packed]
        if c.methods[method] == "None":
            out += part[:size]
        elif c.methods[method] == "Oodle":
            out += oodle.decompress(bytes(part), size)
        elif c.methods[method] == "Zlib":
            out += zlib.decompress(part)
        else:
            raise ValueError(f"Unknown compression in {c.utoc.name}")
    return bytes(out[: c.chunks[i][1]])


def find(c: Container, names: Dict[int, str], wanted: Callable[[str], bool],
         skip: Set[int], shared: Set[bytes]) -> List[_Job]:
    """Texture packages of `c` to look at. `shared` ids exist in other live containers too."""
    by_id = {x: i for i, x in enumerate(c.ids)}
    out = []
    for i, name in names.items():
        x = c.ids[i]
        if (x[11] != _EXPORT or i in skip or x in shared
                or not name.rsplit("/", 1)[-1].startswith("T_") or not wanted(name)):
            continue
        bulk_id = x[:11] + bytes([_BULK])
        if bulk_id in shared:
            continue
        out.append(_Job(i, by_id.get(bulk_id)))
    return out


def shrink(c: Container, jobs: List[_Job], drop: int, min_dim: int,
           ranges_backup: Optional[Path], progress=None) -> Tuple[int, int]:
    """Drop mips of the given textures. Returns (textures changed, bytes freed).

    The caller backs up the .utoc, which is rewritten at the end.
    """
    oodle = OodleCodec()
    if not oodle.available:
        raise RuntimeError("A file in FG-Slim's tools folder is missing, so textures can't be repacked.")
    owners: Dict[int, int] = {}
    for i in range(c.count):
        for b in c.chunk_blocks(i):
            owners[b] = owners.get(b, 0) + 1
    by_offset = sorted(c.blocks[b][0] for b in owners)
    def alone(i: int, span: Tuple[int, int]) -> bool:
        mine = c.chunk_blocks(i)
        inside = bisect.bisect_left(by_offset, span[1]) - bisect.bisect_left(by_offset, span[0])
        return inside == len(mine) and all(owners[b] == 1 for b in mine)

    # First decide, without writing anything.
    def look(job: _Job):
        span = _span(c, job.chunk)
        if span is None or not alone(job.chunk, span):
            return None
        if job.bulk is None and c.chunks[job.chunk][1] < 100_000:
            return None  # nothing worth removing
        with open(c.ucas, "rb") as f:
            f.seek(span[0])
            raw = f.read(span[1] - span[0])
        new = drop_mips(read_chunk(c, job.chunk, raw, span[0], oodle), drop, min_dim)
        if new is None or (new[1] and job.bulk is None):
            return None
        freed: List[sparse.Range] = []
        if new[1]:
            start, length = c.chunks[job.bulk]
            for b in c.chunk_blocks(job.bulk):
                if min((b + 1) * c.block_size - start, length) <= new[1] and owners[b] == 1:
                    o, s, _, _ = c.blocks[b]
                    freed.append((o, o + (s + 15) // 16 * 16))
        return job.chunk, span, freed

    plan = []
    with ThreadPoolExecutor(gentle.workers(8)) as pool:
        for n, found in enumerate(pool.map(look, jobs)):
            if progress and n % 200 == 0:
                progress(n, len(jobs), "Looking at textures")
            if found:
                plan.append(found)
    if not plan:
        return 0, 0
    plan.sort(key=lambda x: x[1])

    entries: Dict[int, List[Tuple[int, int, int, bool]]] = {}
    lengths: Dict[int, int] = {}

    def make(n: int, raw: bytes):
        i, (base, end), _ = plan[n]
        new = drop_mips(read_chunk(c, i, raw, base, oodle), drop, min_dim)
        assert new is not None
        # A small header has to fit where the old one was, so pack harder if it doesn't.
        for level in (6, 9):
            out, table = pack(new[0], base, level)
            if len(out) <= end - base:
                entries[i], lengths[i] = table, len(new[0])
                return out, b""
        return None

    def pack(data: bytes, base: int, level: int):
        out, table = bytearray(), []
        for at in range(0, len(data), c.block_size):
            part = data[at : at + c.block_size]
            packed, method = oodle.compress(part, level=level), True
            if len(packed) >= len(part):
                packed, method = part, False
            elif zlib.decompress(packed) != part:
                raise RuntimeError("Repacking a texture went wrong; nothing was changed in it.")
            table.append((base + len(out), len(packed), len(part), method))
            out += packed + bytes(-len(packed) % 16)
        return bytes(out), table

    from fg_slim.core.steam import file_size_on_disk

    before = file_size_on_disk(c.ucas)
    changed = sparse.overwrite(
        c.ucas, [s for _, s, _ in plan], make, ranges_backup,
        (lambda n: progress(n, len(plan), "Shrinking textures")) if progress else None,
    )

    table = bytearray(c.utoc.read_bytes())
    bulk: List[sparse.Range] = []
    known = c.methods
    packer = known.index(oodle.method) if oodle.method in known else len(known)
    for i, _, freed in plan:
        if i not in entries:
            continue
        bulk += freed
        p = c.lengths_at + i * 10 + 5
        table[p : p + 5] = lengths[i].to_bytes(5, "big")
        for b, (off, packed, size, method) in zip(c.chunk_blocks(i), entries[i]):
            p = c.blocks_at + b * 12
            table[p : p + 12] = (
                off.to_bytes(5, "little") + packed.to_bytes(3, "little")
                + size.to_bytes(3, "little") + bytes([packer if method else 0])
            )
    c.with_method(table, oodle.method)
    tmp = c.utoc.with_name(c.utoc.name + ".tmp")
    tmp.write_bytes(table)
    os.replace(tmp, c.utoc)
    # Only now is the separate picture data unused.
    merged = [r for r in (sparse.aligned(*x) for x in sparse.merge_ranges(bulk)) if r[1] > r[0]]
    sparse.punch(c.ucas, merged, ranges_backup)
    return changed, before - file_size_on_disk(c.ucas)
