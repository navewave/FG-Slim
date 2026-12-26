"""Guilty Gear -Strive- (UE 4.25 Pak v9) module for FG-Slim.

The archive is rewritten without the unwanted files; everything else is copied as it is.
Small blueprints, scripts, text and menu files of removed modes stay, so menus and startup
never look for something that is gone.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Callable, Dict, Iterator, List, Set, Tuple

from fg_slim.core import pak_v9, silence, sparse, steps, ue425_textures
from fg_slim.core.base import GameModule, PakBakMixin, ProgressCb, ScanResult, SlimOption
from fg_slim.core.history import NOTHING
from fg_slim.core.movie_ops import get_ggst_mp4_bytes
from fg_slim.core.steam import require_space_for

GGST_AES_KEY = bytes.fromhex("3D96F3E41ED4B90B6C96CA3B2393F8911A5F6A48FE71F54B495E8F1AFD94CD73")
MOVIES = "tier_2"
MUSIC = "tier_5"


def _voices(lang: str) -> str:
    return rf"^red/content/(chara/[^/]+/common/audio/voice|audio/narration)/{lang}/"


# option: (files, label, description, recommended)
FILES: Dict[str, Tuple[re.Pattern, str, str, bool]] = {
    option: (re.compile(pattern, re.IGNORECASE), label, text, default)
    for option, pattern, label, text, default in (
        (
            "tier_1",
            # The versus loading screen uses the eagle and the sky.
            r"^red/content/adv/(?!avatar/subchara/s_eagl01/|bg/wh_exterior/(?:mat/m_sky|tex/wh_sky))"
            r"(bg|avatar|voice|adv_effect|staticmesh|se|lipsync)/",
            "Remove Story Mode (Adv)",
            "Story Mode media (Adv BG, Avatar, Voice, Effects, Meshes, SE)",
            True,
        ),
        (
            MOVIES,
            r"^red/content/movies/(?!charaselect/)",
            "Stub Movies (1.5 KB black clip)",
            "Movies (stubbed with 1.5 KB black clip; keeps loading/CharaSelect bird)",
            True,
        ),
        (
            "tier_3",
            r"^red/content/digitalfigure/(bg|character|effect|objects)/",
            "Remove Digital Figure Mode",
            "Digital Figure Mode media (BG, Character, Effect, Objects)",
            True,
        ),
        (
            "tier_4",
            r"^red/content/audio/arcademode/",
            "Remove Arcade Mode Voices",
            "Arcade Mode voices",
            True,
        ),
        (
            MUSIC,
            r"^red/content/audio/bgm/.*\.uexp$",
            "Remove Background Music (BGM)",
            "Every song in Audio/BGM plays as silence",
            False,
        ),
        ("voice_eng", _voices("eng"), "Remove English Voices", "English battle voices and narration", False),
        ("voice_jpn", _voices("jpn"), "Remove Japanese Voices", "Japanese battle voices and narration", False),
        ("voice_kor", _voices("kor"), "Remove Korean Voices", "Leave this off if you play with Korean voices", False),
    )
}

# option: (folder, largest size kept, label, description, recommended)
TEXTURES: Dict[str, Tuple[str, int, str, str, bool]] = {
    "mipdrop_stages": (
        "red/content/map/battle/", 512, "Limit Stage Textures to 512 px",
        "Drops the larger sizes; no re-encoding", True,
    ),
    "mipdrop_chara": (
        "red/content/chara/", 1024, "Limit Fighter Textures to 1024 px",
        "Drops the larger sizes; no re-encoding", False,
    ),
}


def _option(name: str) -> str:
    """The option that decides over a file, or ""."""
    return next((o for o, (pattern, *_) in FILES.items() if pattern.search(name)), "")


def _movie_shrinks(e: pak_v9.PakEntry) -> bool:
    return e.size > len(get_ggst_mp4_bytes())


def _plan(entries: List[pak_v9.PakEntry]) -> Iterator[Tuple[str, pak_v9.PakEntry, int]]:
    """(option, file, bytes it frees) for everything the FILES options would change."""
    for e in entries:
        option = _option(e.name)
        if option == MOVIES and e.name.lower().endswith(".mp4"):
            if _movie_shrinks(e):
                yield option, e, max(0, e.total_span - (53 + len(get_ggst_mp4_bytes())))
        elif option == MUSIC:
            # A silent song packs to a fraction of its size.
            if e.uncomp_size > 32768 and e.size * 4 > e.uncomp_size:
                yield option, e, int(e.size * 0.95)
        elif option:
            yield option, e, e.total_span


def _silent_song(src: BinaryIO, e: pak_v9.PakEntry) -> bytes:
    uexp = pak_v9.read_entry_data(src, e)
    at = uexp.find(b"OggS")
    return (silence.ogg(uexp, at) if at >= 0 else None) or uexp


def _textures(
    src: BinaryIO, entries: List[pak_v9.PakEntry], options: Set[str]
) -> Iterator[Tuple[str, Tuple[pak_v9.PakEntry, ...], int]]:
    """(option, its three files, roughly the bytes it frees) for every texture above the limit."""
    by_name = {e.name: e for e in entries}
    for e in entries:
        low = e.name.lower()
        if not low.endswith(".ubulk") or "builtdata" in low:
            continue
        option = next((o for o in options if low.startswith(TEXTURES[o][0])), "")
        base = e.name[: -len(".ubulk")]
        parts = (by_name.get(base + ".uasset"), by_name.get(base + ".uexp"), e)
        if not option or None in parts:
            continue
        ua, ue = (pak_v9.read_entry_data(src, p) for p in parts[:2])
        new = ue425_textures.cap_mips(ua, ue, e.uncomp_size, TEXTURES[option][1])
        if new:
            yield option, parts, new[2] * e.size // max(1, e.uncomp_size)


def _capped(parts: Tuple[pak_v9.PakEntry, ...], limit: int) -> List[Callable[[BinaryIO], bytes]]:
    """For each of a texture's three files, a function that makes the smaller version."""

    @lru_cache(maxsize=1)
    def small(src: BinaryIO) -> Tuple[bytes, bytes, int]:
        ua, ue = (pak_v9.read_entry_data(src, p) for p in parts[:2])
        return ue425_textures.cap_mips(ua, ue, parts[2].uncomp_size, limit)

    return [
        lambda src: small(src)[0],
        lambda src: small(src)[1],
        lambda src: pak_v9.read_entry_data(src, parts[2])[small(src)[2] :],
    ]


