"""Freeing parts of a large archive in place (sparse files), with undo.

The archive keeps its size and layout; the freed parts read back as zeros and use no space.
"""

from __future__ import annotations

import ctypes
import errno
import os
import re
import shutil
import struct
import sys
import time
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
from typing import BinaryIO, Iterator, List, Optional, Tuple

from fg_slim.core.base import BACKUP_DIR, ProgressCb

Range = Tuple[int, int]

ALIGN = 65536
_CHUNK = 4 * 1024 * 1024
_FSCTL_SET_SPARSE = 0x000900C4
_FSCTL_SET_ZERO_DATA = 0x000980C8
_FSCTL_QUERY_ALLOCATED_RANGES = 0x000940CF
_ERROR_MORE_DATA = 234
_ERROR_NOT_SAME_DEVICE = 17
_KEEP_SIZE_PUNCH_HOLE = 1 | 2  # for fallocate
_BACKUP_NAME = re.compile(r"^(?P<target>.+?\.(?:pak|bin|ucas))(?:\.\w+)?\.ranges(?P<n>\d*)$")


def backup_target(name: str) -> Optional[str]:
    """The archive that a `*.ranges` backup belongs to, or None for other files."""
    m = _BACKUP_NAME.match(name)
    return m["target"] if m else None


class _Watch:
    """Counts the bytes put back, for reporting how far a restore is."""

    def __init__(self, total: int, report: ProgressCb) -> None:
        self.total, self.report = total, report
        self.done, self.last = 0, 0.0

    def add(self, n: int, name: str) -> None:
        self.done = min(self.done + n, self.total)
        now = time.monotonic()
        if now - self.last >= 0.2 or self.done == self.total:
            self.last = now
            text = f"{self.done / 1e9:.1f} of {self.total / 1e9:.1f} GB put back. Now: {name}"
            self.report(self.done, self.total, text)


_watch: Optional[_Watch] = None


@contextmanager
def watched(total: int, report: ProgressCb) -> Iterator[None]:
    """Reports every byte that move_file() and restore_tree() handle in the meantime."""
    global _watch
    _watch = _Watch(total, report) if report and total > 0 else None
    try:
        yield
    finally:
        _watch = None


def _copy(src: Path, dst: Path) -> None:
    if _watch is None:
        shutil.copy2(src, dst)
        return
    with open(src, "rb") as a, open(dst, "wb") as b:
        while chunk := a.read(_CHUNK):
            b.write(chunk)
            _watch.add(len(chunk), src.name)
    shutil.copystat(src, dst)


def move_file(src: Path, dst: Path) -> None:
    """Move a file, also to another drive (the backup folder may be a link to one).

    `dst` only appears once it is complete, and `src` is only removed after that.
    """
    try:
        size = src.stat().st_size if _watch else 0
        os.replace(src, dst)
        if _watch:
            _watch.add(size, dst.name)
        return
    except OSError as exc:
        if getattr(exc, "winerror", None) != _ERROR_NOT_SAME_DEVICE and exc.errno != errno.EXDEV:
            raise
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        _copy(src, tmp)
        if tmp.stat().st_size != src.stat().st_size:
            raise OSError(f"Copying {src.name} did not finish.")
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    src.unlink()


def merge_ranges(ranges: List[Range]) -> List[Range]:
    merged: List[List[int]] = []
    for s, e in sorted(r for r in ranges if r[1] > r[0]):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def aligned(start: int, end: int) -> Range:
    """The part of start..end that can be freed (may be empty)."""
    return (start + ALIGN - 1) // ALIGN * ALIGN, end // ALIGN * ALIGN


def _ioctl(f: BinaryIO, code: int, data: bytes = b"", out_size: int = 0) -> Tuple[bytes, bool]:
    """Returns the output and whether there is more of it."""
    if sys.platform != "win32":
        raise RuntimeError("This only works on Windows.")
    import msvcrt

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    out = ctypes.create_string_buffer(out_size) if out_size else None
    ret = wintypes.DWORD(0)
    ok = k.DeviceIoControl(
        msvcrt.get_osfhandle(f.fileno()), code, data or None, len(data), out, out_size,
        ctypes.byref(ret), None,
    )
    more = not ok and ctypes.get_last_error() == _ERROR_MORE_DATA
    if not ok and not more:
        raise ctypes.WinError(ctypes.get_last_error())
    return (out.raw[: ret.value] if out else b""), more


def _free(f: BinaryIO, start: int, end: int) -> None:
    """Gives this part back to the drive. It reads as zeros from then on."""
    if start >= end:
        return
    if sys.platform == "win32":
        _ioctl(f, _FSCTL_SET_ZERO_DATA, struct.pack("<qq", start, end))
        return
    f.flush()
    fallocate = ctypes.CDLL(None, use_errno=True).fallocate
    fallocate.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int64, ctypes.c_int64]
    while fallocate(f.fileno(), _KEEP_SIZE_PUNCH_HOLE, start, end - start):
        code = ctypes.get_errno()
        if code == errno.EOPNOTSUPP:
            raise RuntimeError("The drive this game is on can't free parts of a file. Move the game to another drive.")
        if code != errno.EINTR:
            raise OSError(code, os.strerror(code))


