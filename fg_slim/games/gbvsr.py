"""Granblue Fantasy Versus: Rising (UE 4.27 Pak v11) module for FG-Slim."""

from __future__ import annotations

import concurrent.futures
import os
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Set, Tuple

from fg_slim.core import gentle, silence, sparse, steps
from fg_slim.core.base import GameModule, PakBakMixin, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_mp4_bytes
from fg_slim.core.pak_io import OodleCodec, PakEntryMeta, PakReader, PakWriter, is_rewritten_entry
from fg_slim.core.steam import require_space_for
from fg_slim.core.texture_ops import (
    find_texconv,
    mipdrop_ubulk_texture,
    resize_ui_texture,
    stub_texture,
)

# BossChara and MobChara aren't only for the story: fighters call these characters in during their
# supers (Lowain's Yggdrasil, for one), so they stay.
STORY_PREFIXES = (
    "red/content/adv/",
    "red/content/map/rpg/",
    "red/content/ui/singlemode/",
)
FIGURE_PREFIXES = (
    "red/content/map/digitalfigure/",
    "red/content/digitalfigure/",
)
# Only the party game's own stages. The rest of AvatarBattle holds the online lobby (Lobby_PL, its
# scenery, avatar animations and sounds), which crashes the game when missing. That is the separate
# "lobbies" option, never picked by default.
GRAND_BRUISE_PREFIXES = (
    "red/content/avatarbattle/maps/battle/",
    "red/content/avatarbattle/maps/avatarstage/ab_shooting_",
)
LOBBY_PREFIX = "red/content/avatarbattle/"
OPTIONAL_UI_PREFIXES = (
    "red/content/ui/cmnui_tex/lri_note/",
    "red/content/ui/cmnui_tex/commandlist_description/",
    "red/content/ui/help_image/training/",
    "red/content/ui_gf1/cmnui_tex/glossary/",
    "red/content/ui_gf1/cmnui_tex/gallery/",
)

# The announcers. Many lines exist in one language only, and the game plays them in both.
NARRATION_PREFIX = "red/content/audio/narration/"
_LINK = re.compile(rb"/Game/[\x20-\x7e]+")
# Menu files with these draw a picture as a stretchable frame, or cut pieces out of it.
_FRAME_MARKS = (b"ESlateBrushDrawType::Box", b"ESlateBrushDrawType::Border", b"PaperSprite")

# These drop a part of the game, except for what the rest of it uses too.
MODES = {"story", "grand_bruise", "lobbies", "figure"}

# These have to unpack textures first.
NEEDS_UNPACKING = {"music_off", "ui_optional", "resize_ui", "resize_ui_bc1", "mipdrop_stages", "mipdrop_chara"}


def _is_safe_omit(path_lower: str) -> bool:
    return not ("mpc_" in path_lower or "parametercollection" in path_lower)


def _voice_language(pl: str) -> str:
    """The language a removable voice file belongs to, or ""."""
    if ("/voice/" in pl or "/audio/" in pl) and not pl.startswith(NARRATION_PREFIX):
        for lang in ("eng", "jpn"):
            if f"/{lang}/" in pl or f"_{lang}." in pl:
                return lang
    return ""


def _links(uasset: bytes) -> Set[str]:
    """The files another one uses, as lowercase paths without an extension."""
    return {"red/content/" + x[6:].decode("ascii").lower() for x in _LINK.findall(uasset)}


def _shared_voices(reader: PakReader, lang: str) -> Set[str]:
    """Voices in `lang` that the other language needs too: lines without a counterpart, and lines
    its files point to. Lowercase paths without an extension."""
    other = "eng" if lang == "jpn" else "jpn"
    ours: Dict[str, PakEntryMeta] = {}
    theirs: Dict[str, PakEntryMeta] = {}
    for m in reader.iter_entries():
        pl = m.path.lower()
        if pl.endswith(".uasset") and (found := _voice_language(pl)):
            (ours if found == lang else theirs)[pl[:-7]] = m

    def links(metas: Iterable[PakEntryMeta]) -> Set[str]:
        out: Set[str] = set()
        for m in sorted(metas, key=lambda m: m.offset):
            out |= _links(reader.read_entry_data(m))
        return out & ours.keys()

    def twin(base: str) -> str:
        return re.sub(f"_{lang}$", f"_{other}", base.replace(f"/{lang}/", f"/{other}/"))

    keep: Set[str] = set()
    new = {b for b in ours if twin(b) not in theirs} | links(theirs.values())
    while new:
        keep |= new
        new = links(ours[b] for b in new) - keep
    return keep


