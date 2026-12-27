"""SOULCALIBUR VI (UE4 Pak v4, AES-encrypted) module for FG-Slim.

Supports:
  - Removing pakchunk1-WindowsNoEditor.pak (4.17 GB: Story 2D cut-ins & DLC demos).
  - Stubbing loose non-title .mp4 movies in SoulcaliburVI/Content/Movies/ (~0.26 GB).
  - Rewriting pakchunk0-WindowsNoEditor.pak:
      - Story, Museum and (optional) battle voice .acb audio becomes an empty .acb of the game's own.
      - Museum gallery pictures are left out.
      - Optional smaller textures: color up to 1024 px, detail maps (normals, shine) up to 512 px.
  - Full reversible backup & restore in _fg_slim_backup/.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from fg_slim.core import applied, sparse, steps, ue4_pak
from fg_slim.core.base import GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_mp4_bytes
from fg_slim.core.steam import dir_size_bytes

SC6_AES_KEY = b"QyNTD(BsaNlg_)q2uO96blfz%tNCy#.gKo*y7JpYe6U(TL,M#~88Pkqs/l0~x,gc"[:32]
KEEP_MOVIES = {"title_head.mp4", "title_loop.mp4"}
# One of the game's own placeholder sound files: valid, with nothing in it.
EMPTY_ACB = "SoulcaliburVI/Content/Sound/_resource/Voice/JP/Story_Voice/Dramatic_Voice/J_VO_EM_003.acb"
ACB_KEYS = ("story_demos", "gallery_museum", "voice_eng", "voice_jpn", "music_off")
COLOR_MAX, DETAIL_MAX = 1024, 512
DETAIL_MAPS = {"SRMA", "SRHA", "MR", "AO", "NRM", "NML", "N", "NORMAL"}
# What the texture caps free, as a share of all .ubulk data (most of the rest sits in .uexp files).
TEXTURE_SAVING = 0.85


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "SoulcaliburVI" / "Content" / "Paks"


def _movies_dir(game_dir: Path) -> Path:
    return game_dir / "SoulcaliburVI" / "Content" / "Movies"


def _sound_kind(path: str) -> Optional[str]:
    fl = path.lower()
    if not fl.endswith(".acb"):
        return None
    if any(k in fl for k in ("/story_voice/", "/demo/", "/pictures/2ddemo_cutin/", "/se/scenario_2d/")):
        return "story_demos"
    if "gallery" in fl or "museum" in fl or "bgm_dlc_sc" in fl:
        return "gallery_museum"
    if "/sound/_resource/bgm" in fl:
        return "music_off"
    if "/sound/_resource/voice/us/" in fl:
        return "voice_eng"
    if "/sound/_resource/voice/jp/" in fl:
        return "voice_jpn"
    return None


def _sounds(pak: ue4_pak.Pak) -> Dict[str, List[ue4_pak.Entry]]:
    """The removable sound files by option, those already emptied left out."""
    empty = next((e.usz for e in pak.entries if e.path == EMPTY_ACB), 0)
    out: Dict[str, List[ue4_pak.Entry]] = {k: [] for k in ACB_KEYS}
    for e in pak.entries:
        kind = _sound_kind(e.path)
        if kind and e.usz > empty:
            out[kind].append(e)
    return out


def _gallery_pictures(pak: ue4_pak.Pak) -> List[ue4_pak.Entry]:
    return [e for e in pak.entries if "/ui/resource/museum/gallery/" in e.path.lower()]


def _texture_jobs(pak: ue4_pak.Pak, skip: Set[str]) -> Dict[str, Tuple[List[ue4_pak.Entry], ue4_pak.Job]]:
    by_path = {e.path: e for e in pak.entries}
    jobs = {}
    for ux in pak.entries:
        stem = ux.path[:-5]
        ua, ub = by_path.get(stem + ".uasset"), by_path.get(stem + ".ubulk")
        if not ux.path.endswith(".uexp") or ua is None or ux.path in skip or (ub is None and ux.usz < 100_000):
            continue
        name = stem.rsplit("_", 1)[-1].rstrip("0123456789").upper()

        def job(read, ua=ua, ux=ux, ub=ub, detail=name in DETAIL_MAPS):
            uexp = read(ux)
            t = ue4_pak.parse_texture(uexp, wide=False)
            if t is None:
                return None
            cap = DETAIL_MAX if detail or t.format == "PF_BC5" else COLOR_MAX
            new = ue4_pak.drop_mips(read(ua), uexp, read(ub) if ub else b"", cap, wide=False)
            if new is None:
                return None
            files = [(ua.path, new[0]), (ux.path, new[1])]
            return files + [(ub.path, new[2])] if new[2] else files

        jobs[ua.path] = ([e for e in (ua, ux, ub) if e], job)
    return jobs


def _rewrite_pak0(
    path: Path, game_dir: Path, selected: Set[str], keep_backup: bool, progress_cb: ProgressCb = None
) -> bool:
    pak = ue4_pak.Pak(path, SC6_AES_KEY)
    jobs: Dict[str, Tuple[List[ue4_pak.Entry], ue4_pak.Job]] = {}
    dropped: Set[str] = set()

    sounds = [e for k, es in _sounds(pak).items() if k in selected for e in es]
    if sounds:
        with open(path, "rb") as f:
            silent = pak.read(f, next(e for e in pak.entries if e.path == EMPTY_ACB))
        for e in sounds:
            jobs[e.path] = ([e], lambda _read, e=e: [(e.path, silent)])
    if "gallery_museum" in selected:
        dropped = {e.path for e in _gallery_pictures(pak)}
    had_textures = applied.is_marked(game_dir, "mipdrop_textures", path)
    textures = "mipdrop_textures" in selected and not had_textures
    if textures:
        jobs.update(_texture_jobs(pak, dropped))
    if not jobs and not dropped:
        return False

    tmp = path.with_suffix(".pak.tmp")
    pak.rewrite(tmp, jobs, dropped, progress_cb, jobs)
    bak = game_dir / "_fg_slim_backup" / path.relative_to(game_dir)
    # A backup is of the archive as Steam installed it. If the current one is not our own
    # rewrite, Steam has updated it since and the old backup is of no use.
    ours = applied.is_marked(game_dir, "rewritten", path)
    if keep_backup and not (ours and bak.exists()):
        bak.parent.mkdir(parents=True, exist_ok=True)
        sparse.move_file(path, bak)
    os.replace(tmp, path)
    applied.mark(game_dir, "rewritten", path)
    if textures or had_textures:
        applied.mark(game_dir, "mipdrop_textures", path)
    return True


class SC6Module(GameModule):
    id = "sc6"
    name = "SOULCALIBUR VI"
    app_id = "544750"
    dir_hints = ("SoulcaliburVI",)
    launch_options_note = ""

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        pdir = _paks_dir(game_dir)
        pak1 = pdir / "pakchunk1-WindowsNoEditor.pak"
        if pak1.is_file():
            opts.append(
                SlimOption(
                    "story_cutins",
                    "Remove Story 2D Cut-ins & DLC Demos (pakchunk1)",
                    "Removes pakchunk1-WindowsNoEditor.pak (Story cut-in art & DLC demo scenes)",
                    True,
                    pak1.stat().st_size,
                    1,
                )
            )

        mdir = _movies_dir(game_dir)
        stub_len = len(get_dummy_mp4_bytes())
        if mdir.is_dir():
            mfiles = [
                p
                for p in mdir.glob("*.mp4")
                if p.name.lower() not in KEEP_MOVIES and p.stat().st_size > stub_len + 1024
            ]
            if mfiles:
                opts.append(
                    SlimOption(
                        "movies",
                        "Stub Loose Promotion/Story MP4 Movies",
                        "Replaces non-title .mp4 files in Content/Movies/ with a 2 KB black stub",
                        True,
                        sum(p.stat().st_size - stub_len for p in mfiles),
                        len(mfiles),
                    )
                )

        pak0 = pdir / "pakchunk0-WindowsNoEditor.pak"
        if pak0.is_file():
            try:
                pak = ue4_pak.Pak(pak0, SC6_AES_KEY)
                sounds = _sounds(pak)
                pictures = _gallery_pictures(pak)
                bulks = [e for e in pak.entries if e.path.endswith(".ubulk")]
                textures = [] if applied.is_marked(game_dir, "mipdrop_textures", pak0) else bulks
                for key, label, text, on, found, share in (
                    (
                        "story_demos",
                        "Remove Story Voices & Sounds (pakchunk0)",
                        "Story mode voices, story sound effects and demo scene audio become silent",
                        True,
                        sounds["story_demos"],
                        1.0,
                    ),
                    (
                        "gallery_museum",
                        "Remove Museum Pictures & Classic Music (pakchunk0)",
                        "Removes the Museum gallery pictures and the music of the older games",
                        True,
                        sounds["gallery_museum"] + pictures,
                        1.0,
                    ),
                    (
                        "mipdrop_textures",
                        "Smaller Textures (Aggressive)",
                        f"Color textures up to {COLOR_MAX} px, detail maps up to {DETAIL_MAX} px; no re-encoding",
                        False,
                        textures,
                        TEXTURE_SAVING,
                    ),
                    (
                        "voice_eng",
                        "Remove English Battle Voices",
                        "English battle voices become silent",
                        False,
                        sounds["voice_eng"],
                        1.0,
                    ),
                    (
                        "voice_jpn",
                        "Remove Japanese Battle Voices",
                        "Japanese battle voices become silent",
                        False,
                        sounds["voice_jpn"],
                        1.0,
                    ),
                    (
                        "music_off",
                        "Remove Music",
                        "Every stage and menu song becomes silent",
                        False,
                        sounds["music_off"],
                        1.0,
                    ),
                ):
                    if found:
                        size = int(sum(e.csz for e in found) * share)
                        opts.append(SlimOption(key, label, text, on, size, len(found), aggressive=not on))
            except (OSError, ValueError):
                pass

        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE4 Pak v4 (no .sig). Recommended removes Story/Museum media; Aggressive also shrinks textures.",
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        pdir = _paks_dir(game_dir)
        bdir = game_dir / "_fg_slim_backup"
        orig_total = dir_size_bytes(game_dir)
        did = False

        if "story_cutins" in selected_ids:
            pak1 = pdir / "pakchunk1-WindowsNoEditor.pak"
            if pak1.is_file():
                did = True
                steps.begin(["story_cutins"], progress_cb)
                if keep_backup:
                    dst = bdir / pak1.relative_to(game_dir)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if not dst.exists():
                        sparse.move_file(pak1, dst)
                    else:
                        pak1.unlink()
                else:
                    pak1.unlink()

        if "movies" in selected_ids:
            mdir = _movies_dir(game_dir)
            stub = get_dummy_mp4_bytes()
            if mdir.is_dir():
                steps.begin(["movies"], progress_cb)
                for p in mdir.glob("*.mp4"):
                    if p.name.lower() in KEEP_MOVIES or p.stat().st_size <= len(stub) + 1024:
                        continue
                    did = True
                    if keep_backup:
                        dst = bdir / p.relative_to(game_dir)
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        if not dst.exists():
                            sparse.move_file(p, dst)
                        else:
                            p.unlink()
                    else:
                        p.unlink()
                    p.write_bytes(stub)

        pak0 = pdir / "pakchunk0-WindowsNoEditor.pak"
        steps.begin(selected_ids - {"story_cutins", "movies"}, progress_cb)
        if pak0.is_file() and _rewrite_pak0(pak0, game_dir, selected_ids, keep_backup, progress_cb):
            did = True

        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return (
            f"SoulCalibur VI slimmed: {orig_total / 1e9:.2f} GB -> "
            f"{new_total / 1e9:.2f} GB (saved {(orig_total - new_total) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / "_fg_slim_backup"
        if not bdir.is_dir():
            return "No SoulCalibur VI backup found."
        restored = sparse.restore_tree(game_dir)
        return f"Restored {restored} SoulCalibur VI files."