class GGSTModule(PakBakMixin, GameModule):
    id = "ggst"
    name = "Guilty Gear -Strive-"
    app_id = "1384160"
    dir_hints = ("GUILTY GEAR STRIVE",)

    def _pak_path(self, game_dir: Path) -> Path:
        return game_dir / "RED" / "Content" / "Paks" / "pakchunk0-WindowsNoEditor.pak"

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [self._pak_path(game_dir)]

    def scan(self, game_dir: Path) -> ScanResult:
        pak = self._pak_path(game_dir)
        if not pak.is_file():
            return ScanResult(0, [], "pakchunk0-WindowsNoEditor.pak not found.")
        _, _, entries = pak_v9.parse_pak(str(pak), GGST_AES_KEY, verify_hash=False)
        found: Dict[str, List[int]] = {o: [] for o in (*FILES, *TEXTURES)}
        for option, _, freed in _plan(entries):
            found[option].append(freed)
        with open(pak, "rb") as src:
            for option, _, freed in _textures(src, entries, set(TEXTURES)):
                found[option].append(freed)
        texts = {o: v[-3:] for o, v in (*FILES.items(), *TEXTURES.items())}
        return ScanResult(
            pak.stat().st_size,
            [SlimOption(o, *texts[o], sum(hits), len(hits)) for o, hits in found.items() if hits],
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        pak = self._pak_path(game_dir)
        steps.begin(selected_ids, progress_cb)  # one new archive with every change in it
        _, _, entries = pak_v9.parse_pak(str(pak), GGST_AES_KEY)
        drop: Set[str] = set()
        replace: Dict[str, Callable[[BinaryIO], bytes]] = {}
        compress: Set[str] = set()
        for option, e, _ in _plan(entries):
            if option not in selected_ids:
                continue
            if option == MUSIC:
                replace[e.name] = lambda src, e=e: _silent_song(src, e)
                compress.add(e.name)
                continue
            if option == MOVIES and e.name.lower().endswith(".mp4"):
                replace[e.name] = lambda _src: get_ggst_mp4_bytes()
            else:
                drop.add(e.name)
        if limits := selected_ids & TEXTURES.keys():
            if progress_cb:
                progress_cb(0, 0, "Looking through textures")
            with open(pak, "rb") as src:
                for option, parts, _ in _textures(src, entries, limits):
                    names = [p.name for p in parts]
                    replace.update(zip(names, _capped(parts, TEXTURES[option][1])))
                    compress.update(names)
        if not drop and not replace:
            return NOTHING

        require_space_for(pak)
        before = pak.stat().st_size
        tmp, bak = Path(f"{pak}.new"), self._bak_path(game_dir)
        pak_v9.rewrite_pak(
            str(pak), str(tmp), GGST_AES_KEY, drop, replace, compress,
            (lambda i, n: progress_cb(i, n, pak.name)) if progress_cb else None,
        )
        pak_v9.parse_pak(str(tmp), GGST_AES_KEY)  # raises if the index was not written properly
        if keep_backup and not bak.exists():
            bak.parent.mkdir(parents=True, exist_ok=True)
            sparse.move_file(pak, bak)
        os.replace(tmp, pak)
        return f"GGST slimmed: {before/1e9:.2f} GB -> {pak.stat().st_size/1e9:.2f} GB"

    def restore(self, game_dir: Path) -> str:
        pak = self._pak_path(game_dir)
        bak = self._bak_path(game_dir)
        if not bak.is_file():
            return "No pakchunk0-WindowsNoEditor.pak.bak found."
        sparse.move_file(bak, pak)
        return "Restored original GGST pak."
