"""Under Night In-Birth II Sys:Celes (French-Bread) module for FG-Slim."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Set

from fg_slim.core import compact, silence, sparse, steps
from fg_slim.core.base import GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wmv_bytes
from fg_slim.core.steam import dir_size_bytes


@dataclass
class _Uni2Archive:
    category: str
    idx_path: Path
    arc_path: Path
    arc_size: int
    n_folders: int
    n_files: int


def _find_wmv_movies(game_dir: Path) -> List[Path]:
    hits: List[Path] = []
    for p in game_dir.rglob("*.wmv"):
        if "_fg_slim_backup" in p.parts:
            continue
        if p.is_file() and p.stat().st_size > 16384:
            hits.append(p)
    return hits


def _classify_folders(folders: List[str]) -> str | None:
    if not folders:
        return None
    norm = [fn.replace("/", "\\").lower() for fn in folders]
    if all(fn.startswith("grpdat\\gallery") for fn in norm):
        return "gallery_art"
    if all(fn.startswith("battleres\\talk\\st_face") for fn in norm):
        return "story_art"
    if all(fn.startswith("se\\talk") for fn in norm):
        return "story_voices"
    if all(fn.startswith("___") and not fn.startswith("___english") for fn in norm):
        return "unused_langs"
    return None


def _scan_uni2_archives(game_dir: Path) -> List[_Uni2Archive]:
    d_dir = game_dir / "d"
    if not d_dir.is_dir():
        return []
    hits: List[_Uni2Archive] = []
    for p in sorted(d_dir.iterdir()):
        if not p.is_file():
            continue
        sz = p.stat().st_size
        if sz < 64:
            continue
        try:
            with open(p, "rb") as f:
                hdr = f.read(64)
                n_folders, n_files, arc_size = struct.unpack("<iiI", hdr[:12])
                if not (0 < n_folders < 50000 and 0 < n_files < 500000):
                    continue
                arc_name = hdr[12:64].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                if not arc_name:
                    continue
                arc_path = d_dir / arc_name
                if not arc_path.is_file():
                    continue
                real_arc_sz = arc_path.stat().st_size
                if real_arc_sz <= 0 or real_arc_sz != arc_size:
                    continue
                expected_len = 64 + n_folders * 128 + 4 + n_files * 76 + (n_files - 1) * 4
                if sz != expected_len:
                    continue
                folders: List[str] = []
                for _ in range(n_folders):
                    rec = f.read(128)
                    fname = rec[12:128].split(b"\x00", 1)[0].decode("ascii", errors="replace")
                    folders.append(fname)
        except OSError:
            continue
        cat = _classify_folders(folders)
        if cat:
            hits.append(_Uni2Archive(cat, p, arc_path, real_arc_sz, n_folders, n_files))
    return hits


def _stub_uni2_archive(arc: _Uni2Archive, game_dir: Path, keep_backup: bool) -> None:
    bdir = game_dir / "_fg_slim_backup"
    for src in (arc.idx_path, arc.arc_path):
        if keep_backup:
            dst = bdir / src.relative_to(game_dir)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                sparse.move_file(src, dst)
                if src == arc.idx_path:
                    raw = dst.read_bytes()
                continue
        if src == arc.idx_path:
            raw = src.read_bytes()

    if keep_backup:
        raw = (bdir / arc.idx_path.relative_to(game_dir)).read_bytes()
    else:
        raw = arc.idx_path.read_bytes()

    n_folders, n_files, _ = struct.unpack("<iiI", raw[:12])
    arc_name_bytes = raw[12:64]
    folders_end = 64 + n_folders * 128
    out = bytearray()
    out += struct.pack("<iiI", n_folders, n_files, 0)
    out += arc_name_bytes
    out += raw[64:folders_end]
    out += b"\x00\x00\x00\x00"  # 4-byte separator after folder table
    pos = folders_end + 4
    for i in range(n_files):
        name_bytes = raw[pos + 12 : pos + 76]
        out += struct.pack("<iiI", 0, 0, 0) + name_bytes
        pos += 76
        if i < n_files - 1:
            out += raw[pos : pos + 4]
            pos += 4

    arc.idx_path.write_bytes(out)
    arc.arc_path.write_bytes(b"")


# Archives in d/ that Windows can pack well, with the share of their size that is saved.
COMPACT_SAVINGS = {
    "ehex": 0.92,
    "Qzkdb1n": 0.84,
    "id": 0.74,
    "w9K": 0.25,
    "Qc6": 0.25,
    "UtmmexKxl6": 0.8,
    "ojoiohtomF": 0.88,
}


def _songs(game_dir: Path) -> List[Path]:
    """The loose Ogg files in d/, which are all music; silent ones are compressed."""
    out: List[Path] = []
    d_dir = game_dir / "d"
    for p in sorted(d_dir.iterdir()) if d_dir.is_dir() else []:
        if p.is_file() and p.stat().st_size > 65536:
            with open(p, "rb") as f:
                is_song = f.read(4) == b"OggS"
            if is_song and not compact.is_compressed(p):
                out.append(p)
    return out


def _compact_targets(game_dir: Path) -> List[Path]:
    return [p for n in COMPACT_SAVINGS if (p := game_dir / "d" / n).is_file() and p.stat().st_size]


class UNI2Module(GameModule):
    id = "uni2"
    name = "Under Night In-Birth II Sys:Celes"
    app_id = "2076010"
    dir_hints = ("UNDER NIGHT IN-BIRTH II Sys Celes",)

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        arcs = _scan_uni2_archives(game_dir)
        by_cat: Dict[str, List[_Uni2Archive]] = {}
        for a in arcs:
            by_cat.setdefault(a.category, []).append(a)

        cat_meta = [
            ("gallery_art", "Remove Gallery Art Packs", "Zero out grpdat\\Gallery DDS texture archives"),
            ("story_art", "Remove Story Portrait Art Packs", "Zero out BattleRes\\talk\\st_face DDS texture archives"),
            ("story_voices", "Remove Story/Arcade Voice Packs", "Zero out se\\talk WAV voice archives (keeps battle/announcer voices)"),
            ("unused_langs", "Remove Non-English Text/Script Packs", "Zero out S_Chinese, T_Chinese, Korean, French, German, Spanish, Italian archives"),
        ]
        for cid, label, desc in cat_meta:
            items = by_cat.get(cid, [])
            if items:
                sz = sum(a.arc_size for a in items)
                opts.append(SlimOption(cid, label, f"{desc} ({len(items)} archive(s))", True, sz, len(items)))

        movies = _find_wmv_movies(game_dir)
        if movies:
            sz = sum(p.stat().st_size for p in movies)
            opts.append(
                SlimOption(
                    "movies",
                    "Stub Opening WMV Movie",
                    f"Replace {len(movies)} .wmv movie(s) in Movie/ with 4 KB black stub",
                    True,
                    sz,
                    len(movies),
                )
            )
        songs = _songs(game_dir) if compact.supported() else []
        if songs:
            size = sum(p.stat().st_size for p in songs)
            opts.append(SlimOption("music_off", "Remove Music", "Every song plays as silence", False, size, len(songs)))
        opts += compact.option(_compact_targets(game_dir), lambda p: COMPACT_SAVINGS[p.name])
        return ScanResult(dir_size_bytes(game_dir), opts, notes="Unencrypted French-Bread d/ archives parsed via folder index headers.")

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        arcs = [a for a in _scan_uni2_archives(game_dir) if a.category in selected_ids]
        arcs.sort(key=lambda a: a.category)  # one kind after the other
        movies = _find_wmv_movies(game_dir) if "movies" in selected_ids else []
        songs = _songs(game_dir) if "music_off" in selected_ids and compact.supported() else []
        total_steps = len(arcs) + len(movies) + len(songs)
        if total_steps == 0 and "compact" not in selected_ids:
            return "Nothing selected."

        orig_total = dir_size_bytes(game_dir)
        step = 0
        at = steps.along([a.category for a in arcs] + ["movies"] * len(movies) + ["music_off"] * len(songs))
        for a in arcs:
            at(step)
            step += 1
            if progress_cb:
                progress_cb(step, total_steps, a.arc_path.name)
            _stub_uni2_archive(a, game_dir, keep_backup)

        if movies:
            wmv_stub = get_dummy_wmv_bytes()
            bdir = game_dir / "_fg_slim_backup"
            for p in movies:
                at(step)
                step += 1
                if keep_backup:
                    dst = bdir / p.relative_to(game_dir)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if not dst.exists():
                        sparse.move_file(p, dst)
                p.write_bytes(wmv_stub)
                if progress_cb:
                    progress_cb(step, total_steps, p.name)

        for p in songs:
            at(step)
            step += 1
            backup = game_dir / "_fg_slim_backup" / p.relative_to(game_dir) if keep_backup else None
            silence.shrink_file(p, silence.ogg(p.read_bytes()), backup)
            if progress_cb:
                progress_cb(step, total_steps, p.name)

        if "compact" in selected_ids:
            steps.begin(["compact"], progress_cb)
            compact.compress_files(_compact_targets(game_dir), progress_cb)

        new_total = dir_size_bytes(game_dir)
        return f"UNI2 slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / "_fg_slim_backup"
        if not bdir.is_dir():
            return "No UNI2 backup found."
        restored = 0
        for p in sorted(bdir.rglob("*")):
            if p.is_file():
                dst = game_dir / p.relative_to(bdir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(p, dst)
                restored += 1
        return f"Restored {restored} UNI2 files."
