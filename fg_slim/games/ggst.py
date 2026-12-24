"""Guilty Gear -Strive- (UE 4.25 Pak v9) module for FG-Slim."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Set

from fg_slim.core.base import GameModule, PakBakMixin, ProgressCb, ScanResult, SlimOption
from fg_slim.core.steam import require_space_for


class GGSTModule(PakBakMixin, GameModule):
    id = "ggst"
    name = "Guilty Gear -Strive-"
    app_id = "1384160"
    dir_hints = ("GUILTY GEAR STRIVE",)

    def _pak_path(self, game_dir: Path) -> Path:
        return game_dir / "RED" / "Content" / "Paks" / "pakchunk0-WindowsNoEditor.pak"

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        tools = game_dir / "GGST-Slim"
        return [self._pak_path(game_dir), *sorted(p for p in tools.glob("*") if p.is_file())]

    def _load_ggst_modules(self, game_dir: Path):
        slim_dir = game_dir / "GGST-Slim"
        if not slim_dir.is_dir():
            return None, None
        if str(slim_dir) not in sys.path:
            sys.path.insert(0, str(slim_dir))
        import ggst_pak
        import ggst_slim
        return ggst_pak, ggst_slim

    def scan(self, game_dir: Path) -> ScanResult:
        pak = self._pak_path(game_dir)
        if not pak.is_file():
            return ScanResult(0, [], "pakchunk0-WindowsNoEditor.pak not found.")
        ggst_pak, ggst_slim = self._load_ggst_modules(game_dir)
        if ggst_pak is None:
            return ScanResult(pak.stat().st_size, [], "GGST-Slim helper scripts not found in game folder.")
        key = ggst_pak.load_aes_key(ggst_slim.KEY_PATH)
        _, _, entries = ggst_pak.parse_pak(str(pak), key, verify_hash=False)
        _, _, tier_stats, _ = ggst_slim.compute_plan(entries, [1, 2, 3, 4, 5], keep_lang="all")

        opts = []
        for tid, label, default in (
            (1, "Remove Story Mode (Adv)", True),
            (2, "Stub Movies (1.5 KB black clip)", True),
            (3, "Remove Digital Figure Mode", True),
            (4, "Remove Arcade Mode Voices", True),
            (5, "Remove Background Music (BGM)", False),
        ):
            cnt, sz = tier_stats[tid]
            if cnt > 0:
                opts.append(SlimOption(f"tier_{tid}", label, ggst_slim.TIERS[tid][0], default, sz, cnt))
        return ScanResult(pak.stat().st_size, opts)

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        pak = self._pak_path(game_dir)
        ggst_pak, ggst_slim = self._load_ggst_modules(game_dir)
        if ggst_pak is None:
            raise RuntimeError("GGST-Slim scripts not found.")
        key = ggst_pak.load_aes_key(ggst_slim.KEY_PATH)
        _, _, entries = ggst_pak.parse_pak(str(pak), key, verify_hash=True)
        tiers = [int(i.split("_")[1]) for i in selected_ids if i.startswith("tier_")]
        drop_names, replace_map, _, _ = ggst_slim.compute_plan(entries, tiers, keep_lang="all")
        require_space_for(pak)
        tmp = str(pak) + ".new"
        orig = pak.stat().st_size
        ggst_pak.rewrite_pak(str(pak), tmp, key, drop_names=drop_names, replace_map=replace_map)
        bak = str(pak) + ".bak"
        if keep_backup and not os.path.exists(bak):
            os.replace(str(pak), bak)
        os.replace(tmp, str(pak))
        new_sz = pak.stat().st_size
        return f"GGST slimmed: {orig/1e9:.2f} GB -> {new_sz/1e9:.2f} GB"

    def restore(self, game_dir: Path) -> str:
        pak = self._pak_path(game_dir)
        bak = pak.with_suffix(".pak.bak")
        if not bak.is_file():
            return "No pakchunk0-WindowsNoEditor.pak.bak found."
        os.replace(bak, pak)
        return "Restored original GGST pak."