def _uses_borrowed(pl: str) -> bool:
    """Whether a file is part of fights, menus or lobbies, and may use files from another mode."""
    if pl.startswith(("red/content/chara/", "red/content/bosschara/", "red/content/mobchara/")):
        return "/common/effect/" in pl
    return pl.startswith((
        "red/content/map/battle/", "red/content/ui/", "red/content/ui_gf1/", LOBBY_PREFIX + "maps/avatarstage/",
    ))


def _borrowed(reader: PakReader, selected: Set[str]) -> Set[str]:
    """Files of a removed mode that something else shows too, such as the clouds of a stage.
    Lowercase paths without an extension."""
    gone: Dict[str, PakEntryMeta] = {}
    users: List[PakEntryMeta] = []
    for m in reader.iter_entries():
        pl = m.path.lower()
        if not pl.endswith((".uasset", ".umap")):
            continue
        if _classify(m.path, selected & MODES) == "omit":
            # The photo studio's own menus are no reason to keep parts of it.
            if not pl.startswith(FIGURE_PREFIXES):
                gone[pl.rsplit(".", 1)[0]] = m
        elif _uses_borrowed(pl):
            users.append(m)
    keep: Set[str] = set()
    new = users if gone else []
    while new:
        found: Set[str] = set()
        for m in sorted(new, key=lambda m: m.offset):
            found |= _links(reader.read_entry_data(m)) & gone.keys()
        found -= keep
        keep |= found
        new = [gone[b] for b in found]
    return keep


def _framed_pictures(reader: PakReader) -> Set[str]:
    """Menu pictures whose size in pixels sets how they are drawn, so they can't be shrunk."""
    out: Set[str] = set()
    metas = [
        m for m in reader.iter_entries()
        if m.path.lower().endswith(".uasset") and m.uncomp_size < 4_000_000
        and m.path.lower().startswith(("red/content/ui/", "red/content/ui_gf1/", LOBBY_PREFIX))
    ]
    for m in sorted(metas, key=lambda m: m.offset):
        data = reader.read_entry_data(m)
        if any(mark in data for mark in _FRAME_MARKS):
            out |= _links(data)
    return out


def _is_song(m: PakEntryMeta) -> bool:
    """A song that still has its sound (a silent one packs to a fraction of its size). The story's
    ending song is stored in another way and stays."""
    pl = m.path.lower()
    return (
        pl.startswith("red/content/audio/bgm/") or (pl.startswith("red/content/audio/minigame/") and "bgm" in pl)
    ) and pl.endswith(".uexp") and "bgm_rpg_ending_gbvs2" not in pl and m.uncomp_size > 32768 and m.comp_size * 4 > m.uncomp_size


def _silent_song(uexp: bytes) -> bytes:
    at = uexp.find(b"OggS")
    return (silence.ogg(uexp, at) if at >= 0 else None) or uexp


def _quality_category(path_lower: str) -> str:
    """The picture-quality option a texture belongs to, or ""."""
    if path_lower.startswith(("red/content/ui/", "red/content/ui_gf1/")):
        # Files here may have been stubbed instead, which says nothing about resizing.
        return "" if path_lower.startswith(OPTIONAL_UI_PREFIXES) else "resize_ui"
    if path_lower.startswith("red/content/map/battle/"):
        return "mipdrop_stages"
    if path_lower.startswith("red/content/chara/"):
        return "mipdrop_chara"
    return ""


