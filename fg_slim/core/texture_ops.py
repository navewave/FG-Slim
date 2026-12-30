"""UE 4.27 UTexture2D operations: stubbing, BC7/BC1 UI resizing, and .ubulk mip-dropping."""

from __future__ import annotations

import ctypes
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Tuple

if TYPE_CHECKING:
    from PIL import Image

BULKDATA_FORCE_INLINE = 0x40
BULKDATA_SEPARATE_FILE = 0x100
PACKAGE_FILE_TAG = b"\xC1\x83\x2A\x9E"
SUPPORTED_PFS = ("PF_BC7", "PF_DXT5", "PF_DXT1")


# What packs pictures: Microsoft's texconv on Windows, our own small library elsewhere.
_PACKER = "texconv.exe" if sys.platform == "win32" else "libtexpack.so"


def find_texconv(explicit_path: Optional[str] = None) -> Optional[str]:
    if explicit_path and Path(explicit_path).is_file():
        return explicit_path
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "tools" / _PACKER
        if bundled.is_file():
            return str(bundled)
    here = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    for base in (here, here.parent.parent):
        local = base / "tools" / _PACKER
        if local.is_file():
            return str(local)
    return shutil.which("texconv") if sys.platform == "win32" else None


@dataclass
class MipEntry:
    cooked: int
    flags: int
    elem_count: int
    size_on_disk: int
    offset_in_file: int
    inline_data: bytes
    sx: int
    sy: int
    sz: int

    @property
    def is_inline(self) -> bool:
        return (self.flags & BULKDATA_FORCE_INLINE) != 0

    @property
    def is_separate(self) -> bool:
        return (self.flags & BULKDATA_SEPARATE_FILE) != 0


@dataclass
class ParsedTexture2D:
    uasset_len: int
    serial_size_offset: int
    pf_start_offset: int  # offset of SkipOffset (int64) in uexp
    skip_offset: int
    size_x: int
    size_y: int
    packed_data: int
    pixel_format: str
    first_mip: int
    num_mips: int
    mips: List[MipEntry]
    tail_bytes: bytes  # trailing 16 bytes of uexp


def _find_serial_size_offset(uasset: bytes, uexp_len: int) -> Optional[int]:
    target = uexp_len - 4
    # In UE4.27 single-export Texture2D, FObjectExport.SerialSize is at len(uasset) - 92
    if len(uasset) >= 92:
        val, = struct.unpack_from("<q", uasset, len(uasset) - 92)
        if val == target:
            return len(uasset) - 92
    # Fallback: scan last 256 bytes of uasset for exact 64-bit SerialSize followed by SerialOffset == len(uasset)
    start = max(0, len(uasset) - 256)
    for off in range(start, len(uasset) - 16, 4):
        ss, so = struct.unpack_from("<qq", uasset, off)
        if ss == target and so == len(uasset):
            return off
    return None


def parse_texture2d(uasset: bytes, uexp: bytes) -> Optional[ParsedTexture2D]:
    """Parse a cooked UE 4.27 UTexture2D (.uasset + .uexp). Returns None if unsupported."""
    if len(uexp) < 64 or uexp[-4:] != PACKAGE_FILE_TAG:
        return None

    serial_size_offset = _find_serial_size_offset(uasset, len(uexp))
    if serial_size_offset is None:
        return None

    idx = uexp.find(b"PF_")
    if idx < 24:
        return None

    pf_len, = struct.unpack_from("<i", uexp, idx - 4)
    if pf_len <= 3 or pf_len > 32 or idx - 4 + 4 + pf_len + 8 > len(uexp):
        return None

    pf = uexp[idx : idx + pf_len - 1].decode("ascii", errors="replace")
    if pf not in SUPPORTED_PFS:
        return None

    skip_off_pos = idx - 24
    skip_offset, sx, sy, packed = struct.unpack_from("<qiii", uexp, skip_off_pos)
    if sx <= 0 or sy <= 0 or sx > 16384 or sy > 16384:
        return None

    p = idx - 4 + 4 + pf_len
    first_mip, num_mips = struct.unpack_from("<ii", uexp, p)
    p += 8
    if num_mips <= 0 or num_mips > 16:
        return None

    mips: List[MipEntry] = []
    for _ in range(num_mips):
        if p + 24 > len(uexp):
            return None
        cooked, = struct.unpack_from("<i", uexp, p)
        p += 4
        bflags, elem_cnt, disk_sz, off_in_file = struct.unpack_from("<iiiq", uexp, p)
        p += 20
        inline_data = b""
        if (bflags & BULKDATA_FORCE_INLINE) != 0:
            if disk_sz < 0 or p + disk_sz > len(uexp):
                return None
            inline_data = uexp[p : p + disk_sz]
            p += disk_sz
        if p + 12 > len(uexp):
            return None
        msx, msy, msz = struct.unpack_from("<iii", uexp, p)
        p += 12
        mips.append(MipEntry(cooked, bflags, elem_cnt, disk_sz, off_in_file, inline_data, msx, msy, msz))

    tail = uexp[p:]
    if len(tail) != 16:
        return None

    return ParsedTexture2D(
        uasset_len=len(uasset),
        serial_size_offset=serial_size_offset,
        pf_start_offset=skip_off_pos,
        skip_offset=skip_offset,
        size_x=sx,
        size_y=sy,
        packed_data=packed,
        pixel_format=pf,
        first_mip=first_mip,
        num_mips=num_mips,
        mips=mips,
        tail_bytes=tail,
    )


