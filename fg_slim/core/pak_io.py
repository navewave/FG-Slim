"""UE4 Pak v11 Reader, Raw Stream-Copy Writer, and Oodle/Zlib Codec."""

from __future__ import annotations

import ctypes
import hashlib
import os
import struct
import sys
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from Crypto.Cipher import AES

GBVSR_AES_KEY = bytes.fromhex(
    "6470C12A9B471BBA1D89A72D4F9B84EF709A65B88A85F240B8E99CD631751437"
)
PAK_MAGIC = 0x5A6F12E1
PAK_VERSION_FROZEN_INDEX = 11
DEFAULT_BLOCK_SIZE = 0x10000  # 64 KB
FNV64_OFFSET = 0xCBF29CE484222325
FNV64_PRIME = 0x100000001B3


OODLE_DLL = "oo2core_9_win64.dll"
# Where games keep it, below steamapps/common. Searching everything would take too long.
_OODLE_PLACES = ("*", "*/*", "*/bin/x64", "*/*/Binaries/Win64", "*/Engine/Binaries/ThirdParty/Oodle/*")


@lru_cache(maxsize=None)
def find_oodle_dll(explicit_path: Optional[str] = None) -> Optional[str]:
    """Locate oo2core_9_win64.dll in the tools folder or any installed Steam game."""
    if explicit_path and os.path.isfile(explicit_path):
        return explicit_path

    here = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    candidates = [
        here / "tools" / "oo2core_9_win64.dll",
        here / "oo2core_9_win64.dll",
        here.parent.parent / "tools" / "oo2core_9_win64.dll",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)

    from fg_slim.core.steam import get_steam_libraries

    for steamapps in get_steam_libraries():
        for pattern in _OODLE_PLACES:
            for dll in sorted((steamapps / "common").glob(f"{pattern}/{OODLE_DLL}")):
                return str(dll)
    return None


class OodleCodec:
    """Wrapper around oo2core_9_win64.dll for OodleLZ_Decompress and OodleLZ_Compress."""

    def __init__(self, dll_path: Optional[str] = None):
        resolved = find_oodle_dll(dll_path)
        self.dll_path = resolved
        self._lib = None
        if resolved:
            lib = ctypes.WinDLL(resolved)
            lib.OodleLZ_Decompress.argtypes = [
                ctypes.c_void_p, ctypes.c_size_t,
                ctypes.c_void_p, ctypes.c_size_t,
                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_void_p, ctypes.c_size_t,
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_size_t, ctypes.c_int,
            ]
            lib.OodleLZ_Decompress.restype = ctypes.c_ssize_t

            lib.OodleLZ_Compress.argtypes = [
                ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t,
                ctypes.c_void_p, ctypes.c_int,
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_void_p, ctypes.c_size_t,
            ]
            lib.OodleLZ_Compress.restype = ctypes.c_ssize_t
            self._lib = lib

    @property
    def available(self) -> bool:
        return self._lib is not None

    def decompress(self, src: bytes, uncomp_size: int) -> bytes:
        if not self._lib:
            raise RuntimeError("Oodle DLL not found; cannot decompress Oodle block")
        dst = ctypes.create_string_buffer(uncomp_size)
        res = self._lib.OodleLZ_Decompress(
            src, len(src), dst, uncomp_size,
            1, 0, 0, None, 0, None, None, None, 0, 3
        )
        if res != uncomp_size:
            raise RuntimeError(f"OodleLZ_Decompress failed: got {res}, expected {uncomp_size}")
        return dst.raw

    def compress(self, src: bytes, compressor: int = 8, level: int = 4) -> bytes:
        """Compress using Oodle Kraken (8) at Normal level (4)."""
        if not self._lib:
            raise RuntimeError("Oodle DLL not found; cannot compress with Oodle")
        max_out = len(src) + 65536
        dst = ctypes.create_string_buffer(max_out)
        res = self._lib.OodleLZ_Compress(
            compressor, src, len(src), dst, level,
            None, None, None, None, 0
        )
        if res <= 0:
            raise RuntimeError(f"OodleLZ_Compress failed: {res}")
        return dst.raw[:res]