def _applied_quality_options(reader: PakReader) -> Set[str]:
    """Picture-quality options already applied to this pak.

    Each one processes its whole category at once, so one rewritten texture is enough.
    Offering them again would halve the same textures a second time.
    """
    return {
        cat
        for m in reader.iter_entries()
        if m.path.lower().endswith(".uasset")
        and (cat := _quality_category(m.path.lower()))
        and is_rewritten_entry(m)
    }


def _seconds(act: str, parts: Iterable[PakEntryMeta]) -> float:
    """Roughly how long files take to go into the new archive, so the time left can be told."""
    parts = list(parts)
    packed, size = sum(m.comp_size for m in parts), sum(m.uncomp_size for m in parts)
    copied = 40e-6 * len(parts) + packed / 450e6
    if act == "stub_mp4":
        return 40e-6
    if act == "silence":
        return size / 118e6
    if act == "stub_ui":
        return size / 350e6
    if act in ("mipdrop", "resize_ui") and any(is_rewritten_entry(m) for m in parts if m.path.lower().endswith(".uasset")):
        return copied
    if act == "mipdrop" and any(m.path.lower().endswith(".ubulk") for m in parts):
        return size / 170e6
    if act == "resize_ui":
        return size / 400e6  # only reading them, see `_resize_seconds`
    return copied


def _resize_seconds(size: int) -> float:
    """The same for making one picture smaller, which most small ones don't need."""
    # The packer used on Linux is about three times as fast as texconv.
    rate, most = (0.22, 1.5) if sys.platform == "win32" else (0.07, 0.5)
    one = 0.002 if size < 200_000 else min(most, rate * size / 1e6)
    return one / gentle.workers()


def _classify(path: str, selected: Set[str]) -> str:
    pl = path.lower()
    if pl.endswith(".mp4"):
        if "movies_cmd" in selected and pl.startswith("red/content/movies/cmd_steam/"):
            return "stub_mp4"
        if "movies_story" in selected and (
            pl.startswith("red/content/movies/adv_steam/")
            or (pl.count("/") == 3 and pl.startswith("red/content/movies/"))
        ):
            return "stub_mp4"

    if "story" in selected and pl.startswith(STORY_PREFIXES):
        return "omit" if _is_safe_omit(pl) else "keep"
    if "grand_bruise" in selected and pl.startswith(GRAND_BRUISE_PREFIXES):
        return "omit" if _is_safe_omit(pl) else "keep"
    if "lobbies" in selected and pl.startswith(LOBBY_PREFIX) and not pl.startswith(GRAND_BRUISE_PREFIXES):
        return "omit" if _is_safe_omit(pl) else "keep"
    if "figure" in selected and pl.startswith(FIGURE_PREFIXES):
        return "omit" if _is_safe_omit(pl) else "keep"
    if "partner_navi" in selected and pl.startswith("red/content/audio/praisenavi/"):
        return "omit"

    if (lang := _voice_language(pl)) and f"voice_{lang}" in selected:
        return "omit"

    if "ui_optional" in selected and pl.startswith(OPTIONAL_UI_PREFIXES):
        if pl.endswith((".uasset", ".uexp", ".ubulk")):
            return "stub_ui"

    if ("resize_ui" in selected or "resize_ui_bc1" in selected) and (
        pl.startswith("red/content/ui/") or pl.startswith("red/content/ui_gf1/")
    ):
        if pl.endswith((".uasset", ".uexp")):
            return "resize_ui"

    if "mipdrop_stages" in selected and pl.startswith("red/content/map/battle/"):
        if pl.endswith((".uasset", ".uexp", ".ubulk")):
            return "mipdrop"
    if "mipdrop_chara" in selected and pl.startswith("red/content/chara/"):
        if pl.endswith((".uasset", ".uexp", ".ubulk")):
            return "mipdrop"

    return "keep"


