"""Windows' built-in lossless file compression (the same as `compact /exe:lzx`).

Files keep their contents, name, size and date, and any program reads them as before; they
just use less disk space. A file goes back to normal when something writes to it.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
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


def supported() -> bool:
    return sys.platform == "win32" and sys.getwindowsversion().major >= 10


def is_compressed(path: Path) -> bool:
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
    try:
        with open(path, "rb") as f:
            _ioctl(f, _FSCTL_SET_EXTERNAL_BACKING, _REQUEST)
    except OSError as exc:
        if exc.winerror != _ERROR_COMPRESSION_NOT_BENEFICIAL:
            raise


def compress_files(files: List[Path], progress_cb: ProgressCb = None) -> None:
    """Compress every file in place. Files that would not get smaller are left alone."""
    workers = max(1, (os.cpu_count() or 2) - 2)
    with ThreadPoolExecutor(workers) as pool:
        for i, _ in enumerate(pool.map(compress, files), 1):
            if progress_cb and (i % 100 == 0 or i == len(files)):
                progress_cb(i, len(files), "Compressing files")
