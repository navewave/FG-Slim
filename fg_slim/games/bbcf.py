"""BlazBlue Centralfiction (ArcSys FPAC / WMV) module for FG-Slim.

Most packs are zlib-packed (DFAS): "DFASFPAC", the unpacked and packed sizes, then zlib data.

The game reports "NotFindFile" when a file it asks for is missing, so nothing it loads is
deleted: pictures become see-through ones and sounds become silent ones, inside the same packs.
"""

from __future__ import annotations

import os
import struct
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Set, Tuple

from fg_slim.core import gentle, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wmv_bytes, get_silent_ogg_bytes
from fg_slim.core.steam import dir_size_bytes
from fg_slim.games.bbtag import _bank_parts, _empty_picture
from fg_slim.games.p4au import _rebuild

# Folders in data/ (or start of a file name) per option. Scripts and text are not listed, so they stay.
_MEDIA = {
    "story": tuple(f"Story/{d}/" for d in ("Avatar", "BG", "Image", "Voice", "SE", "CG")),
    "story_arcade": tuple(f"Story_arcade/{d}/" for d in ("Image", "BG", "Voice", "SE", "CG"))
    + ("Sound/Voice/arcade/", "ETC/ending_char"),
    "gallery": ("Gallery/",),
    "music_off": ("Sound/BGM/",),
    "sound_extras": ("Sound/Interview/", "Sound/BGM_End/"),
}
_KEEP = "Gallery/_data/"
# Second byte of our zlib data (best compression). The game's own files have 0x5e there.
_OURS = 0xDA
_SILENCE = 2048  # bytes; one mono 16-bit 48 kHz clip
_SONG_RATE = 8000
_SILENT_FORMAT = 1 << 31 | 2 << 23 | 48000 << 5 | 1 << 2


def _unpack(raw: bytes) -> bytes:
    return zlib.decompress(raw[16:]) if raw[:4] == b"DFAS" else raw


def _pack(pac: bytes) -> bytes:
    body = zlib.compress(pac, 9)
    return b"DFASFPAC" + struct.pack("<II", len(pac), len(body)) + body


