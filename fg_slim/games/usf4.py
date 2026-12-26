"""Ultra Street Fighter IV (MT Framework) module for FG-Slim."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Set

from fg_slim.core import compact, emb, gentle, silence, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wma_bytes, get_dummy_wmv_bytes
from fg_slim.core.steam import dir_size_bytes, file_size_on_disk

# File types Windows can pack well, with the share of their size that is saved. Everything
# else in this game is compressed already.
COMPACT_SAVINGS = {".emb": 0.55, ".ema": 0.31, ".emo": 0.47, ".bac": 0.89, ".emm": 0.83}

# Folders that only the game in that language reads. English and Japanese stay.
OTHER_LANGUAGES = {"ger", "fra", "ita", "spa", "dut", "rus", "cze", "bra", "chi", "kor", "pol"}


def _find_usf4_targets(game_dir: Path) -> Dict[str, List[Path]]:
    targets: Dict[str, List[Path]] = {
        "movies_story": [],
        "movies_opening": [],
        "voice_eng": [],
        "voice_jpn": [],
        "music_off": [],
        "unused_langs": [],
        "mipdrop_chara": [],
        "compact": [],
    }
    for root, dirs, files in os.walk(game_dir):
        dirs[:] = [d for d in dirs if d != BACKUP_DIR]
        rel = str(Path(root).relative_to(game_dir)).lower() + "\\"
        other_language = not OTHER_LANGUAGES.isdisjoint(rel.split("\\"))
        for name in files:
            p = Path(root) / name
            if other_language:
                targets["unused_langs"].append(p)
                continue
            pl = name.lower()
            ext = p.suffix.lower()
            # The .wma files in the movie folders are the soundtracks of the .wmv files.
            if ext in (".wmv", ".wma") and (ext == ".wmv" or "movie\\" in rel):
                if p.stat().st_size > 16384:
                    opening = "\\opening\\" in rel or "\\credit\\" in rel or "nvidia" in pl
                    targets["movies_opening" if opening else "movies_story"].append(p)
            elif ext == ".csb" and pl.startswith("bgm_"):
                if not compact.is_compressed(p):  # a silent one always is
                    targets["music_off"].append(p)
            elif ext in (".csb", ".wma") and ("sound" in rel or "voice" in rel):
                if pl.endswith(("_e.csb", "_e.wma")) or "_eng." in pl:
                    targets["voice_eng"].append(p)
                elif (pl.endswith(("_j.csb", "_j.wma")) or "_jpn." in pl):
                    targets["voice_jpn"].append(p)
            elif ext in COMPACT_SAVINGS:
                targets["compact"].append(p)
                if ext == ".emb" and "battle\\chara\\" in rel:
                    targets["mipdrop_chara"].append(p)
    return targets


class USF4Module(GameModule):
    id = "usf4"
    name = "Ultra Street Fighter IV"
    app_id = "45760"
    dir_hints = ("Super Street Fighter IV - Arcade Edition",)

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [game_dir]

    def scan(self, game_dir: Path) -> ScanResult:
        t = _find_usf4_targets(game_dir)
        opts: List[SlimOption] = []
        meta = [
            ("movies_story", "Stub Prologue/Ending Movies", "Replace Arcade prologue & ending .wmv/.wma files with tiny silent black stubs", True, True),
            ("movies_opening", "Stub Opening/Credits/Logo Movies", "Replace opening, credits, and logo .wmv files with 4 KB black stub", True, True),
            ("voice_eng", "Remove English Battle Voices", "Remove *_E.csb voice files", False, False),
            ("voice_jpn", "Remove Japanese Battle Voices", "Remove *_J.csb voice files", False, True),
        ]
        if compact.supported():
            meta.append(("music_off", "Remove Music", "Every BGM_*.csb song plays as silence", False, True))
        for oid, label, desc, default, aggressive in meta:
            files = t[oid]
            if files:
                opts.append(SlimOption(oid, label, desc, default, sum(p.stat().st_size for p in files), len(files), aggressive=aggressive))
        if langs := t["unused_langs"]:
            size = sum(file_size_on_disk(p) for p in langs)
            opts.append(SlimOption("unused_langs", "Remove Other Languages", "Interface files in 11 languages; English and Japanese stay", True, size, len(langs)))
        with ThreadPoolExecutor(gentle.workers()) as pool:
            freed = [int(s * file_size_on_disk(p)) for p, s in zip(t["mipdrop_chara"], pool.map(emb.saving, t["mipdrop_chara"])) if s]
        if freed:
            opts.append(SlimOption("mipdrop_chara", "Halve Fighter Textures", "Fighter and costume textures of 1024 px and up at half their size", False, sum(freed), len(freed)))
        opts += compact.option(t["compact"], lambda p: COMPACT_SAVINGS[p.suffix.lower()])
        return ScanResult(dir_size_bytes(game_dir), opts)

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        t = _find_usf4_targets(game_dir)
        stubs = {".wmv": get_dummy_wmv_bytes(), ".wma": get_dummy_wma_bytes()}
        bdir = game_dir / BACKUP_DIR
        orig_total = dir_size_bytes(game_dir)

        work: List[tuple[str, Path]] = []
        for oid in ("movies_story", "movies_opening", "voice_eng", "voice_jpn", "unused_langs"):
            if oid in selected_ids:
                for p in t[oid]:
                    work.append((oid, p))

        at = steps.along([oid for oid, _ in work])
        for idx, (oid, p) in enumerate(work, 1):
            at(idx - 1)
            if keep_backup:
                dst = bdir / p.relative_to(game_dir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    sparse.move_file(p, dst)
            if oid.startswith("movies_"):
                p.write_bytes(stubs[p.suffix.lower()])
            elif p.exists():
                p.unlink()
            if progress_cb and (idx % 10 == 0 or idx == len(work)):
                progress_cb(idx, len(work), p.name)

        if "music_off" in selected_ids and compact.supported():
            steps.begin(["music_off"], progress_cb)
            for idx, p in enumerate(t["music_off"], 1):
                silence.shrink_file(p, silence.adx(p.read_bytes()), bdir / p.relative_to(game_dir) if keep_backup else None)
                if progress_cb:
                    progress_cb(idx, len(t["music_off"]), p.name)

        if "mipdrop_chara" in selected_ids:
            steps.begin(["mipdrop_chara"], progress_cb)

            def halve(p: Path) -> None:
                if emb.saving(p):
                    silence.shrink_file(p, emb.halve(p.read_bytes()), bdir / p.relative_to(game_dir) if keep_backup else None)

            with ThreadPoolExecutor(gentle.workers()) as pool:
                for idx, _ in enumerate(pool.map(halve, t["mipdrop_chara"]), 1):
                    if progress_cb and idx % 20 == 0:
                        progress_cb(idx, len(t["mipdrop_chara"]), t["mipdrop_chara"][idx - 1].name)

        if "compact" in selected_ids:
            steps.begin(["compact"], progress_cb)
            compact.compress_files(t["compact"], progress_cb)

        new_total = dir_size_bytes(game_dir)
        return f"USF4 slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No USF4 backup found."
        restored = 0
        for p in bdir.rglob("*"):
            if p.is_file():
                dst = game_dir / p.relative_to(bdir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(p, dst)
                restored += 1
        return f"Restored {restored} USF4 files."
