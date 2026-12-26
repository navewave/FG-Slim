"""Reading UE5 IoStore containers (.utoc + .ucas) and finding the parts nothing uses."""

from __future__ import annotations

import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Set, Tuple

from fg_slim.core import gentle, sparse
from fg_slim.core.sparse import Range

_MAGIC = b"-==--==--==--==-"
_FLAG_ENCRYPTED = 2
_FLAG_SIGNED = 4
_NONE = 0xFFFFFFFF
CONTAINER_HEADER = 6  # chunk type; every container has its own


class Container:
    """The table of contents of one container. Raises ValueError if it can't be used safely.

    With `layout_only`, encrypted and signed containers are accepted too: where their blocks
    lie is still readable, which is all `padding` needs. Their contents must not be changed.
    """

    def __init__(self, utoc: Path, layout_only: bool = False):
        self.utoc = utoc
        self.ucas = utoc.with_suffix(".ucas")
        b = utoc.read_bytes()
        if b[:16] != _MAGIC:
            raise ValueError(f"{utoc.name} is not an IoStore table.")
        (hdr, self.count, self.block_count, block_entry, methods, method_len,
         self.block_size, dir_size, partitions) = struct.unpack_from("<9I", b, 20)
        flags = b[80]
        seeds, = struct.unpack_from("<I", b, 84)
        no_hash, = struct.unpack_from("<I", b, 96)
        protected = flags & (_FLAG_ENCRYPTED | _FLAG_SIGNED)
        if (protected and not layout_only) or partitions > 1 or block_entry != 12:
            raise ValueError(f"{utoc.name} uses an unsupported layout.")
        self.ids_at = hdr
        self.lengths_at = hdr + self.count * 12
        self.blocks_at = self.lengths_at + self.count * 10 + (seeds + no_hash) * 4
        methods_at = self.blocks_at + self.block_count * 12
        self.methods = ["None"] + [
            b[methods_at + i * method_len : methods_at + (i + 1) * method_len].rstrip(b"\0").decode()
            for i in range(methods)
        ]
        self.method_len = method_len
        self.names_end = methods_at + methods * method_len
        self._dir = b"" if protected else b[methods_at + methods * method_len :][:dir_size]
        self.ids = [b[hdr + i * 12 : hdr + i * 12 + 12] for i in range(self.count)]
        # (offset, length) of each chunk in the unpacked data
        self.chunks: List[Tuple[int, int]] = []
        for i in range(self.count):
            p = self.lengths_at + i * 10
            self.chunks.append(
                (int.from_bytes(b[p : p + 5], "big"), int.from_bytes(b[p + 5 : p + 10], "big"))
            )
        # (offset, packed size, unpacked size, method) of each block in the .ucas
        self.blocks: List[Tuple[int, int, int, int]] = []
        for i in range(self.block_count):
            p = self.blocks_at + i * 12
            self.blocks.append((
                int.from_bytes(b[p : p + 5], "little"),
                int.from_bytes(b[p + 5 : p + 8], "little"),
                int.from_bytes(b[p + 8 : p + 11], "little"),
                b[p + 11],
            ))
        size = self.ucas.stat().st_size
        if any(o + s > size for o, s, _, _ in self.blocks):
            raise ValueError(f"{self.ucas.name} does not match its table.")

    def with_method(self, table: bytearray, name: str) -> int:
        """The number of a compression method, which is added to `table` if it isn't there yet.

        Adding one moves what follows, so this comes after every other change to `table`.
        """
        if name not in self.methods:
            count = len(self.methods) - 1
            table[self.names_end : self.names_end] = name.encode().ljust(self.method_len, b"\0")
            struct.pack_into("<I", table, 36, count + 1)
            self.methods.append(name)
        return self.methods.index(name)

    @property
    def is_patch(self) -> bool:
        return self.utoc.stem.endswith("_P")

    def chunk_blocks(self, i: int) -> range:
        off, length = self.chunks[i]
        return range(off // self.block_size, (off + length + self.block_size - 1) // self.block_size)

    def names(self) -> Dict[int, str]:
        """Chunk number -> file path, for the chunks that are files."""
        d, pos = self._dir, 0
        if not d:
            return {}

        def text() -> str:
            nonlocal pos
            n, = struct.unpack_from("<i", d, pos)
            pos += 4
            if n >= 0:
                raw, pos = d[pos : pos + n], pos + n
                return raw.rstrip(b"\0").decode("latin-1")
            raw, pos = d[pos : pos - 2 * n], pos - 2 * n
            return raw.decode("utf-16le").rstrip("\0")

        def table(width: int) -> List[Tuple[int, ...]]:
            nonlocal pos
            n, = struct.unpack_from("<I", d, pos)
            raw = d[pos + 4 : pos + 4 + n * width * 4]
            pos += 4 + len(raw)
            return list(struct.iter_unpack(f"<{width}I", raw))

        root = text().replace("../../../", "")
        dirs, files = table(4), table(3)
        n, = struct.unpack_from("<I", d, pos)
        pos += 4
        strings = [text() for _ in range(n)]
        out: Dict[int, str] = {}
        todo = [(0, root)] if dirs else []
        while todo:
            i, parent = todo.pop()
            name, child, sibling, f = dirs[i]
            here = parent + (strings[name] + "/" if name != _NONE else "")
            if sibling != _NONE:
                todo.append((sibling, parent))
            if child != _NONE:
                todo.append((child, here))
            while f != _NONE:
                fname, nxt, chunk = files[f]
                out[chunk] = here + strings[fname]
                f = nxt
        return out


def open_all(paks: Path, layout_only: bool = False) -> List[Container]:
    """Every container that can be handled; others are left out and stay untouched."""
    out = []
    for utoc in sorted(paks.glob("*.utoc")):
        try:
            out.append(Container(utoc, layout_only))
        except (ValueError, OSError, struct.error):
            continue
    return out


def _gaps(used: List[Range], size: int) -> List[Range]:
    """The 64 KB-aligned stretches of the file that are outside `used`."""
    out: List[Range] = []
    pos = 0
    for s, e in sparse.merge_ranges(used) + [(size, size)]:
        a, z = sparse.aligned(pos, s)
        if z > a:
            out.append((a, z))
        pos = max(pos, e)
    return out


def padding(c: Container) -> List[Range]:
    """Stretches that no block of the table points to."""
    return _gaps([(o, o + s) for o, s, _, _ in c.blocks], c.ucas.stat().st_size)


def replaced_chunks(containers: List[Container]) -> Dict[Path, Set[int]]:
    """Chunks of base containers that a `_P` patch container also has.

    Unreal always prefers the patch, so the base copy is never read. Two patches with the
    same chunk are left alone, because which of them wins is not certain.
    """
    patched = {
        x for c in containers if c.is_patch for x in c.ids if x[11] != CONTAINER_HEADER
    }
    return {
        c.ucas: {i for i, x in enumerate(c.ids) if x in patched}
        for c in containers if not c.is_patch
    }


def replaced(c: Container, dead: Set[int]) -> List[Range]:
    """Stretches used only by the `dead` chunks (and the padding around them)."""
    if not dead:
        return []
    live: Set[int] = set()
    for i in range(c.count):
        if i not in dead:
            live.update(c.chunk_blocks(i))
    gone = {b for i in dead for b in c.chunk_blocks(i)} - live
    used = [(o, o + s) for n, (o, s, _, _) in enumerate(c.blocks) if n not in gone]
    out: List[Range] = []
    pads = padding(c)
    i = 0
    for s, e in _gaps(used, c.ucas.stat().st_size):  # minus the plain padding
        while i < len(pads) and pads[i][1] <= s:
            i += 1
        j = i
        while j < len(pads) and pads[j][0] < e:
            if pads[j][0] > s:
                out.append((s, pads[j][0]))
            s = max(s, pads[j][1])
            j += 1
        if e > s:
            out.append((s, e))
    return out


def only_zeros(path: Path, ranges: List[Range]) -> List[Range]:
    """The ranges that really hold nothing but zeros, read in full."""
    step = 1 << 20
    empty = bytes(step)

    def check(part: List[Range]) -> List[Range]:
        good = []
        with open(path, "rb") as f:
            for s, e in part:
                f.seek(s)
                left, ok = e - s, True
                while left and ok:
                    d = f.read(min(step, left))
                    ok = bool(d) and d == (empty if len(d) == step else empty[: len(d)])
                    left -= len(d)
                if ok:
                    good.append((s, e))
        return good

    parts = [ranges[i : i + 200] for i in range(0, len(ranges), 200)]
    with ThreadPoolExecutor(gentle.workers(6)) as pool:
        return [r for good in pool.map(check, parts) for r in good]
