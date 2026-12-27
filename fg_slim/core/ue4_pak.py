"""Reading and rewriting UE4 `.pak` archives (index versions 3 to 7), encrypted or not."""

from __future__ import annotations

import hashlib
import heapq
import re
import struct
import time
import zlib
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable, Container, Dict, Iterable, List, NamedTuple, Optional, Tuple

from Crypto.Cipher import AES

from fg_slim.core import gentle, sparse, steps
from fg_slim.core.base import ProgressCb
from fg_slim.core.steam import new_archive

MAGIC = 0x5A6F12E1
BLOCK = 65536
# How fast files go into a new archive, roughly. The first two are for one thread.
_PACKED_PER_SEC = 14e6
_SHRUNK_PER_SEC = 90e6  # textures lose their largest sizes, so little is left to pack
_COPIED_PER_SEC = 400e6
_TAG = b"\xC1\x83\x2A\x9E"
_INLINE = 0x40
_SEPARATE = 0x100
_HEAD = re.compile(rb"(?=(.{16})(PF_\w+)\x00(.{8}))", re.S)


class Entry(NamedTuple):
    path: str
    off: int
    csz: int
    usz: int
    cm: int
    hash: bytes
    blocks: Tuple[Tuple[int, int], ...]  # as stored: from the entry's start since version 5
    flags: int
    cbs: int

    @property
    def header_size(self) -> int:
        return 53 + (4 + 16 * len(self.blocks) if self.cm else 0)

    @property
    def end(self) -> int:
        """Where the stored data stops, block padding included."""
        return self.off + self.header_size + self.body_size

    @property
    def body_size(self) -> int:
        if not self.flags & 1:
            return self.csz
        return sum(_up16(e - s) for s, e in self.blocks) if self.cm else _up16(self.csz)


# The files to write in place of some entries: (path, contents).
Files = List[Tuple[str, bytes]]
# Given a way to read an entry, the files that replace a job's entries, or None to keep them.
Job = Callable[[Callable[[Entry], bytes]], Optional[Files]]


def _up16(n: int) -> int:
    return (n + 15) // 16 * 16