def _rebuild_texture(
    uasset: bytes,
    uexp: bytes,
    parsed: ParsedTexture2D,
    new_sx: int,
    new_sy: int,
    new_pf: str,
    new_mips: List[MipEntry],
) -> Tuple[bytes, bytes]:
    """Rebuild .uasset and .uexp with updated FTexturePlatformData and SerialSize."""
    prefix = uexp[: parsed.pf_start_offset]
    pf_bytes = new_pf.encode("ascii") + b"\x00"
    header_after_skip = (
        struct.pack("<iii", new_sx, new_sy, parsed.packed_data)
        + struct.pack("<i", len(pf_bytes))
        + pf_bytes
        + struct.pack("<ii", 0, len(new_mips))
    )

    mips_buf = bytearray()
    # Base offset of mips_buf in combined (uasset + uexp) stream:
    mips_base_combined = parsed.uasset_len + len(prefix) + 8 + len(header_after_skip)

    for m in new_mips:
        mips_buf.extend(struct.pack("<i", m.cooked))
        if m.is_inline:
            payload_off_combined = mips_base_combined + len(mips_buf) + 20
            mips_buf.extend(
                struct.pack("<iiiq", m.flags, len(m.inline_data), len(m.inline_data), payload_off_combined)
            )
            mips_buf.extend(m.inline_data)
        else:
            mips_buf.extend(
                struct.pack("<iiiq", m.flags, m.elem_count, m.size_on_disk, m.offset_in_file)
            )
        mips_buf.extend(struct.pack("<iii", m.sx, m.sy, m.sz))

    # SkipOffset points to len(uasset) + len(new_uexp) - 12 (the 4th byte of the 16-byte tail)
    new_uexp_len = len(prefix) + 8 + len(header_after_skip) + len(mips_buf) + len(parsed.tail_bytes)
    new_skip_offset = parsed.uasset_len + new_uexp_len - 12

    new_uexp = (
        prefix
        + struct.pack("<q", new_skip_offset)
        + header_after_skip
        + bytes(mips_buf)
        + parsed.tail_bytes
    )

    new_uasset = bytearray(uasset)
    struct.pack_into("<q", new_uasset, parsed.serial_size_offset, len(new_uexp) - 4)
    return bytes(new_uasset), new_uexp


def stub_texture(
    uasset: bytes,
    uexp: bytes,
    ubulk: Optional[bytes] = None,
) -> Optional[Tuple[bytes, bytes, Optional[bytes]]]:
    """Replace a UTexture2D with a 4x4 transparent black PF_DXT1 single-mip inline texture."""
    parsed = parse_texture2d(uasset, uexp)
    if parsed is None:
        return None

    # 8 bytes of all-zero DXT1 4x4 block (black/transparent)
    dummy_mip = MipEntry(
        cooked=1,
        flags=0x48,
        elem_count=8,
        size_on_disk=8,
        offset_in_file=0,
        inline_data=b"\x00" * 8,
        sx=4,
        sy=4,
        sz=1,
    )
    new_uasset, new_uexp = _rebuild_texture(uasset, uexp, parsed, 4, 4, "PF_DXT1", [dummy_mip])
    new_ubulk = b"" if ubulk is not None else None
    return new_uasset, new_uexp, new_ubulk


