"""Zstandard compression through the bundled stub/libzstd.dll, or libzstd.so on Linux."""

from __future__ import annotations

import ctypes
import struct
import sys
from functools import lru_cache

from fg_slim.core.movie_ops import _find_stub


@lru_cache(maxsize=1)
def _lib():
    name = "libzstd.dll" if sys.platform == "win32" else "libzstd.so"
    p = _find_stub(name)
    if not p:
        raise RuntimeError(f"stub/{name} is missing")
    z = ctypes.CDLL(str(p))
    size, ptr = ctypes.c_size_t, ctypes.c_void_p
    z.ZSTD_compressBound.restype = z.ZSTD_compress.restype = z.ZSTD_decompress.restype = size
    z.ZSTD_compressBound.argtypes = [size]
    z.ZSTD_compress.argtypes = [ptr, size, ptr, size, ctypes.c_int]
    z.ZSTD_decompress.argtypes = [ptr, size, ptr, size]
    z.ZSTD_isError.argtypes = [size]
    return z


def compress(data: bytes, level: int = 9) -> bytes:
    z = _lib()
    out = ctypes.create_string_buffer(z.ZSTD_compressBound(len(data)))
    n = z.ZSTD_compress(out, len(out), data, len(data), level)
    if z.ZSTD_isError(n):
        raise RuntimeError("zstd could not compress")
    return ctypes.string_at(out, n)


def decompress(data: bytes, size: int) -> bytes:
    z = _lib()
    out = ctypes.create_string_buffer(size)
    n = z.ZSTD_decompress(out, size, data, len(data))
    if z.ZSTD_isError(n) or n != size:
        raise RuntimeError("zstd could not unpack")
    return out.raw


def skippable(length: int) -> bytes:
    """Header of a frame that decoders skip; `length` bytes in total, header included."""
    return struct.pack("<II", 0x184D2A50, length - 8)
