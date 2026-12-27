"""Windows' built-in lossless file compression (the same as `compact /exe:lzx`).

Files keep their contents, name, size and date, and any program reads them as before; they
just use less disk space. A file goes back to normal when something writes to it.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List

from fg_slim.core.base import ProgressCb, SlimOption
from fg_slim.core.sparse import _ioctl
from fg_slim.core.steam import file_size_on_disk

_FSCTL_SET_EXTERNAL_BACKING = 0x0009030C
_FSCTL_GET_EXTERNAL_BACKING = 0x00090310
_ERROR_COMPRESSION_NOT_BENEFICIAL = 344
_LZX = 1
# WOF_EXTERNAL_INFO (version 1, file provider) + FILE_PROVIDER_EXTERNAL_INFO_V1
_REQUEST = struct.pack("<IIIII", 1, 2, 1, _LZX, 0)
WORTH_OFFERING = 100_000_000
_REST = 0.6  # of the time a file took
_LARGE = 4_000_000
_one_at_a_time = threading.Lock()


def supported() -> bool:
    return sys.platform == "win32" and sys.getwindowsversion().major >= 10


def is_compressed(path: Path) -> bool:
    if sys.platform != "win32":
        return False
    try:
        with open(path, "rb") as f:
            _ioctl(f, _FSCTL_GET_EXTERNAL_BACKING, out_size=64)
        return True
    except OSError:
        return False


def option(files: List[Path], saving: Callable[[Path], float]) -> List[SlimOption]:
    """The scan option for files not compressed yet, or nothing if little would be saved.

    `saving` is the share of a file's size that compression is expected to free.
    """
    if not supported():
        return []
    left = 0.0
    count = 0
    for p in files:
        size, on_disk = p.stat().st_size, file_size_on_disk(p)
        # Less on disk than its size: compressed already, or an archive with freed parts.
        if on_disk and (on_disk >= size or not is_compressed(p)):
            left += on_disk * saving(p)
            count += 1
    if left < WORTH_OFFERING:
        return []
    return [
        SlimOption(
            "compact",
            "Compress Game Files (Lossless)",
            "Apply Windows' own LZX file compression; contents stay identical",
            True,
            int(left),
            count,
        )
    ]


def compress(path: Path) -> None:
    """Windows spreads a large file over the whole processor, whatever priority we have. So files
    go one at a time, with a rest after a large one, to leave room for other programs.
    """
    with _one_at_a_time:
        began = time.monotonic()
        _pack(path)
        if path.stat().st_size >= _LARGE:
            time.sleep(min(2.0, (time.monotonic() - began) * _REST))


def _pack(path: Path) -> None:
    try:
        with open(path, "rb") as f:
            _ioctl(f, _FSCTL_SET_EXTERNAL_BACKING, _REQUEST)
    except OSError as exc:
        if exc.winerror != _ERROR_COMPRESSION_NOT_BENEFICIAL:
            raise


def compress_files(files: List[Path], progress_cb: ProgressCb = None) -> None:
    """Compress every file in place. Files that would not get smaller are left alone."""
    shown = 0.0
    for i, path in enumerate(files, 1):
        compress(path)
        if progress_cb and (time.monotonic() - shown > 0.2 or i == len(files)):
            shown = time.monotonic()
            progress_cb(i, len(files), path.name)