def _read_fstring(buf: bytes, pos: int) -> Tuple[str, int]:
    (n,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if n < 0:
        return buf[pos : pos - 2 * n].decode("utf-16le").rstrip("\x00"), pos - 2 * n
    return buf[pos : pos + n].decode("utf-8").rstrip("\x00"), pos + n


def _fstring(s: str) -> bytes:
    if s.isascii():
        raw = (s + "\x00").encode("ascii")
        return struct.pack("<i", len(raw)) + raw
    raw = (s + "\x00").encode("utf-16le")
    return struct.pack("<i", -(len(raw) // 2)) + raw


class Pak:
    def __init__(self, path: Path, key: bytes):
        self.path = path
        self._key = key
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - 256))
            tail = f.read()
            at = tail.rfind(struct.pack("<I", MAGIC))
            if at < 0:
                raise ValueError(f"UE4 pak magic not found in {path.name}")
            self.version, self.index_offset, size = struct.unpack_from("<IQQ", tail, at + 4)
            digest = tail[at + 24 : at + 44]
            self.encrypted = self.version >= 4 and bool(tail[at - 1])
            self._guid = tail[at - 17 : at - 1] if self.version >= 7 else b""
            f.seek(self.index_offset)
            index = f.read(size)
        if self.encrypted:
            index = self._decrypt(index)
        if hashlib.sha1(index).digest() != digest:
            raise ValueError(f"Index SHA-1 mismatch in {path.name}")
        self.mount, pos = _read_fstring(index, 0)
        (count,) = struct.unpack_from("<i", index, pos)
        pos += 4
        self.entries: List[Entry] = []
        for _ in range(count):
            name, pos = _read_fstring(index, pos)
            off, csz, usz, cm, digest = struct.unpack_from("<QQQI20s", index, pos)
            pos += 48
            blocks: Tuple[Tuple[int, int], ...] = ()
            if cm:
                (n,) = struct.unpack_from("<I", index, pos)
                blocks = tuple(struct.iter_unpack("<QQ", index[pos + 4 : pos + 4 + 16 * n]))
                pos += 4 + 16 * n
            flags, cbs = struct.unpack_from("<BI", index, pos)
            pos += 5
            self.entries.append(Entry(name, off, csz, usz, cm, digest, blocks, flags, cbs))
        self.entries.sort(key=lambda e: e.off)

    def _decrypt(self, data: bytes) -> bytes:
        return AES.new(self._key, AES.MODE_ECB).decrypt(data)

    def _encrypt(self, data: bytes) -> bytes:
        return AES.new(self._key, AES.MODE_ECB).encrypt(data + bytes(-len(data) % 16))

    def read(self, f, e: Entry) -> bytes:
        """The contents of one file in the archive."""
        base = e.off if self.version >= 5 else 0
        out = []
        for s, t in [(s + base, t + base) for s, t in e.blocks] if e.cm else [(e.off + 53, e.off + 53 + e.csz)]:
            f.seek(s)
            raw = f.read(_up16(t - s) if e.flags & 1 else t - s)
            if e.flags & 1:
                raw = self._decrypt(raw)[: t - s]
            out.append(zlib.decompress(raw) if e.cm else raw)
        data = b"".join(out)
        if len(data) != e.usz:
            raise ValueError(f"{e.path} has the wrong size")
        return data

    def read_start(self, f, e: Entry) -> bytes:
        """The first 64 KB of a file, or its first block if it is compressed."""
        if e.cm:
            base = e.off if self.version >= 5 else 0
            s, t = (n + base for n in e.blocks[0])
        else:
            s = e.off + e.header_size
            t = s + min(e.csz, BLOCK)
        f.seek(s)
        raw = f.read(_up16(t - s) if e.flags & 1 else t - s)
        if e.flags & 1:
            raw = self._decrypt(raw)[: t - s]
        return zlib.decompress(raw) if e.cm else raw

    def _pack(self, path: str, data: bytes, encrypt: bool) -> Tuple[Entry, bytes]:
        """An entry at offset 0 (blocks counted from there) and its stored bytes."""
        flags = int(encrypt)
        parts = [zlib.compress(data[i : i + BLOCK], 9) for i in range(0, len(data), BLOCK)]
        if sum(map(len, parts)) < len(data) * 0.97:
            pos = 57 + 16 * len(parts)
            blocks = []
            for n, p in enumerate(parts):
                blocks.append((pos, pos + len(p)))
                parts[n] = self._encrypt(p) if encrypt else p
                pos += len(parts[n])
            body = b"".join(parts)
            # The oldest archives (Street Fighter V) count the encryption's padding as well.
            csz = len(body) if self.version < 4 else sum(t - s for s, t in blocks)
            cbs = min(len(data), BLOCK)
            return Entry(path, 0, csz, len(data), 1, hashlib.sha1(body).digest(), tuple(blocks), flags, cbs), body
        body = self._encrypt(data) if encrypt else data
        # The checksum covers what is stored, padding left out.
        digest = hashlib.sha1(body[: len(data)]).digest()
        return Entry(path, 0, len(data), len(data), 0, digest, (), flags, 0), body

    def _record(self, e: Entry, offset: int) -> bytes:
        out = struct.pack("<QQQI20s", offset, e.csz, e.usz, e.cm, e.hash)
        if e.cm:
            out += struct.pack("<I", len(e.blocks)) + b"".join(struct.pack("<QQ", *b) for b in e.blocks)
        return out + struct.pack("<BI", e.flags, e.cbs)

    def _moved(self, e: Entry, offset: int) -> Entry:
        shift = offset - e.off if self.version < 5 else 0
        return e._replace(off=offset, blocks=tuple((s + shift, t + shift) for s, t in e.blocks))

    def rewrite(
        self,
        tmp: Path,
        jobs: Dict[str, Tuple[List[Entry], Job]],
        dropped: Iterable[str] = (),
        progress_cb: ProgressCb = None,
        quick: Iterable[str] = (),
    ) -> int:
        """Write a copy to `tmp` with the jobs' entries replaced and `dropped` paths left out.

        `jobs` maps the path of a job's first entry to its entries and what makes the new files.
        Everything else is copied as stored. Files stored more than once are written once, with
        every copy's index entry pointing there. `quick` are jobs that leave little to pack, which
        only matters for the progress. Returns how many jobs changed something.
        """
        gone = set(dropped)
        covered = {e.path for es, _ in jobs.values() for e in es}
        first = {min(es, key=lambda e: e.off).path: (es, job) for es, job in jobs.values()}
        index: List[Entry] = []
        changed = 0
        written: Dict[tuple, int] = {}

        def work(es: List[Entry], job: Job):
            with open(self.path, "rb") as f:
                new = job(lambda e: self.read(f, e))
            if new is None:
                return None
            return [self._pack(p, d, bool(es[0].flags & 1)) for p, d in new]

        with new_archive(tmp, self.path) as dst, open(self.path, "rb") as src, ThreadPoolExecutor(
            gentle.workers()
        ) as pool:
            sparse.set_sparse(dst)

            def place(e: Entry, body: Optional[bytes]) -> None:
                same = (e.hash, e.csz, e.usz, e.cm, e.flags, e.cbs)
                at = written.setdefault(same, dst.tell()) if e.usz else dst.tell()
                new = self._moved(e, at)
                index.append(new)
                if at != dst.tell():
                    return
                dst.write(self._record(new, 0))
                if body is None:
                    src.seek(e.off + e.header_size)
                    sparse.copy_keeping_holes(src, dst, e.body_size)
                else:
                    dst.write(body)

            order = [e for e in self.entries if e.path in first or (e.path not in covered and e.path not in gone)]
            todo = iter([first[e.path] for e in order if e.path in first])
            when = _schedule(order, first, set(quick))
            waiting: deque = deque()

            def refill() -> None:
                while len(waiting) < 64:
                    nxt = next(todo, None)
                    if nxt is None:
                        return
                    waiting.append(pool.submit(work, *nxt))

            def report(i: int, at: float) -> None:
                if progress_cb:
                    steps.worked(at / (when[-1] or 1.0))
                    progress_cb(i + 1, len(order), order[i].path.rsplit("/", 1)[-1])

            def result(job: Future, i: int):
                """Waits for a job, and goes on reporting while a large file takes its time."""
                began = time.monotonic()
                start = when[i - 1] if i else 0.0
                while wait([job], timeout=1).not_done:
                    report(i, start + min(time.monotonic() - began, (when[i] - start) * 0.95))
                return job.result()

            for i, e in enumerate(order):
                if e.path in first:
                    refill()
                    made = result(waiting.popleft(), i)
                    if made is None:
                        for old in first[e.path][0]:
                            place(old, None)
                    else:
                        changed += 1
                        for new, body in made:
                            place(new, body)
                else:
                    place(e, None)
                if i % 50 == 0 or i == len(order) - 1:
                    report(i, when[i])

            raw = _fstring(self.mount) + struct.pack("<i", len(index))
            raw += b"".join(_fstring(e.path) + self._record(e, e.off) for e in index)
            if self.encrypted:
                raw += bytes(-len(raw) % 16)
            at = dst.tell()
            dst.write(self._encrypt(raw) if self.encrypted else raw)
            dst.write(self._guid if self.version >= 7 else b"")
            if self.version >= 4:
                dst.write(bytes([self.encrypted]))
            dst.write(struct.pack("<IIQQ20s", MAGIC, self.version, at, len(raw), hashlib.sha1(raw).digest()))
        return changed


def _schedule(
    order: List[Entry], first: Dict[str, Tuple[List[Entry], Job]], quick: Container[str]
) -> List[float]:
    """Roughly after how many seconds each file is in the new archive.

    Files go in one by one, while several threads work ahead on the ones that change. So many
    small ones go fast, but a single huge one holds up everything after it.
    """
    free = [0.0] * gentle.workers()
    out: List[float] = []
    now = 0.0
    for e in order:
        if e.path in first:
            files = first[e.path][0]
            size = sum(x.usz for x in files)
            # Several files together are a texture, which gets smaller first.
            fast = len(files) > 1 or e.path in quick
            done = heapq.heappop(free) + size / (_SHRUNK_PER_SEC if fast else _PACKED_PER_SEC)
            heapq.heappush(free, done)
            now = max(now + size / _COPIED_PER_SEC, done)
        else:
            now += 20e-6 + e.csz / _COPIED_PER_SEC
        out.append(now)
    return out


class Texture(NamedTuple):
    """Where a texture's mips sit in its `.uexp`."""

    start: int  # of the size fields in front of the format name
    format: str
    mips_at: int
    first: int
    mips: List[Tuple[int, int, int, int, int]]  # start, flags, bytes, width, height
    end: int


def parse_texture(uexp: bytes, wide: bool) -> Optional[Texture]:
    """`wide` is the newer layout: 64-bit skip offset, and a depth after each mip's size."""
    trailer = 12 if wide else 8
    for m in _HEAD.finditer(uexp, 0, 65536):
        sx, sy, _packed, n = struct.unpack("<4i", m[1])
        first, count = struct.unpack("<ii", m[3])
        if n == len(m[2]) + 1 and 0 < sx <= 16384 and 0 < sy <= 16384 and 0 < count < 16 and first == 0:
            break
    else:
        return None
    pos = mips_at = m.start() + 16 + n + 8
    mips = []
    for _ in range(count):
        if pos + 24 > len(uexp):
            return None
        _cooked, flags, _n, size = struct.unpack_from("<iiii", uexp, pos)
        end = pos + 24 + (size if flags & _INLINE else 0)
        if size < 0 or end + trailer > len(uexp):
            return None
        mips.append((pos, flags, size, *struct.unpack_from("<ii", uexp, end)))
        pos = end + trailer
    if len(uexp) - pos != 12 or uexp[-4:] != _TAG:
        return None
    return Texture(m.start(), m[2].decode(), mips_at, first, mips, pos)


def drop_mips(
    uasset: bytes, uexp: bytes, ubulk: bytes, max_dim: int, wide: bool, min_mips: int = 5
) -> Optional[Tuple[bytes, bytes, bytes]]:
    """The texture's three files without the mips larger than `max_dim`, or None to leave it.

    An empty third file means the texture no longer needs a `.ubulk`.
    """
    t = parse_texture(uexp, wide)
    if t is None:
        return None
    drop = sum(1 for m in t.mips if max(m[3], m[4]) > max_dim)
    if not drop or len(t.mips) - drop < min_mips:
        return None
    separate = [m[2] for m in t.mips if m[1] & _SEPARATE]
    if sum(separate) != len(ubulk):
        return None
    cut_bulk = sum(m[2] for m in t.mips[:drop] if m[1] & _SEPARATE)

    skip_at = t.start - (8 if wide else 4)
    skip = "<q" if wide else "<i"
    if struct.unpack_from(skip, uexp, skip_at)[0] != len(uasset) + t.end:
        return None
    serial = struct.pack("<qq", len(uexp) - 4, len(uasset))
    total = struct.pack("<q", len(uasset) + len(uexp) - 4)
    serial_at, total_at = uasset.rfind(serial), uasset.find(total, 0, 400)
    if serial_at < 0 or total_at < 0 or uasset.count(serial) != 1:
        return None

    kept = t.mips[drop:]
    cut = kept[0][0] - t.mips_at
    size = len(uexp) - cut
    head = bytearray(uexp[: t.mips_at])
    struct.pack_into(skip, head, skip_at, len(uasset) + t.end - cut)
    struct.pack_into("<ii", head, t.start, kept[0][3], kept[0][4])
    struct.pack_into("<i", head, t.mips_at - 4, len(kept))
    body = bytearray(uexp[kept[0][0] :])
    bulk_at = 0
    for start, flags, length, _w, _h in kept:
        at = start - kept[0][0]
        if flags & _SEPARATE:
            # Counted from the end of the .uexp's contents.
            struct.pack_into("<q", body, at + 16, bulk_at - (len(uasset) + size - 4))
            bulk_at += length
        elif flags & _INLINE:
            struct.pack_into("<q", body, at + 16, len(uasset) + t.mips_at + at + 24)
        else:
            return None
    new_asset = bytearray(uasset)
    struct.pack_into("<q", new_asset, serial_at, size - 4)
    struct.pack_into("<q", new_asset, total_at, len(uasset) + size - 4)
    return bytes(new_asset), bytes(head + body), ubulk[cut_bulk:]
