"""SAMURAI SHODOWN (UE4 Pak v7, AES-encrypted) module for FG-Slim.

Supports:
  - Replacing Story/Prologue/Epilogue/Interlude/Ending .mp4 movies inside pakchunk0 with a 2 KB
    black clip, keeping opening.mp4 and the SNK logo.
  - Compressing both archives with the engine's own zlib (the game ships with nothing compressed)
    and storing identical files once. Lossless.
  - Optional smaller textures: fighters keep 2048 px color / 1024 px detail maps, the rest 1024 / 512.
  - Removing loose .pdb debug symbol files (~0.39 GB).
  - Optional removal of the menu languages other than English.
  - Full reversible backup & restore in _fg_slim_backup/.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Set, Tuple

from fg_slim.core import applied, silence, sparse, steps, ue4_pak
from fg_slim.core.base import GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_mp4_bytes
from fg_slim.core.steam import dir_size_bytes

SAMSHO_AES_KEY = bytes.fromhex("DD65CE67FB67735547E32B3BB63FB97C6834EDCBA8359E7AE4CC1ADBCB9597B0")
TARGET_PAKS = ("pakchunk0-WindowsNoEditor.pak", "pakchunk1-WindowsNoEditor.pak")
# Endings of the names of normal and shine maps; anything stored as BC5 is a normal map too.
DETAIL_MAPS = {"NOR", "N", "RMB", "SPE", "R", "MRO", "MS", "AO"}
PACK_SAVING = 0.45  # share of the uncompressed models, animations and textures
TEXTURE_SAVING = 0.4  # share of the .ubulk data, after compression


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "SamuraiShodown" / "Content" / "Paks"


def _paks(game_dir: Path) -> List[Path]:
    return [p for name in TARGET_PAKS if (p := _paks_dir(game_dir) / name).is_file()]


def _movies(pak: ue4_pak.Pak) -> List[ue4_pak.Entry]:
    stub = len(get_dummy_mp4_bytes())
    return [
        e
        for e in pak.entries
        if (fl := e.path.lower()).endswith(".mp4") and "opening" not in fl and "soundlogo" not in fl and e.usz > stub
    ]


def _other_languages(pak: ue4_pak.Pak) -> List[ue4_pak.Entry]:
    return [e for e in pak.entries if "/L10N/" in e.path and "/L10N/en-US/" not in e.path]


def _music(pak: ue4_pak.Pak) -> List[ue4_pak.Entry]:
    """The songs that still have their sound: what the bgm sound banks play, and long stereo
    recordings that no bank plays at all."""
    clips = {}
    songs: Set[str] = set()
    known: Set[str] = set()
    out = []
    with open(pak.path, "rb") as f:
        for e in pak.entries:
            folder, _, name = e.path.rpartition("/")
            if "/WwiseAudio/Windows" not in folder:
                continue
            if name.endswith(".wem"):
                clips[name[:-4]] = e
            elif name.endswith(".txt"):  # Wwise's own list of what is in a bank
                raw = pak.read(f, e)
                text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "latin-1")
                ids = {part[1] for line in text.splitlines() if len(part := line.split("\t")) > 2}
                known |= ids
                if name.lower().startswith("bgm"):
                    songs |= ids
        for clip, e in clips.items():
            if e.usz < 1_000_000 or (e.cm and e.csz * 20 < e.usz) or (clip in known and clip not in songs):
                continue
            head = silence.parse_wem(pak.read(f, e)[:512], e.usz)
            if head and head.channels > 1 and (clip in songs or head.seconds >= 45):
                out.append(e)
    return out if known else []


def _packable(pak: ue4_pak.Pak) -> List[ue4_pak.Entry]:
    return [e for e in pak.entries if e.path.endswith((".uexp", ".ubulk")) and not e.cm and e.usz > 65536]


def _texture_max(path: str, fmt: str) -> int:
    detail = fmt == "PF_BC5" or path[:-5].rsplit("_", 1)[-1] in DETAIL_MAPS
    return (1024 if detail else 2048) if "/Character/" in path else (512 if detail else 1024)


def _file_jobs(
    pak: ue4_pak.Pak, skip: Set[str], textures: bool, pack: bool
) -> Dict[str, Tuple[List[ue4_pak.Entry], ue4_pak.Job]]:
    by_path = {e.path: e for e in pak.entries}
    jobs: Dict[str, Tuple[List[ue4_pak.Entry], ue4_pak.Job]] = {}
    taken = set(skip)

    def shrink(read, es):
        ua, ux, ub = es
        uexp = read(ux)
        t = ue4_pak.parse_texture(uexp, wide=True)
        if t is not None:
            asset, bulk = read(ua), read(ub) if ub else b""
            new = ue4_pak.drop_mips(asset, uexp, bulk, _texture_max(ux.path, t.format), wide=True)
            if new is not None:
                return [(e.path, d) for e, d in zip(es, new) if e and d]
        return repack(read, [e for e in es if e])

    def repack(read, es):
        return [(e.path, read(e)) for e in es] if pack else None

    if textures:
        for ux in pak.entries:
            ua, ub = by_path.get(ux.path[:-5] + ".uasset"), by_path.get(ux.path[:-5] + ".ubulk")
            if not ux.path.endswith(".uexp") or ua is None or ux.path in taken or (ub is None and ux.usz < 300_000):
                continue
            group = (ua, ux, ub)
            jobs[ua.path] = ([e for e in group if e], lambda read, g=group: shrink(read, g))
            taken.update(e.path for e in group if e)
    if pack:
        for e in pak.entries:
            if e.path not in taken and not e.cm and e.usz > 2048 and not e.path.endswith(".mp4"):
                jobs[e.path] = ([e], lambda read, e=e: repack(read, [e]))
    return jobs


def _rewrite(path: Path, game_dir: Path, selected: Set[str], keep_backup: bool, progress_cb: ProgressCb) -> bool:
    pak = ue4_pak.Pak(path, SAMSHO_AES_KEY)
    dropped = {e.path for e in _other_languages(pak)} if "l10n" in selected else set()
    movies = _movies(pak) if "movies" in selected else []
    had_textures = applied.is_marked(game_dir, "mipdrop_textures", path)
    textures = "mipdrop_textures" in selected and not had_textures
    pack = "compact" in selected and bool(_packable(pak)) and not applied.is_marked(game_dir, "compact", path)
    # An archive that was compressed before stays that way.
    had_pack = applied.is_marked(game_dir, "compact", path)
    songs = _music(pak) if "music_off" in selected else []
    if not (dropped or movies or textures or pack or songs):
        return False

    jobs = _file_jobs(pak, dropped, textures, pack or had_pack)
    stub = get_dummy_mp4_bytes()
    for e in movies:
        jobs[e.path] = ([e], lambda _read, e=e: [(e.path, stub)])
    for e in songs:
        jobs[e.path] = ([e], lambda read, e=e: [(e.path, silence.wem(d := read(e)) or d)])
    tmp = path.with_suffix(".pak.tmp")
    pak.rewrite(tmp, jobs, dropped, progress_cb, [e.path for e in movies + songs])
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
    if pack or had_pack:
        applied.mark(game_dir, "compact", path)
    return True


def _find_pdbs(game_dir: Path) -> List[Path]:
    return [p for p in game_dir.rglob("*.pdb") if "_fg_slim_backup" not in p.parts and p.is_file()]


class SamShoModule(GameModule):
    id = "samsho"
    name = "SAMURAI SHODOWN"
    app_id = "1342260"
    dir_hints = ("SamuraiShodown",)
    launch_options_note = ""

    def scan(self, game_dir: Path) -> ScanResult:
        found: Dict[str, List[int]] = {k: [] for k in ("movies", "compact", "mipdrop_textures", "l10n", "music_off")}
        for path in _paks(game_dir):
            try:
                pak = ue4_pak.Pak(path, SAMSHO_AES_KEY)
            except (OSError, ValueError):
                continue
            found["movies"] += [e.csz for e in _movies(pak)]
            found["l10n"] += [e.csz for e in _other_languages(pak)]
            found["music_off"] += [e.csz for e in _music(pak)]
            if not applied.is_marked(game_dir, "compact", path):
                found["compact"] += [int(e.csz * PACK_SAVING) for e in _packable(pak)]
            if not applied.is_marked(game_dir, "mipdrop_textures", path):
                bulks = [e for e in pak.entries if e.path.endswith(".ubulk")]
                found["mipdrop_textures"] += [int(e.csz * TEXTURE_SAVING) for e in bulks]
        found["debug_pdbs"] = [p.stat().st_size for p in _find_pdbs(game_dir)]

        opts = [
            SlimOption(key, label, text, on, sum(found[key]), len(found[key]), aggressive=aggressive)
            for key, label, text, on, aggressive in (
                (
                    "movies",
                    "Remove Story/Prologue/Ending MP4 Movies",
                    "Story movies become a short black clip (keeps the opening & SNK logo)",
                    True,
                    False,
                ),
                (
                    "compact",
                    "Compress Game Archives (Lossless)",
                    "Compresses the archives the way Unreal supports and stores identical files once",
                    True,
                    False,
                ),
                (
                    "mipdrop_textures",
                    "Smaller Textures (Aggressive)",
                    "Fighters keep textures up to 2048 px, everything else up to 1024 px; no re-encoding",
                    False,
                    True,
                ),
                (
                    "l10n",
                    "Remove Other Menu Languages",
                    "Removes the translated menu pictures and text of every language but English",
                    False,
                    True,
                ),
                (
                    "music_off",
                    "Remove Music",
                    "Every song plays as silence",
                    False,
                    True,
                ),
                (
                    "debug_pdbs",
                    "Remove Debug Symbol Files (.pdb)",
                    "Removes loose Unreal Engine .pdb debug symbol files",
                    True,
                    False,
                ),
            )
            if found[key]
        ]
        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE4 Pak v7. Recommended removes story movies & PDBs and compresses; Aggressive shrinks textures.",
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        orig_total = dir_size_bytes(game_dir)
        did = False
        if "debug_pdbs" in selected_ids:
            steps.begin(["debug_pdbs"], progress_cb)
            for p in _find_pdbs(game_dir):
                did = True
                dst = game_dir / "_fg_slim_backup" / p.relative_to(game_dir)
                if keep_backup and not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    sparse.move_file(p, dst)
                else:
                    p.unlink()
        steps.begin(selected_ids - {"debug_pdbs"}, progress_cb)
        for path, report in steps.by_size(progress_cb, _paks(game_dir)):
            did |= _rewrite(path, game_dir, selected_ids, keep_backup, report)
        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return (
            f"Samurai Shodown slimmed: {orig_total / 1e9:.2f} GB -> "
            f"{new_total / 1e9:.2f} GB (saved {(orig_total - new_total) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        if not (game_dir / "_fg_slim_backup").is_dir():
            return "No Samurai Shodown backup found."
        return f"Restored {sparse.restore_tree(game_dir)} Samurai Shodown files."