def aes_decrypt(data: bytes, key: bytes = GBVSR_AES_KEY) -> bytes:
    return AES.new(key, AES.MODE_ECB).decrypt(data)


def aes_encrypt_padded(data: bytes, key: bytes = GBVSR_AES_KEY) -> bytes:
    rem = len(data) & 15
    if rem:
        data = data + (b"\x00" * (16 - rem))
    return AES.new(key, AES.MODE_ECB).encrypt(data)


def read_fstring(buf: bytes, pos: int) -> Tuple[str, int]:
    length, = struct.unpack_from("<i", buf, pos)
    pos += 4
    if length == 0:
        return "", pos
    if length > 0:
        s = buf[pos : pos + length - 1].decode("utf-8", errors="replace")
        return s, pos + length
    ulen = -length
    s = buf[pos : pos + (ulen - 1) * 2].decode("utf-16-le", errors="replace")
    return s, pos + ulen * 2


def write_fstring(s: str) -> bytes:
    if not s:
        return b"\x00\x00\x00\x00"
    try:
        b = s.encode("ascii") + b"\x00"
        return struct.pack("<i", len(b)) + b
    except UnicodeEncodeError:
        b = s.encode("utf-16-le") + b"\x00\x00"
        return struct.pack("<i", -(len(b) // 2)) + b


def fnv64_path_hash(path_str: str, seed: int) -> int:
    """UE 4.27 Pak PathHashIndex FNV-1a 64-bit hash over UTF-16LE lowercase path."""
    h = (FNV64_OFFSET + seed) & 0xFFFFFFFFFFFFFFFF
    for byte in path_str.lower().encode("utf-16-le"):
        h ^= byte
        h = (h * FNV64_PRIME) & 0xFFFFFFFFFFFFFFFF
    return h


def is_pruned_entry(full_path: str) -> bool:
    """Return True if full_path should be retained in UE 4.27 PrunedDirectoryIndex."""
    pl = full_path.lower()
    if (
        pl.startswith("red/config/")
        or pl.startswith("engine/config/")
        or "/localization/" in pl
        or "/internationalization/" in pl
        or "/l10n/" in pl
        or "/plugins/" in pl
        or pl.count("/") <= 1
    ):
        return True
    return pl.endswith((
        ".uproject", ".ini", ".bin", ".locres", ".uplugin",
        ".ttf", ".ufont", ".res", ".dict", ".icu", ".json", ".txt", ".mp4",
    ))


def serialize_dir_index(dirs: Dict[str, List[Tuple[str, int]]]) -> bytes:
    """Serialize TMap<FString, TMap<FString, int32>> with all parent directories back to '/'."""
    all_dirs: Dict[str, List[Tuple[str, int]]] = {"/": []}
    for d, files in dirs.items():
        all_dirs[d] = list(files)
        cur = d.strip("/")
        while "/" in cur:
            cur = cur.rsplit("/", 1)[0]
            parent = cur + "/"
            all_dirs.setdefault(parent, [])
        if cur:
            all_dirs.setdefault(cur + "/", [])

    buf = bytearray(struct.pack("<i", len(all_dirs)))
    for dir_name in sorted(all_dirs.keys()):
        buf.extend(write_fstring(dir_name))
        files = all_dirs[dir_name]
        buf.extend(struct.pack("<i", len(files)))
        for file_name, eoff in files:
            buf.extend(write_fstring(file_name))
            buf.extend(struct.pack("<i", eoff))
    return bytes(buf)


@dataclass
class PakEntryMeta:
    path: str
    offset: int
    comp_size: int
    uncomp_size: int
    comp_method: int
    flags: int
    comp_block_size: int
    blocks: Tuple[Tuple[int, int], ...]
    header_size: int
    raw_end: int


def is_rewritten_entry(meta: PakEntryMeta) -> bool:
    """True if PakWriter.write_new_entry produced this (small, compressed) entry.

    Unreal stores a file smaller than one block with a block size equal to the file size.
    write_new_entry always records the full DEFAULT_BLOCK_SIZE, and raw copies keep it, so
    the difference shows which files were already modified. Only meaningful for files under
    64 KB, such as a texture's .uasset.
    """
    return (
        meta.comp_method != 0
        and meta.comp_block_size == DEFAULT_BLOCK_SIZE
        and meta.uncomp_size < DEFAULT_BLOCK_SIZE
    )


class PakReader:
    """Reads UE4 Pak v11 archives with AES-256-ECB encrypted index."""

    def __init__(
        self,
        pak_path: str | Path,
        key: bytes = GBVSR_AES_KEY,
        oodle: Optional[OodleCodec] = None,
        verify_hash: bool = False,
    ):
        self.pak_path = Path(pak_path)
        self.key = key
        self.oodle = oodle or OodleCodec()
        self._fp = open(self.pak_path, "rb")

        self._fp.seek(0, os.SEEK_END)
        self.file_size = self._fp.tell()

        footer_size = 16 + 1 + 4 + 4 + 8 + 8 + 20 + 160
        self._fp.seek(self.file_size - footer_size)
        footer = self._fp.read(footer_size)

        self.encrypted_index = footer[16] != 0
        magic, version, index_offset, index_size = struct.unpack_from("<IIQQ", footer, 17)
        if magic != PAK_MAGIC or version != PAK_VERSION_FROZEN_INDEX:
            raise ValueError(f"Unsupported pak magic={hex(magic)} version={version}")

        self.index_offset = index_offset
        self.index_size = index_size
        self.index_hash = footer[17 + 24 : 17 + 44]
        self.compression_methods = [
            footer[17 + 44 + i * 32 : 17 + 44 + (i + 1) * 32].split(b"\x00", 1)[0].decode("ascii", errors="replace")
            for i in range(5)
        ]

        self._fp.seek(self.index_offset)
        primary_raw = self._fp.read(self.index_size)
        primary = aes_decrypt(primary_raw, self.key) if self.encrypted_index else primary_raw
        if verify_hash and hashlib.sha1(primary).digest() != self.index_hash:
            raise ValueError("Primary index SHA-1 hash mismatch!")

        pos = 0
        self.mount_point, pos = read_fstring(primary, pos)
        self.num_entries, self.path_hash_seed = struct.unpack_from("<IQ", primary, pos)
        pos += 12

        has_phi, = struct.unpack_from("<i", primary, pos)
        pos += 4
        if has_phi:
            phi_offset, phi_size = struct.unpack_from("<QQ", primary, pos)
            phi_hash = primary[pos + 16 : pos + 36]
            pos += 36
            if verify_hash:
                self._fp.seek(phi_offset)
                phi_raw = self._fp.read(phi_size)
                phi_dec = aes_decrypt(phi_raw, self.key) if self.encrypted_index else phi_raw
                if hashlib.sha1(phi_dec).digest() != phi_hash:
                    raise ValueError("PathHashIndex SHA-1 hash mismatch!")
                phi_cnt, = struct.unpack_from("<i", phi_dec, 0)
                pruned_off = 4 + phi_cnt * 12
                if pruned_off + 4 > len(phi_dec):
                    raise ValueError("PathHashIndex missing trailing PrunedDirectoryIndex!")
                pruned_dirs, = struct.unpack_from("<i", phi_dec, pruned_off)
                if pruned_dirs < 1:
                    raise ValueError("PrunedDirectoryIndex has 0 directories!")

        has_fdi, = struct.unpack_from("<i", primary, pos)
        pos += 4
        if not has_fdi:
            raise ValueError("Pak missing FullDirectoryIndex")
        fdi_offset, fdi_size = struct.unpack_from("<QQ", primary, pos)
        fdi_hash = primary[pos + 16 : pos + 36]
        pos += 36

        enc_entries_size, = struct.unpack_from("<i", primary, pos)
        pos += 4
        self._encoded_entries = primary[pos : pos + enc_entries_size]
        if verify_hash:
            if pos + enc_entries_size + 4 > len(primary):
                raise ValueError("PrimaryIndex truncated: missing trailing FilesCount (int32)")
            _files_count, = struct.unpack_from("<i", primary, pos + enc_entries_size)

        self._fp.seek(fdi_offset)
        fdi_raw = self._fp.read(fdi_size)
        self._full_dir = aes_decrypt(fdi_raw, self.key) if self.encrypted_index else fdi_raw
        if verify_hash and hashlib.sha1(self._full_dir).digest() != fdi_hash:
            raise ValueError("FullDirectoryIndex SHA-1 hash mismatch!")

        self.entries: Dict[str, PakEntryMeta] = {}
        self._ordered_paths: List[str] = []
        self._parse_directory()

    def _parse_directory(self) -> None:
        pos = 0
        num_dirs, = struct.unpack_from("<i", self._full_dir, pos)
        pos += 4
        enc = self._encoded_entries

        for _ in range(num_dirs):
            dir_name, pos = read_fstring(self._full_dir, pos)
            num_files, = struct.unpack_from("<i", self._full_dir, pos)
            pos += 4
            for _ in range(num_files):
                file_name, pos = read_fstring(self._full_dir, pos)
                eoff, = struct.unpack_from("<i", self._full_dir, pos)
                pos += 4
                if eoff < 0:
                    continue

                bits, = struct.unpack_from("<I", enc, eoff)
                ep = eoff + 4
                comp_method = (bits >> 23) & 0x3F
                encrypted = (bits & (1 << 22)) != 0
                block_count = (bits >> 6) & 0xFFFF
                cbs_shift = bits & 0x3F
                if cbs_shift == 0x3F:
                    cbs, = struct.unpack_from("<I", enc, ep)
                    ep += 4
                else:
                    cbs = cbs_shift << 11

                off32 = (bits & (1 << 31)) != 0
                uncomp32 = (bits & (1 << 30)) != 0
                size32 = (bits & (1 << 29)) != 0

                offset = struct.unpack_from("<I" if off32 else "<Q", enc, ep)[0]
                ep += 4 if off32 else 8
                uncomp = struct.unpack_from("<I" if uncomp32 else "<Q", enc, ep)[0]
                ep += 4 if uncomp32 else 8
                if comp_method != 0:
                    comp = struct.unpack_from("<I" if size32 else "<Q", enc, ep)[0]
                    ep += 4 if size32 else 8
                else:
                    comp = uncomp

                if comp_method == 0:
                    header_size = 48 + 5
                    blocks = ()
                    payload_disk = ((comp + 15) & ~15) if encrypted else comp
                else:
                    header_size = 48 + 4 + block_count * 16 + 5
                    blocks_list = []
                    if block_count == 1 and not encrypted:
                        blocks_list.append((header_size, header_size + comp))
                    else:
                        for _ in range(block_count):
                            bs, = struct.unpack_from("<I", enc, ep)
                            ep += 4
                            blocks_list.append((bs, bs))
                    blocks = tuple(blocks_list)
                    payload_disk = ((comp + 15) & ~15) if encrypted else comp

                full_path = dir_name + file_name
                meta = PakEntryMeta(
                    path=full_path,
                    offset=offset,
                    comp_size=comp,
                    uncomp_size=uncomp,
                    comp_method=comp_method,
                    flags=1 if encrypted else 0,
                    comp_block_size=cbs,
                    blocks=blocks,
                    header_size=header_size,
                    raw_end=offset + header_size + payload_disk,
                )
                self.entries[full_path] = meta
                self._ordered_paths.append(full_path)

    def iter_entries(self) -> Iterator[PakEntryMeta]:
        for p in self._ordered_paths:
            yield self.entries[p]

    def read_raw_entry_slice(self, meta: PakEntryMeta) -> bytes:
        """Read exact raw FPakEntry header + compressed payload bytes from disk."""
        self._fp.seek(meta.offset)
        if meta.comp_method == 0:
            return self._fp.read(meta.raw_end - meta.offset)

        hdr48 = self._fp.read(48)
        bc, = struct.unpack("<I", self._fp.read(4))
        blocks_bytes = self._fp.read(bc * 16)
        tail5 = self._fp.read(5)
        enc = (tail5[0] & 1) != 0
        last_s, last_end = struct.unpack_from("<QQ", blocks_bytes, (bc - 1) * 16)
        if enc:
            pad_last = ((last_end - last_s + 15) & ~15) - (last_end - last_s)
            last_end += pad_last
        payload = self._fp.read(last_end - meta.header_size)
        return hdr48 + struct.pack("<I", bc) + blocks_bytes + tail5 + payload

    def read_entry_data(self, meta: PakEntryMeta) -> bytes:
        """Read and decompress an entry's payload bytes."""
        self._fp.seek(meta.offset)
        hdr48 = self._fp.read(48)
        _, size, uncomp, cm = struct.unpack_from("<QQQI", hdr48, 0)
        blocks: List[Tuple[int, int]] = []
        if cm != 0:
            bc, = struct.unpack("<I", self._fp.read(4))
            for _ in range(bc):
                blocks.append(struct.unpack("<QQ", self._fp.read(16)))
        flags, cbs = struct.unpack("<BI", self._fp.read(5))
        enc = (flags & 1) != 0

        if cm == 0:
            rl = ((size + 15) & ~15) if enc else size
            raw = self._fp.read(rl)
            if enc:
                raw = aes_decrypt(raw, self.key)
            return raw[:uncomp]

        out = bytearray()
        rem = uncomp
        for s, e in blocks:
            self._fp.seek(meta.offset + s)
            raw_len = e - s
            if enc:
                raw = aes_decrypt(self._fp.read((raw_len + 15) & ~15), self.key)[:raw_len]
            else:
                raw = self._fp.read(raw_len)
            want = min(cbs, rem)
            name = self.compression_methods[cm - 1] if cm <= 5 else ""
            if name == "Oodle":
                out.extend(self.oodle.decompress(raw, want))
            elif name == "Zlib":
                out.extend(zlib.decompress(raw))
            else:
                raise ValueError(f"Unsupported compression method {cm} for {meta.path}")
            rem -= want
        return bytes(out)

    def close(self) -> None:
        if self._fp:
            self._fp.close()
            self._fp = None

    def __enter__(self) -> "PakReader":
        return self

    def __exit__(self, *args) -> None:
        self.close()


class PakWriter:
    """Writes UE4 Pak v11 archives with AES-256-ECB encrypted index and Oodle/Zlib/Raw support."""

    def __init__(
        self,
        out_path: str | Path,
        mount_point: str = "../../../",
        path_hash_seed: int = 0,
        key: bytes = GBVSR_AES_KEY,
        oodle: Optional[OodleCodec] = None,
    ):
        self.out_path = Path(out_path)
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        self.mount_point = mount_point
        self.path_hash_seed = path_hash_seed
        self.key = key
        self.oodle = oodle or OodleCodec()
        self._fp = open(self.out_path, "wb")
        self._records: List[Tuple[str, int, int, int, int, int, int, Tuple[int, ...]]] = []

    def write_raw_entry(self, full_path: str, raw_bytes: bytes, meta: PakEntryMeta) -> None:
        """Write an untouched entry copied verbatim from the source pak."""
        offset = self._fp.tell()
        self._fp.write(raw_bytes)

        block_sizes: Tuple[int, ...] = ()
        if meta.comp_method != 0:
            bc, = struct.unpack_from("<I", raw_bytes, 48)
            bs_list = []
            for i in range(bc):
                s, e = struct.unpack_from("<QQ", raw_bytes, 52 + i * 16)
                bs_list.append(e - s)
            block_sizes = tuple(bs_list)

        self._records.append((
            full_path,
            offset,
            meta.comp_size,
            meta.uncomp_size,
            meta.comp_method,
            meta.flags,
            meta.comp_block_size,
            block_sizes,
        ))

    def write_new_entry(
        self,
        full_path: str,
        data: bytes,
        compress: bool = True,
        prefer_oodle: bool = True,
    ) -> None:
        """Write a new or modified entry, compressing with Oodle (or Zlib) if beneficial."""
        offset = self._fp.tell()
        uncomp_size = len(data)

        if not compress or uncomp_size < 64:
            sha1 = hashlib.sha1(data).digest()
            hdr = struct.pack("<QQQI", 0, uncomp_size, uncomp_size, 0) + sha1 + struct.pack("<BI", 0, 0)
            self._fp.write(hdr)
            self._fp.write(data)
            self._records.append((full_path, offset, uncomp_size, uncomp_size, 0, 0, 0, ()))
            return

        use_oodle = prefer_oodle and self.oodle.available
        cm = 1 if use_oodle else 2
        cbs = DEFAULT_BLOCK_SIZE
        blocks_data: List[bytes] = []
        for pos in range(0, uncomp_size, cbs):
            chunk = data[pos : pos + cbs]
            cchunk = self.oodle.compress(chunk) if use_oodle else zlib.compress(chunk, level=6)
            blocks_data.append(cchunk)

        total_comp = sum(len(b) for b in blocks_data)
        if total_comp >= uncomp_size:
            sha1 = hashlib.sha1(data).digest()
            hdr = struct.pack("<QQQI", 0, uncomp_size, uncomp_size, 0) + sha1 + struct.pack("<BI", 0, 0)
            self._fp.write(hdr)
            self._fp.write(data)
            self._records.append((full_path, offset, uncomp_size, uncomp_size, 0, 0, 0, ()))
            return

        payload = b"".join(blocks_data)
        sha1 = hashlib.sha1(payload).digest()
        bc = len(blocks_data)
        hdr_size = 48 + 4 + bc * 16 + 5

        block_table = bytearray()
        rel = hdr_size
        block_sizes = []
        for b in blocks_data:
            blen = len(b)
            block_table.extend(struct.pack("<QQ", rel, rel + blen))
            block_sizes.append(blen)
            rel += blen

        hdr = (
            struct.pack("<QQQI", 0, total_comp, uncomp_size, cm)
            + sha1
            + struct.pack("<I", bc)
            + bytes(block_table)
            + struct.pack("<BI", 0, cbs)
        )
        self._fp.write(hdr)
        self._fp.write(payload)
        self._records.append((full_path, offset, total_comp, uncomp_size, cm, 0, cbs, tuple(block_sizes)))

    def _encode_entry(
        self,
        offset: int,
        comp_size: int,
        uncomp_size: int,
        cm: int,
        flags: int,
        cbs: int,
        block_sizes: Tuple[int, ...],
    ) -> bytes:
        off32 = offset <= 0xFFFFFFFF
        uncomp32 = uncomp_size <= 0xFFFFFFFF
        size32 = comp_size <= 0xFFFFFFFF
        encrypted = (flags & 1) != 0
        bc = len(block_sizes) if cm != 0 else 0

        if cm == 0 or cbs == 0:
            cbs_bits = 0
            extra_cbs = b""
        elif (cbs & 0x7FF) == 0 and (cbs >> 11) < 0x3F:
            cbs_bits = cbs >> 11
            extra_cbs = b""
        else:
            cbs_bits = 0x3F
            extra_cbs = struct.pack("<I", cbs)

        bits = (
            ((1 if off32 else 0) << 31)
            | ((1 if uncomp32 else 0) << 30)
            | ((1 if size32 else 0) << 29)
            | ((cm & 0x3F) << 23)
            | ((1 if encrypted else 0) << 22)
            | ((bc & 0xFFFF) << 6)
            | (cbs_bits & 0x3F)
        )
        out = bytearray(struct.pack("<I", bits))
        out.extend(extra_cbs)
        out.extend(struct.pack("<I" if off32 else "<Q", offset))
        out.extend(struct.pack("<I" if uncomp32 else "<Q", uncomp_size))
        if cm != 0:
            out.extend(struct.pack("<I" if size32 else "<Q", comp_size))
        if cm != 0 and bc > 0 and not (bc == 1 and not encrypted):
            for bs in block_sizes:
                out.extend(struct.pack("<I", bs))
        return bytes(out)

    def finalize(self) -> int:
        """Write PrimaryIndex, PathHashIndex, FullDirectoryIndex, and Pak v11 footer."""
        encoded_entries = bytearray()
        full_dirs: Dict[str, List[Tuple[str, int]]] = {}
        pruned_dirs: Dict[str, List[Tuple[str, int]]] = {}
        phi_entries: List[Tuple[int, int]] = []

        for full_path, offset, comp_size, uncomp_size, cm, flags, cbs, block_sizes in self._records:
            eoff = len(encoded_entries)
            encoded_entries.extend(self._encode_entry(offset, comp_size, uncomp_size, cm, flags, cbs, block_sizes))

            slash = full_path.rfind("/")
            if slash >= 0:
                dir_name = full_path[: slash + 1]
                file_name = full_path[slash + 1 :]
            else:
                dir_name = "/"
                file_name = full_path

            full_dirs.setdefault(dir_name, []).append((file_name, eoff))
            if is_pruned_entry(full_path):
                pruned_dirs.setdefault(dir_name, []).append((file_name, eoff))
            phi_entries.append((fnv64_path_hash(full_path, self.path_hash_seed), eoff))

        phi_plain = bytearray(struct.pack("<i", len(phi_entries)))
        for h, eoff in phi_entries:
            phi_plain.extend(struct.pack("<Qi", h, eoff))
        phi_plain.extend(serialize_dir_index(pruned_dirs))
        phi_padded = bytes(phi_plain) + (b"\x00" * ((16 - (len(phi_plain) & 15)) & 15))
        phi_sha1 = hashlib.sha1(phi_padded).digest()
        phi_enc = aes_encrypt_padded(phi_padded, self.key)

        fdi_plain = serialize_dir_index(full_dirs)
        fdi_padded = fdi_plain + (b"\x00" * ((16 - (len(fdi_plain) & 15)) & 15))
        fdi_sha1 = hashlib.sha1(fdi_padded).digest()
        fdi_enc = aes_encrypt_padded(fdi_padded, self.key)

        primary_header_prefix = (
            write_fstring(self.mount_point)
            + struct.pack("<IQ", len(self._records), self.path_hash_seed)
        )
        primary_plain_len = len(primary_header_prefix) + 40 + 40 + 4 + len(encoded_entries) + 4
        primary_enc_len = (primary_plain_len + 15) & ~15

        index_offset = self._fp.tell()
        phi_offset = index_offset + primary_enc_len
        fdi_offset = phi_offset + len(phi_enc)

        primary_plain = (
            primary_header_prefix
            + struct.pack("<iQQ", 1, phi_offset, len(phi_enc))
            + phi_sha1
            + struct.pack("<iQQ", 1, fdi_offset, len(fdi_enc))
            + fdi_sha1
            + struct.pack("<i", len(encoded_entries))
            + bytes(encoded_entries)
            + struct.pack("<i", 0)
        )
        primary_padded = primary_plain + (b"\x00" * ((16 - (len(primary_plain) & 15)) & 15))
        index_sha1 = hashlib.sha1(primary_padded).digest()
        primary_enc = aes_encrypt_padded(primary_padded, self.key)
        assert len(primary_enc) == primary_enc_len

        self._fp.write(primary_enc)
        self._fp.write(phi_enc)
        self._fp.write(fdi_enc)

        comp_names = b"".join(
            name.encode("ascii").ljust(32, b"\x00")
            for name in ("Oodle", "Zlib", "", "", "")
        )
        footer = (
            b"\x00" * 16
            + b"\x01"
            + struct.pack("<IIQQ", PAK_MAGIC, PAK_VERSION_FROZEN_INDEX, index_offset, len(primary_enc))
            + index_sha1
            + comp_names
        )
        self._fp.write(footer)
        total_bytes = self._fp.tell()
        self._fp.close()
        self._fp = None
        return total_bytes

    def close(self) -> None:
        if self._fp:
            self._fp.close()
            self._fp = None
