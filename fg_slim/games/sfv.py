"""Street Fighter V module for FG-Slim."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Set

from fg_slim.core.base import GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wmv_bytes
from fg_slim.core.steam import dir_size_bytes


class SFVModule(GameModule):
    id = "sfv"
    name = "Street Fighter V"
    app_id = "310950"
    dir_hints = ("StreetFighterV",)

    def scan(self, game_dir: Path) -> ScanResult:
        movies_dir = game_dir / "StreetFighterV" / "Content" / "Movies"
        wmv_files = [p for p in movies_dir.rglob("*.wmv")] if movies_dir.is_dir() else []
        big_wmvs = [p for p in wmv_files if p.stat().st_size > 16384]
        sz = sum(p.stat().st_size for p in big_wmvs)
        opts = []
        if big_wmvs:
            opts.append(SlimOption("movies", "Stub Story/Ending WMV Movies", "Replace loose .wmv movies with 4 KB black stub", True, sz, len(big_wmvs)))
        return ScanResult(dir_size_bytes(game_dir / "StreetFighterV"), opts, "Full pak/shader slimming is also available via SFV-Slim in the game folder.")

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        if "movies" not in selected_ids:
            return "Nothing selected."
        movies_dir = game_dir / "StreetFighterV" / "Content" / "Movies"
        stub = get_dummy_wmv_bytes()
        bdir = game_dir / "_fg_slim_backup" / "Movies"
        saved = 0
        wmvs = [p for p in movies_dir.rglob("*.wmv") if p.stat().st_size > 16384]
        for idx, p in enumerate(wmvs, 1):
            orig = p.stat().st_size
            if keep_backup:
                rel = p.relative_to(movies_dir)
                dst = bdir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    os.replace(p, dst)
            p.write_bytes(stub)
            saved += orig - len(stub)
            if progress_cb:
                progress_cb(idx, len(wmvs), f"Stubbing {p.name}")
        return f"SFV movies stubbed: saved {saved/1e9:.2f} GB ({len(wmvs)} files)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / "_fg_slim_backup" / "Movies"
        movies_dir = game_dir / "StreetFighterV" / "Content" / "Movies"
        if not bdir.is_dir():
            return "No SFV movie backup found."
        restored = 0
        for p in bdir.rglob("*.wmv"):
            dst = movies_dir / p.relative_to(bdir)
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dst)
            restored += 1
        return f"Restored {restored} SFV movie files."
