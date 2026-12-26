"""Persona 4 Arena Ultimax (ArcSys MD5-hashed, XOR'd FPAC) module for FG-Slim.

Files in asset/ are named after the MD5 of their original path and XOR'd with a repeating
43-byte key, starting at a different place in the key for each file.

The game stops with an error when a file it asks for is missing, so nothing is deleted:
pictures become plain black ones and voices become silent ones, in the same format.
"""

from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

from fg_slim.core import compact, silence, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wmv_bytes
from fg_slim.core.steam import dir_size_bytes

XOR_KEY = bytes.fromhex(
    "013ffbb93a2c6eec1396afffeba473d34e5219e8ad2771597aba1022bfbac504089d7390b7fe2995ffe06a"
)
_FPAC_SIGS = {
    bytes(b"FPAC"[j] ^ XOR_KEY[(i + j) % len(XOR_KEY)] for j in range(4)): i
    for i in range(len(XOR_KEY))
}
ASF_WMV_MAGIC = bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c")
_HEAD = 512

# Original folder -> option. Anything not listed is kept.
_FOLDERS = {
    "data/story/bg": "story_gallery_art",
    "data/story/cg": "story_gallery_art",
    "data/gallery": "story_gallery_art",
    "data/sound/voice": "voice_jpn",
    "data/sound/voice_eng": "voice_eng",
}
# Share of its size that Windows' file compression saves on this game's art and data.
COMPACT_SAVING = 0.4