class GBVSRModule(PakBakMixin, GameModule):
    id = "gbvsr"
    name = "Granblue Fantasy Versus: Rising"
    app_id = "2157560"
    dir_hints = ("Granblue Fantasy Versus Rising",)
    launch_options_note = "-fileopenlog"
    uses_oodle = True

    def _pak_path(self, game_dir: Path) -> Path:
        return game_dir / "RED" / "Content" / "Paks" / "pakchunk0-WindowsNoEditor.pak"

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [self._pak_path(game_dir)]

    def scan(self, game_dir: Path) -> ScanResult:
        pak = self._pak_path(game_dir)
        if not pak.is_file():
            return ScanResult(0, [], "pakchunk0-WindowsNoEditor.pak not found.")

        all_ids = {
            "story", "movies_cmd", "movies_story", "grand_bruise", "figure",
            "partner_navi", "ui_optional", "voice_eng", "voice_jpn",
            "resize_ui", "mipdrop_stages", "mipdrop_chara",
        }
        sizes: Dict[str, int] = defaultdict(int)
        counts: Dict[str, int] = defaultdict(int)

        voices: Dict[str, Dict[str, int]] = {"eng": defaultdict(int), "jpn": defaultdict(int)}
        with PakReader(pak) as r:
            applied = _applied_quality_options(r)
            for m in r.iter_entries():
                pl = m.path.lower()
                if pl.endswith(".mp4") and m.comp_size > 10_000:
                    if pl.startswith("red/content/movies/cmd_steam/"):
                        sizes["movies_cmd"] += m.comp_size; counts["movies_cmd"] += 1
                    elif pl.startswith("red/content/movies/adv_steam/") or (pl.count("/") == 3 and pl.startswith("red/content/movies/")):
                        sizes["movies_story"] += m.comp_size; counts["movies_story"] += 1
                elif pl.startswith(STORY_PREFIXES) and _is_safe_omit(pl):
                    sizes["story"] += m.comp_size; counts["story"] += 1
                elif pl.startswith(GRAND_BRUISE_PREFIXES) and _is_safe_omit(pl):
                    sizes["grand_bruise"] += m.comp_size; counts["grand_bruise"] += 1
                elif pl.startswith(LOBBY_PREFIX) and _is_safe_omit(pl):
                    sizes["lobbies"] += m.comp_size; counts["lobbies"] += 1
                elif pl.startswith(FIGURE_PREFIXES) and _is_safe_omit(pl):
                    sizes["figure"] += m.comp_size; counts["figure"] += 1
                elif pl.startswith("red/content/audio/praisenavi/"):
                    sizes["partner_navi"] += m.comp_size; counts["partner_navi"] += 1
                elif pl.startswith(OPTIONAL_UI_PREFIXES) and pl.endswith((".uasset", ".uexp", ".ubulk")):
                    if m.comp_size > 2000 or not pl.endswith(".uexp"):
                        sizes["ui_optional"] += m.comp_size; counts["ui_optional"] += 1
                elif (pl.startswith("red/content/ui/") or pl.startswith("red/content/ui_gf1/")) and pl.endswith((".uasset", ".uexp")):
                    sizes["resize_ui"] += int(m.comp_size * 0.68); counts["resize_ui"] += 1
                elif pl.startswith("red/content/map/battle/") and pl.endswith((".uasset", ".uexp", ".ubulk")):
                    sizes["mipdrop_stages"] += int(m.comp_size * 0.65); counts["mipdrop_stages"] += 1
                elif pl.startswith("red/content/chara/") and pl.endswith((".uasset", ".uexp", ".ubulk")):
                    sizes["mipdrop_chara"] += int(m.comp_size * 0.65); counts["mipdrop_chara"] += 1

                if _is_song(m):
                    sizes["music_off"] += int(m.comp_size * 0.97); counts["music_off"] += 1

                if lang := _voice_language(pl):
                    voices[lang][pl.rsplit(".", 1)[0]] += m.comp_size

        # What stays because both languages need it is a few MB; don't offer just that.
        # With one language gone, the other is the only one left and isn't offered either.
        if all(sum(files.values()) > 20_000_000 for files in voices.values()):
            for lang, files in voices.items():
                sizes[f"voice_{lang}"], counts[f"voice_{lang}"] = sum(files.values()), len(files)

        for cat in applied:
            sizes[cat] = counts[cat] = 0

        options = [
            SlimOption("story", "Remove Story / RPG Mode", "Adv, Map/RPG, SingleMode (keeps what fights use too)", True, sizes["story"], counts["story"]),
            SlimOption("movies_cmd", "Stub Command List Movies", "Replace CMD_Steam .mp4 previews with 2 KB black stub", True, sizes["movies_cmd"], counts["movies_cmd"]),
            SlimOption("movies_story", "Stub Story & Opening Movies", "Replace ADV_Steam & Opening .mp4 with 2 KB black stub", True, sizes["movies_story"], counts["movies_story"]),
            SlimOption("grand_bruise", "Remove Grand Bruise Legends", "Party game stages (keeps the online lobby, which shares the AvatarBattle folder)", True, sizes["grand_bruise"], counts["grand_bruise"]),
            SlimOption("lobbies", "Remove Online Lobbies", "The rest of AvatarBattle. Only for ranked and casual players: opening a lobby or Grand Bruise crashes the game", False, sizes["lobbies"], counts["lobbies"]),
            SlimOption("figure", "Remove Digital Figure Studio", "DigitalFigure maps & assets", True, sizes["figure"], counts["figure"]),
            SlimOption("ui_optional", "Stub Optional UI Art", "Lyria's Journal, Help, Glossary, Gallery, CmdList screenshots", True, sizes["ui_optional"], counts["ui_optional"]),
            SlimOption("resize_ui", "Resize 4K UI Textures (50% BC7)", "Downscale large inline BC7 UI textures by 50%", True, sizes["resize_ui"], counts["resize_ui"]),
            SlimOption("resize_ui_bc1", "Use BC1 for Opaque Resized UI", "Extra ~25% savings on opaque UI textures", False, int(sizes["resize_ui"] * 0.1), 0),
            SlimOption("mipdrop_stages", "Drop Top Mip on Battle Stages", "Halve .ubulk resolution on Map/Battle (no re-encode)", True, sizes["mipdrop_stages"], counts["mipdrop_stages"]),
            SlimOption("mipdrop_chara", "Drop Top Mip on Fighters", "Halve .ubulk resolution on Chara (ultra-slim)", False, sizes["mipdrop_chara"], counts["mipdrop_chara"]),
            SlimOption("partner_navi", "Remove Partner Commentary", "Audio/PraiseNavi", False, sizes["partner_navi"], counts["partner_navi"]),
            SlimOption("voice_eng", "Remove English Voices", "Drop ENG voices; the announcers stay", False, sizes["voice_eng"], counts["voice_eng"], aggressive=False),
            SlimOption("voice_jpn", "Remove Japanese Voices", "Drop JPN voices; the announcers stay", False, sizes["voice_jpn"], counts["voice_jpn"]),
            SlimOption("music_off", "Remove Music", "Every song in Audio/BGM plays as silence", False, sizes["music_off"], counts["music_off"]),
        ]
        usable = OodleCodec().available
        return ScanResult(
            pak.stat().st_size,
            [o for o in options if o.size_bytes > 0 and (usable or o.id not in NEEDS_UNPACKING)],
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        pak = self._pak_path(game_dir)
        require_space_for(pak)
        if selected_ids & {"resize_ui", "resize_ui_bc1"}:
            import texture2ddecoder  # noqa: F401  Better to fail here than to skip every picture later.
        tmp = pak.with_suffix(".pak.new")
        orig_bytes = pak.stat().st_size
        texconv = find_texconv()
        oodle = OodleCodec()
        dummy_mp4 = get_dummy_mp4_bytes() if ("movies_cmd" in selected_ids or "movies_story" in selected_ids) else b""
        bc1_opaque = "resize_ui_bc1" in selected_ids

        steps.begin(selected_ids, progress_cb)  # one new archive with every change in it
        with PakReader(pak, oodle=oodle) as reader:
            groups: Dict[str, Dict[str, PakEntryMeta]] = defaultdict(dict)
            group_act: Dict[str, str] = {}
            passthrough: List[Tuple[str, PakEntryMeta, str]] = []

            keep: Set[str] = set()
            langs = [x for x in ("eng", "jpn") if f"voice_{x}" in selected_ids]
            if len(langs) == 1:
                keep |= _shared_voices(reader, langs[0])
            borrowed = _borrowed(reader, selected_ids)
            framed = _framed_pictures(reader) if selected_ids & {"resize_ui", "resize_ui_bc1"} else set()

            for m in reader.iter_entries():
                act = _classify(m.path, selected_ids)
                base = m.path.lower().rsplit(".", 1)[0]
                if (act == "omit" and base in keep and _voice_language(m.path.lower())
                        and _classify(m.path, selected_ids - {"voice_eng", "voice_jpn"}) != "omit"):
                    act = "keep"
                elif act == "omit" and base in borrowed:
                    act = _classify(m.path, selected_ids - MODES)
                elif act == "resize_ui" and base in framed:
                    act = "keep"
                if act == "keep" and "music_off" in selected_ids and _is_song(m):
                    act = "silence"
                if act == "omit":
                    continue
                if act in ("stub_ui", "resize_ui", "mipdrop"):
                    base, ext = m.path.rsplit(".", 1)
                    groups[base][f".{ext.lower()}"] = m
                    group_act[base] = act
                else:
                    passthrough.append((m.path, m, act))

            total = len(passthrough) + len(groups)
            done = 0
            spent = sum(_seconds(act, [m]) for _, m, act in passthrough)
            spent += sum(_seconds(group_act[b], parts.values()) for b, parts in groups.items())
            resizing = sum(
                _resize_seconds(parts[".uexp"].uncomp_size)
                for b, parts in groups.items()
                if group_act[b] == "resize_ui" and texconv and parts.keys() >= {".uasset", ".uexp"}
                and not is_rewritten_entry(parts[".uasset"])
            )
            first, whole, spent = spent or 1.0, spent + resizing or 1.0, 0.0
            writer = PakWriter(tmp, mount_point=reader.mount_point, path_hash_seed=reader.path_hash_seed, oodle=oodle)
            resize_queue = []

            for path, m, act in passthrough:
                if act == "stub_mp4":
                    writer.write_new_entry(path, dummy_mp4, compress=False)
                elif act == "silence":
                    writer.write_new_entry(path, _silent_song(reader.read_entry_data(m)), compress=True)
                else:
                    writer.write_raw_entry(path, reader.read_raw_entry_slice(m), m)
                done += 1
                spent += _seconds(act, [m])
                if progress_cb and (done & 0x3FF) == 0:
                    steps.worked(spent / first, spent / whole)
                    progress_cb(done, total, path.rsplit("/", 1)[-1])

            for base, parts in groups.items():
                act = group_act[base]
                if progress_cb and (done & 0x3F) == 0:
                    steps.worked(spent / first, spent / whole)
                    progress_cb(done, total, base.rsplit("/", 1)[-1])
                spent += _seconds(act, parts.values())
                if ".uasset" not in parts or ".uexp" not in parts:
                    for m in parts.values():
                        writer.write_raw_entry(m.path, reader.read_raw_entry_slice(m), m)
                    done += 1
                    continue

                # Never lower the quality of the same texture twice.
                if act in ("resize_ui", "mipdrop") and is_rewritten_entry(parts[".uasset"]):
                    for m in parts.values():
                        writer.write_raw_entry(m.path, reader.read_raw_entry_slice(m), m)
                    done += 1
                    continue

                if act == "stub_ui":
                    ua = reader.read_entry_data(parts[".uasset"])
                    ux = reader.read_entry_data(parts[".uexp"])
                    ub = reader.read_entry_data(parts[".ubulk"]) if ".ubulk" in parts else None
                    res = stub_texture(ua, ux, ub)
                    if res is None:
                        for m in parts.values():
                            writer.write_raw_entry(m.path, reader.read_raw_entry_slice(m), m)
                    else:
                        nu, nx, nb = res
                        writer.write_new_entry(parts[".uasset"].path, nu, compress=True)
                        writer.write_new_entry(parts[".uexp"].path, nx, compress=True)
                        if ".ubulk" in parts and nb is not None:
                            writer.write_new_entry(parts[".ubulk"].path, nb, compress=False)
                    done += 1
                elif act == "mipdrop":
                    if ".ubulk" not in parts:
                        for m in parts.values():
                            writer.write_raw_entry(m.path, reader.read_raw_entry_slice(m), m)
                        done += 1
                        continue
                    ua = reader.read_entry_data(parts[".uasset"])
                    ux = reader.read_entry_data(parts[".uexp"])
                    ub = reader.read_entry_data(parts[".ubulk"])
                    res = mipdrop_ubulk_texture(ua, ux, ub, drop_mips=1, min_dim=256)
                    if res is None:
                        for m in parts.values():
                            writer.write_raw_entry(m.path, reader.read_raw_entry_slice(m), m)
                    else:
                        nu, nx, nb = res
                        writer.write_new_entry(parts[".uasset"].path, nu, compress=True)
                        writer.write_new_entry(parts[".uexp"].path, nx, compress=True)
                        if nb is not None:
                            writer.write_new_entry(parts[".ubulk"].path, nb, compress=True)
                    done += 1
                elif act == "resize_ui":
                    ua = reader.read_entry_data(parts[".uasset"])
                    ux = reader.read_entry_data(parts[".uexp"])
                    resize_queue.append((base, parts, ua, ux))

            if resize_queue and texconv:
                steps.begin(selected_ids & {"resize_ui", "resize_ui_bc1"}, progress_cb)
                spent, resizing = 0.0, resizing or 1.0
                with concurrent.futures.ThreadPoolExecutor(gentle.workers()) as pool:
                    futs = {
                        pool.submit(resize_ui_texture, ua, ux, 0.5, 1024, bc1_opaque, texconv): parts
                        for _, parts, ua, ux in resize_queue
                    }
                    for n, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                        parts = futs[fut]
                        spent += _resize_seconds(parts[".uexp"].uncomp_size)
                        try:
                            res = fut.result()
                        except Exception:
                            res = None
                        if res is None:
                            for m in parts.values():
                                writer.write_raw_entry(m.path, reader.read_raw_entry_slice(m), m)
                        else:
                            nu, nx = res
                            writer.write_new_entry(parts[".uasset"].path, nu, compress=True)
                            writer.write_new_entry(parts[".uexp"].path, nx, compress=True)
                        done += 1
                        if progress_cb and (n & 0xF) == 0:
                            steps.worked(spent / resizing, (first + spent) / whole)
                            progress_cb(n, len(futs), parts[".uasset"].path.rsplit("/", 1)[-1])

            writer.finalize()

        bak = self._bak_path(game_dir)
        if keep_backup and not bak.exists():
            bak.parent.mkdir(parents=True, exist_ok=True)
            sparse.move_file(pak, bak)
        os.replace(tmp, pak)

        sig = pak.with_suffix(".sig")
        if sig.is_file():
            bdir = game_dir / "_fg_slim_backup"
            bdir.mkdir(parents=True, exist_ok=True)
            if not (bdir / sig.name).exists():
                shutil.move(str(sig), str(bdir / sig.name))
            else:
                sig.unlink()

        new_bytes = pak.stat().st_size
        return f"GBVSR slimmed: {orig_bytes/1e9:.2f} GB -> {new_bytes/1e9:.2f} GB (saved {(orig_bytes-new_bytes)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        pak = self._pak_path(game_dir)
        bak = self._bak_path(game_dir)
        if not bak.is_file():
            return "No pakchunk0-WindowsNoEditor.pak.bak found; use Steam Verify Integrity."
        sparse.move_file(bak, pak)
        sig_bak = game_dir / "_fg_slim_backup" / "pakchunk0-WindowsNoEditor.sig"
        if sig_bak.is_file():
            shutil.move(str(sig_bak), str(pak.with_suffix(".sig")))
        return "Restored original GBVSR pak and sig."
