"""Street Fighter V (UE 4.8 Pak v3, AES-encrypted files, plain index) module for FG-Slim.

SFV-Slim, built in. Supports:
  - Removing story, arcade, gallery and shop media, and all music. Small data files stay, so
    menus still find their definitions.
  - Replacing the two opening movies with a black clip.
  - Removing the DirectX 10 copy of every material's shaders. The game needs a DirectX 11 card,
    so they are never loaded.
  - Limiting stage textures to 512 px and costume textures to 1024 or 512 px.
  - Optional removal of alternate costumes and of every stage but Training. Both disappear from
    the select screens; an opponent's missing costume shows up as the default one.
  - Full reversible backup & restore in _fg_slim_backup/.
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

from fg_slim.core import applied, gentle, sparse, steps, ue48_assets, ue4_pak
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.history import NOTHING
from fg_slim.core.movie_ops import get_sfv_wmv_bytes
from fg_slim.core.steam import dir_size_bytes

SFV_AES_KEY = b"_aS4mfZK8M5s5KWC2Lz2VsFnGKI7azgl"
MOVIES = ("OpeningTrPC.wmv", "AE_OpeningTrPC.wmv")

# Every playable character's code; other folders hold shared files.
CHARACTERS = (
    "z20 z21 z22 z23 z24 z25 z26 z27 z28 z29 z30 z31 z32 z33 z34 z35 z36 z37 z38 z39 z40 z41 z42 "
    "alx blr brd bsn cmy cnl dsm fan gul ibk jri ken krn lar ncl nsh rmk rsd ryu urn veg zgf"
).split()
# Every stage but Training. Shared files (cmn), menu backdrops and the like are not listed.
STAGES = (
    "afb bo1 bo2 bo3 bo4 bo5 bos br1 brz chn dbi doj in1 ind kpb kz1 kz2 kzk ld1 ldn lvs "
    "ny1 ny2 ny3 nyk nz1 nz2 nzl ru1 ru2 rus s01 s02 s03 s04 s05 s06 s07 s08 s09 s11 s12 "
    "s13 s14 s15 s16 s17 s18 s19 s20 s21 s22 s23 s24 s25 sh1 sh2 sh3 sh4 sh5 sha sx1 sx2 tai"
).split()
_CHARACTER = "|".join(CHARACTERS)
_STAGE = "|".join(STAGES)

# The story and gallery files are only removed from these archives, as SFV-Slim did.
MEDIA_PAKS = {f"pakchunk{n}-WindowsNoEditor.pak" for n in (0, 53, 67, 68)}

# option: files it removes, as "/streetfighterv/content/..." in lower case
FILES: Dict[str, re.Pattern] = {
    option: re.compile("|".join(patterns))
    for option, patterns in {
        "story": (
            r"/chara/[^/]+/illustdemo/(image|sound)/",  # character stories
            r"/content/demo/story/",  # A Shadow Falls
            r"/winsysasset/story/general/image/",
            r"/gamemode/arcade/mode\d+/sound/",
        ),
        "gallery": (
            r"/gamemode/gallery/illust/",
            r"/gamemode/mode03/image/gallery/illust/",  # the small pictures stay
            r"/sound/bgm/gallery/",
            r"/sound/bgm/bgm_credit",
        ),
        "shop": (
            r"/chara/[^/]+/sound/shop/",
            r"/gamemode/shop/shopvoice/",
            r"/winsysasset/shop/shopitemimage/",
        ),
        # The small da_*bgm* files tell menus and settings which songs there are.
        "music_off": (r"/sound/(?:[^/]+/)*(?!da_)[^/]*bgm[^/]*\.uasset$",),
        # 01 is the default costume, 31 and up are its colors.
        "alt_costumes": (rf"/chara/({_CHARACTER})/skelmesh/(0[2-9]|[12]\d|30)/",),
        "other_stages": (
            rf"/content/stage/({_STAGE})/",
            rf"/content/maps/({_STAGE})(\.umap$|/)",
            rf"/content/maps/reduced/({_STAGE})_reduced",
        ),
    }.items()
}
_COSTUME_TEXTURE = re.compile(r"/chara/[^/]+/skelmesh/")
_STAGE_TEXTURE = re.compile(r"/content/(stage|maps)/")
_SKIN = 512  # skin shading maps are soft anyway
SHADER_SHARE = 0.45  # of a material's size, for the DirectX 10 half
SMALLEST_MATERIAL, SMALLEST_TEXTURE = 100_000, 300_000

# option: (label, description, recommended)
TEXTS: Dict[str, Tuple[str, str, bool]] = {
    "movies": ("Stub Opening Movies", "Replace the two opening movies with a black clip", True),
    "story": (
        "Remove Story and Arcade Media",
        "Character story pictures and voices, A Shadow Falls scenes, arcade mode music",
        True,
    ),
    "gallery": ("Remove Gallery Art and Music", "Full-size gallery pictures, gallery and credits music", True),
    "shop": ("Remove Shop Previews", "Shop voice samples and item pictures; the shop itself stays", True),
    "shaders": (
        "Remove Unused DirectX 10 Shaders",
        "The game only runs on DirectX 11 cards and never loads these",
        True,
    ),
    "mipdrop_stages": ("Limit Stage Textures to 512 px", "Drops the larger sizes", True),
    "mipdrop_chara": ("Limit Fighter Textures to 1024 px", "Drops the larger sizes; skin maps go to 512 px", False),
    "mipdrop_chara_512": ("Limit Fighter Textures to 512 px", "Goes further than 1024 px; rough in close-ups", False),
    "music_off": ("Remove All Music", "Turn music off in the game's options as well", False),
    "alt_costumes": (
        "Remove Alternate Costumes",
        "For online play through Polarity or Ember only. Default costumes and their colors stay; opponents' missing costumes show as the default",
        False,
    ),
    "other_stages": ("Remove All Stages but Training", "For online play through Polarity or Ember only. The other stages disappear from the stage select", False),
}


class _Asset(NamedTuple):
    """A texture or material that could be smaller."""

    entry: ue4_pak.Entry
    path: str
    texture: Optional[ue48_assets.Texture]  # None for a material


def _movies(game_dir: Path) -> List[Path]:
    folder = game_dir / "StreetFighterV" / "Content" / "Movies"
    stub = len(get_sfv_wmv_bytes())
    return [p for name in MOVIES if (p := folder / name).is_file() and p.stat().st_size > stub]


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "StreetFighterV" / "Content" / "Paks"


def _paks(game_dir: Path) -> List[Path]:
    return sorted(_paks_dir(game_dir).glob("pakchunk*.pak"))


def _full_path(pak: ue4_pak.Pak, e: ue4_pak.Entry) -> str:
    return "/" + (pak.mount.replace("../../../", "") + e.path).lower()


def _options_for(pak: ue4_pak.Pak, path: str) -> List[str]:
    """The options that remove a file."""
    return [
        o
        for o, pattern in FILES.items()
        if (o not in ("story", "gallery") or pak.path.name in MEDIA_PAKS) and pattern.search(path)
    ]


def _limit(path: str, options: Set[str]) -> Optional[int]:
    """The largest texture size the options leave this file, or None to leave it alone."""
    if _COSTUME_TEXTURE.search(path):
        if "mipdrop_chara_512" in options:
            return 512
        if "mipdrop_chara" in options:
            name = path.rsplit("/", 1)[-1]
            return _SKIN if "sss" in name and "normal" not in name else 1024
    elif _STAGE_TEXTURE.search(path) and "mipdrop_stages" in options:
        return 512
    return None


def _assets(pak: ue4_pak.Pak, skip: Set[str], pool: ThreadPoolExecutor) -> Iterator[_Asset]:
    """The textures and materials worth a look, judged from the first block of each file."""
    todo = [
        (e, path)
        for e in pak.entries
        if e.usz >= SMALLEST_MATERIAL and e.path not in skip and (path := _full_path(pak, e)).endswith(".uasset")
    ]

    def look(part: List[Tuple[ue4_pak.Entry, str]]) -> List[_Asset]:
        out = []
        with open(pak.path, "rb") as f:
            for e, path in part:
                head = pak.read_start(f, e)
                if ue48_assets.may_have_dx10(head):
                    out.append(_Asset(e, path, None))
                elif e.usz >= SMALLEST_TEXTURE and (_COSTUME_TEXTURE.search(path) or _STAGE_TEXTURE.search(path)):
                    try:
                        out.append(_Asset(e, path, ue48_assets.parse_texture(head)))
                    except ValueError:
                        pass
        return out

    for found in pool.map(look, [todo[i : i + 100] for i in range(0, len(todo), 100)]):
        yield from found


def _saving(a: _Asset, options: Set[str]) -> int:
    """About how much smaller the options make a texture, as stored."""
    limit = _limit(a.path, options)
    if a.texture is None or limit is None:
        return 0
    return ue48_assets.texture_saving(a.texture, limit) * a.entry.csz // a.entry.usz


def _job(a: _Asset, options: Set[str]) -> Optional[ue4_pak.Job]:
    change: Callable[[bytes], Optional[bytes]]
    if a.texture is None:
        if "shaders" not in options:
            return None
        change = ue48_assets.strip_dx10
    else:
        limit = _limit(a.path, options)
        if limit is None or not ue48_assets.texture_saving(a.texture, limit):
            return None
        change = lambda data: ue48_assets.limit_texture(data, limit)

    def job(read) -> Optional[ue4_pak.Files]:
        try:
            new = change(read(a.entry))
        except ValueError:  # an unusual layout: keep the file as it is
            return None
        return None if new is None else [(a.entry.path, new)]

    return job


def _rewrite(
    path: Path, game_dir: Path, options: Set[str], keep_backup: bool, pool: ThreadPoolExecutor, progress_cb: ProgressCb
) -> bool:
    pak = ue4_pak.Pak(path, SFV_AES_KEY)
    dropped = {e.path for e in pak.entries if options.intersection(_options_for(pak, _full_path(pak, e)))}
    jobs: Dict[str, Tuple[List[ue4_pak.Entry], ue4_pak.Job]] = {}
    if options - FILES.keys() - {"movies"}:
        for a in _assets(pak, dropped, pool):
            if job := _job(a, options):
                jobs[a.entry.path] = ([a.entry], job)
    if not dropped and not jobs:
        return False

    tmp = path.with_suffix(".pak.tmp")
    changed = pak.rewrite(tmp, jobs, dropped, progress_cb, jobs)
    if not dropped and not changed:
        tmp.unlink()
        return False
    # Raises if the index was not written properly.
    if len(ue4_pak.Pak(tmp, SFV_AES_KEY).entries) != len(pak.entries) - len(dropped):
        tmp.unlink()
        raise RuntimeError(f"{path.name} was not rewritten properly, so it was left as it was.")
    bak = game_dir / BACKUP_DIR / path.relative_to(game_dir)
    # A backup is of the archive as Steam installed it. If the current one is not our own
    # rewrite, Steam has updated it since and the old backup is of no use.
    if keep_backup and not (applied.is_marked(game_dir, "rewritten", path) and bak.exists()):
        bak.parent.mkdir(parents=True, exist_ok=True)
        sparse.move_file(path, bak)
    os.replace(tmp, path)
    applied.mark(game_dir, "rewritten", path)
    return True


class SFVModule(GameModule):
    id = "sfv"
    name = "Street Fighter V"
    app_id = "310950"
    dir_hints = ("StreetFighterV",)

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [game_dir / "StreetFighterV" / "Content"]

    def scan(self, game_dir: Path) -> ScanResult:
        stub = len(get_sfv_wmv_bytes())
        found: Dict[str, List[int]] = {o: [] for o in TEXTS}
        found["movies"] = [p.stat().st_size - stub for p in _movies(game_dir)]
        with ThreadPoolExecutor(gentle.workers()) as pool:
            for path in _paks(game_dir):
                try:
                    pak = ue4_pak.Pak(path, SFV_AES_KEY)
                except (OSError, ValueError):
                    continue
                for e in pak.entries:
                    if options := _options_for(pak, _full_path(pak, e)):
                        found[options[0]].append(e.end - e.off)
                for a in _assets(pak, set(), pool):
                    if a.texture is None:
                        found["shaders"].append(int(a.entry.csz * SHADER_SHARE))
                        continue
                    stage, normal, small = (
                        _saving(a, {o}) for o in ("mipdrop_stages", "mipdrop_chara", "mipdrop_chara_512")
                    )
                    # The 512 px option counts what it frees on top of the 1024 px one.
                    for option, size in (
                        ("mipdrop_stages", stage),
                        ("mipdrop_chara", normal),
                        ("mipdrop_chara_512", small - normal),
                    ):
                        if size > 0:
                            found[option].append(size)
        return ScanResult(
            dir_size_bytes(game_dir),
            [SlimOption(o, *TEXTS[o], sum(hits), len(hits)) for o, hits in found.items() if hits],
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        options = selected_ids & TEXTS.keys()
        before = dir_size_bytes(game_dir)
        did = False
        if "movies" in options:
            steps.begin(["movies"], progress_cb)
        for p in _movies(game_dir) if "movies" in options else []:
            if keep_backup:
                bak = game_dir / BACKUP_DIR / p.relative_to(game_dir)
                bak.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(p, bak)
            p.write_bytes(get_sfv_wmv_bytes())
            did = True
        if options - {"movies"}:
            steps.begin(options - {"movies"}, progress_cb)
            with ThreadPoolExecutor(gentle.workers()) as pool:
                for path, report in steps.by_size(progress_cb, _paks(game_dir)):
                    did |= _rewrite(path, game_dir, options, keep_backup, pool, report)
        if not did:
            return NOTHING
        after = dir_size_bytes(game_dir)
        return (
            f"Street Fighter V slimmed: {before / 1e9:.2f} GB -> {after / 1e9:.2f} GB "
            f"(saved {(before - after) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        if not self.has_backup(game_dir):
            return "No Street Fighter V backup found."
        return f"Restored {sparse.restore_tree(game_dir)} Street Fighter V files."