def _xor(raw: bytes, start: int) -> bytes:
    """Decode or encode (it is the same operation) from the given place in the key."""
    n = len(raw)
    key = ((XOR_KEY[start:] + XOR_KEY[:start]) * (n // len(XOR_KEY) + 1))[:n]
    return (int.from_bytes(raw, "little") ^ int.from_bytes(key, "little")).to_bytes(n, "little")


def _decode(raw: bytes) -> bytes:
    start = _FPAC_SIGS.get(raw[:4])
    return b"" if start is None else _xor(raw, start)


def _first_name(pac: bytes) -> str:
    return pac[32:64].split(b"\x00", 1)[0].decode("ascii", errors="replace")


def _rebuild(pac: bytes, shrink: Callable[[bytes], bytes]) -> bytes:
    """The same FPAC, names and order included, with each file inside made smaller."""
    magic, header_size, total, count, _flags, name_len = struct.unpack_from("<4s5I", pac)
    if magic != b"FPAC" or not count or total > len(pac):
        raise ValueError("not an FPAC")
    entry_size = (header_size - 32) // count
    header, body = bytearray(pac[:header_size]), bytearray()
    for i in range(count):
        at = 32 + i * entry_size + name_len + 4
        off, size = struct.unpack_from("<II", pac, at)
        data = shrink(pac[header_size + off : header_size + off + size])
        struct.pack_into("<II", header, at, len(body), len(data))
        body += data + bytes(-len(data) % 16)
    struct.pack_into("<I", header, 8, header_size + len(body))
    return bytes(header + body) + pac[total:]


def _black_picture(hip: bytes) -> bytes:
    """A plain black picture of the same size and pixel format."""
    if hip[:4] != b"HIP\0":
        raise ValueError("not a HIP picture")
    width, height, kind = struct.unpack_from("<III", hip, 16)
    pixels, black = width * height, b"\0\0\0\xff"
    out = bytearray()
    if kind == 0x110:  # runs: pixel, count
        out += (black + b"\xff") * (pixels // 255)
        if pixels % 255:
            out += black + bytes([pixels % 255])
    elif kind == 0x210:  # marker, distance - 1, count (distances skip the marker value)
        out += b"\xfe\x04" + black
        done = 1
        while done < pixels:
            n = min(done, 255, pixels - done)
            out += bytes([0xFE, n if n - 1 >= 0xFE else n - 1, n])
            done += n
    else:
        raise ValueError(f"unknown picture kind {kind:#x}")
    header = bytearray(hip[:32])
    struct.pack_into("<I", header, 8, 32 + len(out))
    return bytes(header + out)


# One short silent clip, in the MS-ADPCM mono format all the voices use.
_CLIP_BLOCKS, _BLOCK_BYTES, _BLOCK_SAMPLES = 4, 70, 128
_CLIP = bytes(_CLIP_BLOCKS * _BLOCK_BYTES)


def _silent_bank(bank: bytes) -> bytes:
    """The same sound bank with every clip pointing at one short silent clip."""
    bank_at, _, meta_at, _, _, _, _, _, wave_at, _ = struct.unpack_from("<10I", bank, 12)
    count, meta_size = struct.unpack_from("<I", bank, bank_at + 4)[0], struct.unpack_from("<I", bank, bank_at + 72)[0]
    if meta_size != 24:
        raise ValueError("unknown sound bank layout")
    out, samples = bytearray(bank[:wave_at]), _CLIP_BLOCKS * _BLOCK_SAMPLES
    for i in range(count):
        at = meta_at + i * meta_size
        flags, fmt = struct.unpack_from("<II", bank, at)
        if (fmt & 3, fmt >> 2 & 7, fmt >> 23 & 0xFF) != (2, 1, 48):
            raise ValueError("unknown sound format")
        struct.pack_into("<6I", out, at, samples << 4 | flags & 15, fmt, 0, len(_CLIP), 0, samples)
    struct.pack_into("<I", out, 12 + 36, len(_CLIP))
    return bytes(out) + _CLIP


def _silence(data: bytes) -> bytes:
    if data[:4] == b"FPAC":
        return _rebuild(data, _silence)
    return _silent_bank(data) if data[:4] == b"WBND" else data


def _emptied(raw: bytes, option: str) -> bytes:
    """The small stand-in for a file, or b"" if the file isn't laid out as expected."""
    start = _FPAC_SIGS.get(raw[:4])
    if start is None:
        return b""
    try:
        pac = _rebuild(_xor(raw, start), _black_picture if option == "story_gallery_art" else _silence)
    except (ValueError, struct.error):
        return b""
    return _xor(pac, start)


def _silent_song(raw: bytes) -> Optional[bytes]:
    """A music file at its full length, but silent."""
    start = _FPAC_SIGS.get(raw[:4])
    try:
        pac = _rebuild(_xor(raw, start), lambda d: silence.wave_bank(d) if d[:4] == b"WBND" else d)
    except (TypeError, ValueError, struct.error):
        return None  # not laid out as expected
    return _xor(pac, start) if len(pac) == len(raw) else None


def _is_emptied(pac: bytes, option: str) -> bool:
    header_size = struct.unpack_from("<I", pac, 4)[0]
    if option == "story_gallery_art":
        return struct.unpack_from("<I", pac, 32 + 32 + 8)[0] < 64 * 1024
    inner = pac[header_size:]
    if inner[:4] == b"FPAC":
        inner = inner[struct.unpack_from("<I", inner, 4)[0] :]
    return inner[:4] == b"WBND" and struct.unpack_from("<I", inner, 12 + 36)[0] == len(_CLIP)


def _classify(file_name: str, raw: bytes) -> str:
    """The option a file belongs to, or "" to leave it alone."""
    if raw[:16] == ASF_WMV_MAGIC:
        return "movies"
    pac = _decode(raw)
    if len(pac) < 64:
        return ""
    name = _first_name(pac)
    low = name.lower()
    header_size = struct.unpack_from("<I", pac, 4)[0]
    if low == "snd.pac" and _first_name(pac[header_size:]).lower().startswith("advvoice"):
        return "story_voices"
    if low.startswith(("se_scene", "se_csp")):
        return "story_voices"
    stem = name.rsplit(".", 1)[0]
    for folder, option in _FOLDERS.items():
        if hashlib.md5(f"{folder}/{stem}.pac".encode()).hexdigest() == file_name:
            if option == "story_gallery_art" and not low.endswith(".hip"):
                return ""  # the gallery's own list
            return option
    if re.match(r"\d+_.*\.x[ws]b$", low):  # voices and effects never start with a number
        return "music_off"
    # Audio is compressed already.
    return "" if low.endswith((".xwb", ".xsb")) or low == "snd.pac" else "compact"


def _find_groups(game_dir: Path) -> Dict[str, List[Path]]:
    groups: Dict[str, List[Path]] = {}
    asset_dir = game_dir / "asset"
    if not asset_dir.is_dir():
        return groups
    for p in asset_dir.iterdir():
        try:
            if not p.is_file() or p.stat().st_size <= 4096:
                continue
            with open(p, "rb") as f:
                raw = f.read(_HEAD)
        except OSError:
            continue
        option = _classify(p.name, raw)
        if option == "music_off" and compact.is_compressed(p):
            continue  # a silent one always is
        if option not in ("", "movies", "compact", "music_off") and _is_emptied(_decode(raw), option):
            continue
        if option != "compact" and p.stat().st_size <= 16384:
            continue  # already a stub, or too small to matter
        if option:
            groups.setdefault(option, []).append(p)
    return groups


class P4AUModule(GameModule):
    id = "p4au"
    name = "Persona 4 Arena Ultimax"
    app_id = "1602010"
    dir_hints = ("P4U2",)

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [game_dir]

    def scan(self, game_dir: Path) -> ScanResult:
        groups = _find_groups(game_dir)
        meta = [
            ("movies", "Stub Story/Opening WMV Movies", "Replace ASF/WMV movies in asset/ with 4 KB black stub", True, False),
            ("story_voices", "Silence Story Voices & Sounds", "Replace advvoice* / se_scene* / se_CSP* story audio with silent banks", True, False),
            ("story_gallery_art", "Blank Story & Gallery Art", "Replace data/story/bg, data/story/cg and data/gallery pictures with black ones", True, False),
            ("voice_eng", "Silence English Battle Voices", "Replace data/sound/voice_eng/ packs with silent banks", False, False),
            ("voice_jpn", "Silence Japanese Battle Voices", "Replace data/sound/voice/ packs with silent banks", False, True),
        ]
        if compact.supported():
            meta.append(("music_off", "Remove Music", "Every song in data/sound/bgm plays as silence", False, True))
        opts: List[SlimOption] = []
        for oid, label, desc, default, aggressive in meta:
            files = groups.get(oid, [])
            if files:
                size = sum(p.stat().st_size for p in files)
                opts.append(SlimOption(oid, label, desc, default, size, len(files), aggressive=aggressive))
        opts += compact.option(groups.get("compact", []), lambda _: COMPACT_SAVING)
        return ScanResult(dir_size_bytes(game_dir), opts)

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        groups = _find_groups(game_dir)
        wmv_stub = get_dummy_wmv_bytes()
        bdir = game_dir / BACKUP_DIR
        orig_total = dir_size_bytes(game_dir)
        work = [
            (oid, p)
            for oid in ("movies", "story_voices", "story_gallery_art", "voice_eng", "voice_jpn")
            if oid in selected_ids
            for p in groups.get(oid, [])
        ]
        at = steps.along([oid for oid, _ in work])
        for idx, (oid, p) in enumerate(work, 1):
            at(idx - 1)
            new = wmv_stub if oid == "movies" else _emptied(p.read_bytes(), oid)
            if not new:
                continue
            if keep_backup:
                dst = bdir / p.relative_to(game_dir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    sparse.move_file(p, dst)
            p.write_bytes(new)
            if progress_cb and (idx % 20 == 0 or idx == len(work)):
                progress_cb(idx, len(work), p.name)

        if "music_off" in selected_ids and compact.supported():
            steps.begin(["music_off"], progress_cb)
            songs = groups.get("music_off", [])
            for idx, p in enumerate(songs, 1):
                silence.shrink_file(p, _silent_song(p.read_bytes()), bdir / p.relative_to(game_dir) if keep_backup else None)
                if progress_cb and (idx % 10 == 0 or idx == len(songs)):
                    progress_cb(idx, len(songs), p.name)

        if "compact" in selected_ids:
            steps.begin(["compact"], progress_cb)
            compact.compress_files(groups.get("compact", []), progress_cb)

        new_total = dir_size_bytes(game_dir)
        return f"P4AU slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No P4AU backup found."
        restored = 0
        for p in bdir.rglob("*"):
            if p.is_file():
                dst = game_dir / p.relative_to(bdir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(p, dst)
                restored += 1
        return f"Restored {restored} P4AU files."