def _silent_bank(bank: bytes) -> bytes:
    """The same sound bank with every clip playing one short silence."""
    count, _, clips, wave = _bank_parts(bank)
    out = bytearray(bank[:wave])
    for i in range(count):
        at = clips + i * 24
        flags = struct.unpack_from("<I", bank, at)[0] & 15
        struct.pack_into("<6I", out, at, _SILENCE // 2 << 4 | flags, _SILENT_FORMAT, 0, _SILENCE, 0, 0)
    struct.pack_into("<I", out, 12 + 36, _SILENCE)
    return bytes(out) + bytes(_SILENCE)


def _silent_song(bank: bytes) -> bytes:
    """A song's bank with raw silence of the same length instead of its xWMA sound."""
    count, _, clips, wave = _bank_parts(bank)
    out, longest = bytearray(bank[:wave]), 0
    for i in range(count):
        at = clips + i * 24
        head, fmt = struct.unpack_from("<2I", bank, at)
        seconds = (head >> 4) / max(1, fmt >> 5 & 0x3FFFF)
        samples = int(_SONG_RATE * (seconds if 1 <= seconds <= 1200 else 60))
        longest = max(longest, samples * 2)
        quiet = 1 << 31 | 2 << 23 | _SONG_RATE << 5 | 1 << 2
        struct.pack_into("<6I", out, at, samples << 4 | head & 15, quiet, 0, samples * 2, 0, 0)
    struct.pack_into("<I", out, 12 + 36, longest)
    return bytes(out) + bytes(longest)


def _emptied(data: bytes, song: bool = False) -> bytes:
    """One file inside a pack, and the packs inside that, without its picture or sound."""
    kind = data[:4]
    if kind == b"FPAC":
        return _rebuild(data, lambda d: _emptied(d, song))
    if kind == b"HIP\0":
        return _empty_picture(data)
    if kind == b"WBND":
        return _silent_song(data) if song else _silent_bank(data)
    if kind == b"OggS":
        return get_silent_ogg_bytes()
    return data


def _shrink_file(job: Tuple[Path, Path, str, bool]) -> bool:
    path, backup, option, keep_backup = job
    new = b""
    if option == "movies":
        new = get_dummy_wmv_bytes()
    elif option != "digital_extras":
        try:
            raw = path.read_bytes()
            new = _pack(_emptied(_unpack(raw), option == "music_off"))
        except (ValueError, struct.error, zlib.error):
            return False  # not laid out as expected
        if len(new) >= len(raw):
            return False
    tmp = path.with_name(path.name + ".fgtmp")
    try:
        if new:
            tmp.write_bytes(new)
        if keep_backup and not backup.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            sparse.move_file(path, backup)
        if new:
            os.replace(tmp, path)
        else:
            path.unlink(missing_ok=True)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def _is_ours(path: Path) -> bool:
    with open(path, "rb") as f:
        head = f.read(18)
    return head[:4] == b"DFAS" and head[17:18] == bytes([_OURS])


def _find_groups(game_dir: Path) -> Dict[str, List[Path]]:
    groups: Dict[str, List[Path]] = {}
    data = game_dir / "data"
    for option, places in _MEDIA.items():
        for place in places:
            folder, _, start = place.rpartition("/")
            root = data / folder
            if not root.is_dir():
                continue
            for p in sorted(root.glob(start + "*") if start else root.rglob("*")):
                # A file never takes less than 4 KB on disk.
                if p.suffix.lower() != ".pac" or not p.is_file() or p.stat().st_size <= 4096:
                    continue
                if not p.relative_to(data).as_posix().startswith(_KEEP) and not _is_ours(p):
                    groups.setdefault(option, []).append(p)
    movies = data / "Movie"
    if movies.is_dir():
        found = [p for p in sorted(movies.iterdir()) if p.suffix.lower() == ".wmv" and p.stat().st_size > 16384]
        if found:
            groups["movies"] = found
    # Not used by the game at all.
    extras = game_dir / "Digital Extras"
    if extras.is_dir():
        found = [p for p in sorted(extras.rglob("*")) if p.is_file() and p.stat().st_size > 0]
        if found:
            groups["digital_extras"] = found
    return groups


class BBCFModule(GameModule):
    id = "bbcf"
    name = "BlazBlue Centralfiction"
    app_id = "586140"
    dir_hints = ("BlazBlue Centralfiction",)

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [game_dir]

    def scan(self, game_dir: Path) -> ScanResult:
        groups = _find_groups(game_dir)
        meta = [
            ("story", "Blank Story Mode Media", "Empty pictures and silent sound in data/Story/{Avatar,BG,Image,Voice,SE,CG} (keeps scripts/text)"),
            ("story_arcade", "Blank Arcade Story Media", "Same for data/Story_arcade, the arcade dialogue voices and the arcade ending pictures (keeps scripts/text)"),
            ("movies", "Stub Story/Opening WMV Movies", "Replace data/Movie/*.wmv with 4 KB black stub"),
            ("gallery", "Blank Gallery Art Packs", "Empty pictures in data/Gallery/ (keeps _data/)"),
            ("sound_extras", "Silence Interviews & Ending BGMs", "Silent sound in data/Sound/{Interview,BGM_End}"),
            ("digital_extras", "Remove Digital Extras", "Remove MemorialBook PDF & Soundtrack MP3s"),
            ("music_off", "Remove Music", "Every song in data/Sound/BGM plays as silence"),
        ]
        opts = [
            SlimOption(oid, label, desc, oid != "music_off", sum(p.stat().st_size for p in groups[oid]), len(groups[oid]))
            for oid, label, desc in meta
            if oid in groups
        ]
        return ScanResult(dir_size_bytes(game_dir), opts, notes="Keeps all battle characters, stages, UI, SFX, battle voices, and scripts.")

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        bdir = game_dir / BACKUP_DIR
        jobs = [
            (p, bdir / p.relative_to(game_dir), oid, keep_backup)
            for oid, files in _find_groups(game_dir).items()
            if oid in selected_ids
            for p in files
        ]
        if not jobs:
            return "Nothing selected."

        orig_total = dir_size_bytes(game_dir)
        at = steps.along([j[2] for j in jobs])
        with ProcessPoolExecutor(gentle.workers(12)) as pool:
            for i, _ in enumerate(pool.map(_shrink_file, jobs, chunksize=8), 1):
                at(i)
                if progress_cb and (i % 20 == 0 or i == len(jobs)):
                    progress_cb(i, len(jobs), jobs[i - 1][0].name)

        new_total = dir_size_bytes(game_dir)
        return f"BBCF slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No BBCF backup found."
        restored = 0
        for p in sorted(bdir.rglob("*")):
            if p.is_file():
                dst = game_dir / p.relative_to(bdir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(p, dst)
                restored += 1
        return f"Restored {restored} BBCF files."