def allocated_ranges(path: Path) -> List[Range]:
    """The parts of a file that take up disk space."""
    size = path.stat().st_size
    found: List[Range] = []
    pos = 0
    with open(path, "rb") as f:
        while sys.platform != "win32" and pos < size:
            try:
                start = os.lseek(f.fileno(), pos, os.SEEK_DATA)
            except OSError as exc:
                if exc.errno != errno.ENXIO:  # nothing but freed parts from here on
                    raise
                return found
            pos = os.lseek(f.fileno(), start, os.SEEK_HOLE)
            found.append((start, pos))
        while pos < size:
            raw, more = _ioctl(
                f, _FSCTL_QUERY_ALLOCATED_RANGES, struct.pack("<qq", pos, size - pos), 64 * 1024
            )
            found += [(s, s + n) for s, n in struct.iter_unpack("<qq", raw)]
            if not more or not raw:
                break
            pos = found[-1][1]
    return merge_ranges(found)


def _reads_as_zeros(f: BinaryIO, start: int, end: int) -> bool:
    """Checks a few places, which is plenty for media files."""
    for at in {start + (end - start) * i // 8 for i in range(8)}:
        f.seek(at)
        if any(f.read(min(4096, end - at))):
            return False
    return True


def still_allocated(path: Path, ranges: List[Range]) -> List[Range]:
    """The parts of `ranges` that have not been freed yet."""
    from fg_slim.core import compact

    if compact.is_compressed(path):
        # Windows doesn't track freed parts in a compressed file; freed ones read as zeros.
        with open(path, "rb") as f:
            return [(s, e) for s, e in merge_ranges(ranges) if not _reads_as_zeros(f, s, e)]
    out: List[Range] = []
    alloc = allocated_ranges(path)
    i = 0
    for s, e in merge_ranges(ranges):
        while i < len(alloc) and alloc[i][1] <= s:
            i += 1
        j = i
        while j < len(alloc) and alloc[j][0] < e:
            out.append((max(s, alloc[j][0]), min(e, alloc[j][1])))
            j += 1
    return out


def total(ranges: List[Range]) -> int:
    return sum(e - s for s, e in ranges)


def set_sparse(f: BinaryIO) -> None:
    """Windows has to be told that a file may have freed parts."""
    if sys.platform == "win32":
        _ioctl(f, _FSCTL_SET_SPARSE)


def free_zeros(path: Path, ranges: Optional[List[Range]] = None) -> None:
    """Frees the parts of a file, or of `ranges` in it, that only have zeros in them."""
    step = 4096
    zeros = bytes(step)
    with open(path, "r+b") as f:
        set_sparse(f)
        for start, end in merge_ranges(ranges or [(0, path.stat().st_size)]):
            pos, since = -(-start // step) * step, None
            f.seek(pos)
            while pos + step <= end:
                chunk = f.read(min(_CHUNK, (end - pos) // step * step))
                if not chunk:
                    break
                at = f.tell()
                for i in range(0, len(chunk) - step + 1, step):
                    if chunk.startswith(zeros, i):
                        since = pos + i if since is None else since
                    elif since is not None:
                        _free(f, since, pos + i)
                        since = None
                pos = at
            if since is not None:
                _free(f, since, pos // step * step)


def copy_keeping_holes(src: BinaryIO, dst: BinaryIO, length: int) -> None:
    """Copy bytes, but skip over all-zero stretches so a sparse `dst` stays small.

    Write something after the last copy: a skipped stretch at the very end adds no length.
    """
    step = 256 * 1024
    zeros = bytes(step)
    while length > 0:
        chunk = src.read(min(length, step))
        if not chunk:
            raise EOFError("The archive ended early.")
        if chunk == zeros:
            dst.seek(len(chunk), os.SEEK_CUR)
        else:
            dst.write(chunk)
        length -= len(chunk)


def _write_backup(path: Path, ranges: List[Range], backup: Path) -> None:
    backup.parent.mkdir(parents=True, exist_ok=True)
    tmp = backup.with_name(backup.name + ".tmp")
    try:
        with open(path, "rb") as src, open(tmp, "wb") as dst:
            dst.write(struct.pack("<I", len(ranges)))
            for s, e in ranges:
                dst.write(struct.pack("<QQ", s, e - s))
                src.seek(s)
                left = e - s
                while left > 0:
                    chunk = src.read(min(left, _CHUNK))
                    if not chunk:
                        raise EOFError(f"{path.name} ended early.")
                    dst.write(chunk)
                    left -= len(chunk)
        os.replace(tmp, backup)
    finally:
        tmp.unlink(missing_ok=True)


def punch(path: Path, ranges: List[Range], backup: Optional[Path]) -> int:
    """Free `ranges` of `path`, first saving them next to `backup` (a `*.ranges` path).

    A second pass over the same archive gets its own numbered backup.
    """
    todo = still_allocated(path, ranges)
    if not todo:
        return 0
    if backup is not None:
        m = _BACKUP_NAME.match(backup.name)
        if not m:
            raise ValueError(f"Unexpected backup name {backup.name}")
        # If the whole original is already kept, these ranges belong to a rewritten archive
        # and must not be written into the original on undo.
        if not (backup.parent / m["target"]).is_file():
            n = 1
            dst = backup
            while dst.exists():
                n += 1
                dst = backup.with_name(f"{backup.name}{n}")
            _write_backup(path, todo, dst)
    from fg_slim.core import compact
    from fg_slim.core.steam import file_size_on_disk, require_space_for

    packed = compact.is_compressed(path)
    if packed:  # writing to it unpacks it first
        require_space_for(path, path.stat().st_size - file_size_on_disk(path))
    with open(path, "r+b") as f:
        set_sparse(f)
        for s, e in todo:
            _free(f, s, e)
    if packed:
        compact.compress(path)
    return total(todo)


def overwrite(path: Path, ranges: List[Range], make, backup: Optional[Path], progress=None) -> int:
    """Shrink parts of an archive in place; returns how many were changed.

    `make(i, original)` returns the new (head, tail) of part i, or None to leave it alone.
    What lies between head and tail is freed. All parts are first saved in full to `backup`
    (a `*.ranges` path), before anything is written.
    """
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor

    from fg_slim.core import gentle
    from fg_slim.core.steam import require_space_for

    if not ranges:
        return 0
    if backup is not None:
        backup.parent.mkdir(parents=True, exist_ok=True)
        require_space_for(backup, total(ranges) + 1_000_000_000)
        n, dst = 1, backup
        while dst.exists():
            n += 1
            dst = backup.with_name(f"{backup.name}{n}")
        _write_backup(path, ranges, dst)

    def work(i: int):
        s, e = ranges[i]
        with open(path, "rb") as src:
            src.seek(s)
            return make(i, src.read(e - s))

    workers = gentle.workers(8)

    def results(pool):
        waiting: deque = deque()
        for i in range(len(ranges)):
            waiting.append((i, pool.submit(work, i)))
            if len(waiting) >= workers * 2:
                j, job = waiting.popleft()
                yield j, job.result()
        for j, job in waiting:
            yield j, job.result()

    changed = 0
    with open(path, "r+b") as f, ThreadPoolExecutor(workers) as pool:
        set_sparse(f)
        for j, new in results(pool):
            if progress and j % 50 == 0:
                progress(j)
            if new is None:
                continue
            (s, e), (head, tail) = ranges[j], new
            if len(head) + len(tail) > e - s:
                raise ValueError("The replacement is larger than the part it replaces.")
            f.seek(s)
            f.write(head)
            f.flush()
            if s + len(head) < e - len(tail):
                _free(f, s + len(head), e - len(tail))
            f.seek(e - len(tail))
            f.write(tail)
            changed += 1
    return changed


def saved_ranges(backup: Path) -> List[Range]:
    """The parts of the archive that a `*.ranges` backup holds."""
    out: List[Range] = []
    with open(backup, "rb") as f:
        (count,) = struct.unpack("<I", f.read(4))
        for _ in range(count):
            s, n = struct.unpack("<QQ", f.read(16))
            out.append((s, s + n))
            f.seek(n, os.SEEK_CUR)
    return out


def _restore_ranges(target: Path, backup: Path) -> None:
    with open(backup, "rb") as src, open(target, "r+b") as dst:
        (count,) = struct.unpack("<I", src.read(4))
        for _ in range(count):
            s, left = struct.unpack("<QQ", src.read(16))
            dst.seek(s)
            while left > 0:
                chunk = src.read(min(left, _CHUNK))
                if not chunk:
                    raise EOFError(f"{backup.name} is incomplete.")
                dst.write(chunk)
                left -= len(chunk)
                if _watch:
                    _watch.add(len(chunk), target.name)
    backup.unlink()


def restore_tree(game_dir: Path) -> int:
    """Put back everything in the backup folder: whole files first, then freed ranges."""
    bdir = game_dir / BACKUP_DIR
    files = [p for p in sorted(bdir.rglob("*")) if p.is_file()]
    ranges = [(m, p) for p in files if (m := _BACKUP_NAME.match(p.name))]
    parts = {p for _, p in ranges}
    restored = 0
    for p in files:
        if p in parts or p.name.endswith(".tmp"):
            continue
        dst = game_dir / p.relative_to(bdir)
        dst.parent.mkdir(parents=True, exist_ok=True)
        move_file(p, dst)
        restored += 1
    # Newest first, so the oldest (original) bytes win.
    for m, p in sorted(ranges, key=lambda x: int(x[0]["n"] or 1), reverse=True):
        target = game_dir / p.parent.relative_to(bdir) / m["target"]
        if target.is_file():
            _restore_ranges(target, p)
            restored += 1
    return restored