def _encode_with_library(img: Image.Image, target_fmt: str, library: str) -> bytes:
    """The same, for systems without texconv.exe. See the rust/texpack folder."""
    pack = ctypes.CDLL(library).pack_texture
    pack.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                     ctypes.c_void_p, ctypes.c_size_t]
    kind = {"BC1_UNORM": 1, "BC7_UNORM": 7}[target_fmt]
    rgba = img.convert("RGBA").tobytes()
    out = ctypes.create_string_buffer((img.width + 3) // 4 * ((img.height + 3) // 4) * (8 if kind == 1 else 16))
    if pack(rgba, len(rgba), img.width, img.height, kind, out, len(out)) != 1:
        raise RuntimeError("A picture couldn't be packed.")
    return out.raw


def _encode_dds_with_texconv(img: Image.Image, target_fmt: str, texconv_exe: str) -> bytes:
    """Encode an RGBA PIL Image to raw BC7_UNORM or BC1_UNORM bytes using texconv.exe."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        in_png = tmp / "in.png"
        img.save(in_png, format="PNG")
        cmd = [
            texconv_exe,
            "-f", target_fmt,
            "-m", "1",
            "-y",
            "-nologo",
            "-singleproc",  # several run next to each other already
            "-o", str(tmp),
            str(in_png),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        out_dds = tmp / "in.dds"
        if res.returncode != 0 or not out_dds.is_file():
            raise RuntimeError(f"texconv failed: {res.stdout} {res.stderr}")
        dds = out_dds.read_bytes()
        # DDS magic(4) + DDS_HEADER(124) = 128 bytes; if FourCC == 'DX10', +20 bytes DX10 header
        fourcc = dds[84:88]
        hdr_len = 148 if fourcc == b"DX10" else 128
        return dds[hdr_len:]


def resize_ui_texture(
    uasset: bytes,
    uexp: bytes,
    scale: float = 0.5,
    min_dim: int = 1024,
    bc1_if_opaque: bool = False,
    texconv_path: Optional[str] = None,
) -> Optional[Tuple[bytes, bytes]]:
    """Downscale an inline PF_BC7 UI texture by `scale` if max(w, h) >= min_dim."""
    parsed = parse_texture2d(uasset, uexp)
    if parsed is None or parsed.pixel_format != "PF_BC7" or parsed.num_mips != 1:
        return None
    mip0 = parsed.mips[0]
    if not mip0.is_inline:
        return None
    if max(parsed.size_x, parsed.size_y) < min_dim:
        return None

    # Loaded here because they are slow to import and only needed while slimming.
    import numpy as np
    import texture2ddecoder
    from PIL import Image

    texconv_exe = find_texconv(texconv_path)
    if not texconv_exe:
        raise RuntimeError(f"{_PACKER} not found; cannot re-encode UI textures")

    bgra = texture2ddecoder.decode_bc7(mip0.inline_data, mip0.sx, mip0.sy)
    img = Image.frombytes("RGBA", (mip0.sx, mip0.sy), bgra, "raw", "BGRA")

    new_w = max(4, (int(round(mip0.sx * scale)) // 4) * 4)
    new_h = max(4, (int(round(mip0.sy * scale)) // 4) * 4)
    if new_w >= mip0.sx and new_h >= mip0.sy:
        return None

    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

    use_bc1 = False
    if bc1_if_opaque:
        arr = np.asarray(resized)
        if np.all(arr[:, :, 3] == 255):
            use_bc1 = True

    target_fmt = "BC1_UNORM" if use_bc1 else "BC7_UNORM"
    target_pf = "PF_DXT1" if use_bc1 else "PF_BC7"
    encode = _encode_with_library if texconv_exe.endswith(".so") else _encode_dds_with_texconv
    encoded = encode(resized, target_fmt, texconv_exe)

    new_mip = MipEntry(
        cooked=1,
        flags=mip0.flags,
        elem_count=len(encoded),
        size_on_disk=len(encoded),
        offset_in_file=0,
        inline_data=encoded,
        sx=new_w,
        sy=new_h,
        sz=1,
    )
    return _rebuild_texture(uasset, uexp, parsed, new_w, new_h, target_pf, [new_mip])


def mipdrop_ubulk_texture(
    uasset: bytes,
    uexp: bytes,
    ubulk: bytes,
    drop_mips: int = 1,
    min_dim: int = 256,
) -> Optional[Tuple[bytes, bytes, Optional[bytes]]]:
    """Drop top `drop_mips` from a .ubulk streaming texture without re-encoding."""
    parsed = parse_texture2d(uasset, uexp)
    if parsed is None or parsed.num_mips <= drop_mips:
        return None
    if not parsed.mips[0].is_separate:
        return None

    kept = parsed.mips[drop_mips:]
    if max(kept[0].sx, kept[0].sy) < min_dim:
        return None

    # Calculate how many bytes to slice off the front of .ubulk
    drop_bytes = 0
    for m in parsed.mips[:drop_mips]:
        if not m.is_separate:
            return None
        drop_bytes += m.size_on_disk

    if drop_bytes <= 0 or drop_bytes > len(ubulk):
        return None

    new_ubulk = ubulk[drop_bytes:]
    new_mips: List[MipEntry] = []
    for m in kept:
        if m.is_separate:
            new_mips.append(MipEntry(
                m.cooked, m.flags, m.elem_count, m.size_on_disk,
                m.offset_in_file - drop_bytes, b"", m.sx, m.sy, m.sz
            ))
        else:
            new_mips.append(m)

    new_uasset, new_uexp = _rebuild_texture(
        uasset, uexp, parsed, kept[0].sx, kept[0].sy, parsed.pixel_format, new_mips
    )
    return new_uasset, new_uexp, new_ubulk if len(new_ubulk) > 0 else None
