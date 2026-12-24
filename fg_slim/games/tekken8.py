"""TEKKEN 8 (UE5 IoStore + loose CRIWARE .usm movies) module for FG-Slim.

Supports:
  - Stubbing loose Story / YellowBook / StoryDLC / StoryChapterSelect / StoryTournament /
    BlackPen .usm movies (~28.15 GB).
  - Stubbing loose CharEpisode .usm ending movies (~12.40 GB, 67 files).
  - Stubbing loose Gallery digest & TAM (Arcade Quest) .usm movies (~3.03 GB).
  - Keeps StartUp/Mov_UI_SU_OPmovie.usm intact (required by Tekken 8's boot movie player).
  - Freeing empty padding inside the IoStore containers (~11.7 GB, lossless).
  - Freeing data in base containers that a _P patch container replaces (~4.8 GB, lossless).
  - Capping the size of fighter, stage and lobby textures (in place, no re-encoding).
  - Full reversible backup & restore in _fg_slim_backup/ (zero extra space via rename).
"""

from __future__ import annotations

import bisect
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Set

from fg_slim.core import iostore, iostore_textures, sparse
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.pak_io import find_oodle_dll
from fg_slim.core.steam import dir_size_bytes

STORY_DIRS = (
    "Story",
    "StoryDLC",
    "StoryChapterSelect",
    "StoryTournament",
    "YellowBook",
    "BlackPen",
)
EPISODE_DIRS = ("CharEpisode",)
GALLERY_DIRS = ("Gallery", "TAM")


# Option id -> largest texture side that is kept.
TEXTURE_CAPS = {"textures_1024": 1024, "textures_512": 512}
TEXTURE_DIRS = (
    "Polaris/Content/Character/",
    "Polaris/Content/Stage/",
    "Polaris/Content/Lobby/",
    "Polaris/Content/TrueArcadeMode/",
    "Polaris/Content/Demo/",
    "Polaris/Content/Environment/",
)
# Some large textures can't be trimmed, so a little always seems to be left.
WORTH_TRIMMING = 3_000_000_000
_TABLES = "iostore_tables.json"


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "Polaris" / "Content" / "Paks"


def _sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _load_tables(game_dir: Path) -> Dict[str, List[str]]:
    try:
        return json.loads((game_dir / BACKUP_DIR / _TABLES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember_table(game_dir: Path, utoc: Path) -> None:
    """Note which version of a container the backup belongs to."""
    known = _load_tables(game_dir)
    seen = known.setdefault(utoc.stem, [])
    if (h := _sha1(utoc)) not in seen:
        seen.append(h)
    path = game_dir / BACKUP_DIR / _TABLES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(known), encoding="utf-8")


def _drop_stale_backups(game_dir: Path) -> int:
    """Remove container backups from before a game update; restoring them would break the game."""
    pdir = _paks_dir(game_dir)
    bdir = game_dir / BACKUP_DIR / pdir.relative_to(game_dir)
    stale = 0
    known = _load_tables(game_dir)
    for name, seen in list(known.items()):
        utoc = pdir / f"{name}.utoc"
        if utoc.is_file() and _sha1(utoc) in seen:
            continue
        for p in [bdir / utoc.name, *bdir.glob(f"{name}.ucas.ranges*")]:
            p.unlink(missing_ok=True)
        del known[name]
        stale += 1
    if stale:
        (game_dir / BACKUP_DIR / _TABLES).write_text(json.dumps(known), encoding="utf-8")
    return stale


def _wants_texture(name: str) -> bool:
    return name.startswith(TEXTURE_DIRS)


def _texture_saving(containers: List[iostore.Container], dead: Dict[Path, Set[int]],
                    cap: int) -> tuple[int, int]:
    """Roughly what a size cap would free, judged by file sizes alone (reading them is slow)."""
    keep = cap * cap * 4 // 3  # a square texture at 1 byte per pixel, with its smaller sizes
    saved = 0.0
    count = 0
    for c in containers:
        # The table still lists separate picture data that an earlier run freed.
        used = sparse.allocated_ranges(c.ucas)
        starts = [s for s, _ in used]

        def on_disk(b: int) -> bool:
            middle = c.blocks[b][0] + c.blocks[b][1] // 2
            i = bisect.bisect_right(starts, middle) - 1
            return i >= 0 and middle < used[i][1]

        for job in iostore_textures.find(
            c, c.names(), _wants_texture, dead.get(c.ucas, set()), set()
        ):
            chunks = [job.chunk] + ([job.bulk] if job.bulk is not None else [])
            blocks = [c.blocks[b] for i in chunks for b in c.chunk_blocks(i) if on_disk(b)]
            size = sum(b[2] for b in blocks)
            if size > keep * 1.1:
                packed = sum(b[1] for b in blocks)
                saved += packed * (1 - keep / size)
                count += 1
    return int(saved), count


def _usm_dir(game_dir: Path) -> Path:
    return game_dir / "Polaris" / "Content" / "Movies" / "usm"


def _collect_usms(base: Path, subdirs: tuple[str, ...]) -> List[Path]:
    files: List[Path] = []
    for sub in subdirs:
        d = base / sub
        if d.is_dir():
            files.extend(
                p for p in d.rglob("*.usm") if p.is_file() and p.stat().st_size > 0
            )
    return files


def _stub_files(files: List[Path], game_dir: Path, keep_backup: bool) -> None:
    bdir = game_dir / BACKUP_DIR
    for p in files:
        if p.stat().st_size == 0:
            continue
        if keep_backup:
            dst = bdir / p.relative_to(game_dir)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                sparse.move_file(p, dst)
            else:
                p.unlink()
        else:
            p.unlink()
        p.write_bytes(b"")


class Tekken8Module(GameModule):
    id = "tekken8"
    name = "TEKKEN 8"
    app_id = "1778820"
    dir_hints = ("TEKKEN 8",)
    launch_options_note = ""
    uses_oodle = True

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        base = _usm_dir(game_dir)

        story = _collect_usms(base, STORY_DIRS)
        if story:
            opts.append(
                SlimOption(
                    "movies_story",
                    "Stub Story & YellowBook USM Movies",
                    "Replaces Story, StoryDLC, StoryChapterSelect, StoryTournament, YellowBook & BlackPen .usm files with 0-byte stubs",
                    True,
                    sum(p.stat().st_size for p in story),
                    len(story),
                )
            )

        episodes = _collect_usms(base, EPISODE_DIRS)
        if episodes:
            opts.append(
                SlimOption(
                    "movies_episodes",
                    "Stub Character Episode Ending Movies",
                    "Replaces Polaris/Content/Movies/usm/CharEpisode/*.usm with 0-byte stubs",
                    True,
                    sum(p.stat().st_size for p in episodes),
                    len(episodes),
                )
            )

        gallery = _collect_usms(base, GALLERY_DIRS)
        if gallery:
            opts.append(
                SlimOption(
                    "movies_gallery",
                    "Stub Gallery Digest & Arcade Quest Movies",
                    "Replaces Gallery (TK1-TK7 digests) & TAM (Arcade Quest) .usm files with 0-byte stubs",
                    True,
                    sum(p.stat().st_size for p in gallery),
                    len(gallery),
                )
            )

        containers = iostore.open_all(_paks_dir(game_dir))
        dead = iostore.replaced_chunks(containers)
        empty = old = 0
        for c in containers:
            empty += sparse.total(sparse.still_allocated(c.ucas, iostore.padding(c)))
            old += sparse.total(
                sparse.still_allocated(c.ucas, iostore.replaced(c, dead.get(c.ucas, set())))
            )
        if empty:
            opts.append(
                SlimOption(
                    "padding",
                    "Free Empty Space Inside Game Archives (Lossless)",
                    "Frees all-zero padding between files in the .ucas containers; nothing is lost and no backup is needed",
                    True,
                    empty,
                    len(containers),
                )
            )
        if old:
            opts.append(
                SlimOption(
                    "replaced",
                    "Free Data Replaced by Game Updates",
                    "Frees old copies in the base containers that the _P patch containers override",
                    True,
                    old,
                    sum(len(d) for d in dead.values()),
                )
            )

        for option, cap in TEXTURE_CAPS.items():
            saved, count = _texture_saving(containers, dead, cap)
            if saved > WORTH_TRIMMING and iostore_textures.available():
                opts.append(
                    SlimOption(
                        option,
                        f"Limit Fighter & Stage Textures to {cap} px",
                        "Removes the largest sizes of fighter, costume, stage and lobby textures; "
                        "they look softer up close. The size is an estimate",
                        False,
                        saved,
                        count,
                    )
                )

        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE5 IoStore + loose CRIWARE .usm movies. No kernel anti-cheat detected.",
        )

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        dll = find_oodle_dll()
        return [game_dir / "Polaris" / "Content", *([Path(dll)] if dll else [])]

    def _apply_containers(
        self, game_dir: Path, selected: Set[str], keep_backup: bool, progress_cb: ProgressCb
    ) -> bool:
        pdir = _paks_dir(game_dir)
        bdir = game_dir / BACKUP_DIR / pdir.relative_to(game_dir)
        containers = iostore.open_all(pdir)
        dead = iostore.replaced_chunks(containers)
        caps = [cap for o, cap in TEXTURE_CAPS.items() if o in selected]

        owners: Dict[bytes, int] = {}
        for c in containers:
            gone = dead.get(c.ucas, set())
            for i, x in enumerate(c.ids):
                if i not in gone:
                    owners[x] = owners.get(x, 0) + 1
        shared = {x for x, n in owners.items() if n > 1}

        did = False
        for n, c in enumerate(containers, 1):
            def say(msg: str) -> None:
                if progress_cb:
                    progress_cb(n, len(containers), f"{msg} ({c.utoc.stem})")

            gone = dead.get(c.ucas, set())
            backup = bdir / f"{c.ucas.name}.ranges" if keep_backup else None
            if "padding" in selected:
                say("Freeing empty space")
                todo = sparse.still_allocated(c.ucas, iostore.padding(c))
                did |= sparse.punch(c.ucas, iostore.only_zeros(c.ucas, todo), None) > 0
            if "replaced" in selected and gone:
                say("Freeing replaced data")
                todo = sparse.still_allocated(c.ucas, iostore.replaced(c, gone))
                if todo:
                    if backup:
                        _remember_table(game_dir, c.utoc)
                    did |= sparse.punch(c.ucas, todo, backup) > 0
            if caps and "Oodle" in c.methods:
                jobs = iostore_textures.find(c, c.names(), _wants_texture, gone, shared)
                if not jobs:
                    continue
                if backup:
                    _remember_table(game_dir, c.utoc)
                    kept = bdir / c.utoc.name
                    if not kept.exists():
                        kept.parent.mkdir(parents=True, exist_ok=True)
                        kept.write_bytes(c.utoc.read_bytes())
                changed, _ = iostore_textures.shrink(
                    c, jobs, 99, min(caps), backup, lambda _d, _t, msg: say(msg)
                )
                if backup:
                    _remember_table(game_dir, c.utoc)
                did |= changed > 0
        return did

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        base = _usm_dir(game_dir)
        orig_total = dir_size_bytes(game_dir)
        did = False
        _drop_stale_backups(game_dir)

        steps = []
        if "movies_story" in selected_ids:
            steps.append(("Story movies", _collect_usms(base, STORY_DIRS)))
        if "movies_episodes" in selected_ids:
            steps.append(("Character Episode movies", _collect_usms(base, EPISODE_DIRS)))
        if "movies_gallery" in selected_ids:
            steps.append(("Gallery & Arcade Quest movies", _collect_usms(base, GALLERY_DIRS)))

        for idx, (label, files) in enumerate(steps):
            if not files:
                continue
            if progress_cb:
                progress_cb(idx + 1, len(steps), f"Stubbing {len(files)} {label}")
            _stub_files(files, game_dir, keep_backup)
            did = True

        if selected_ids & {"padding", "replaced", *TEXTURE_CAPS}:
            did |= self._apply_containers(game_dir, selected_ids, keep_backup, progress_cb)

        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return (
            f"Tekken 8 slimmed: {orig_total / 1e9:.2f} GB -> "
            f"{new_total / 1e9:.2f} GB (saved {(orig_total - new_total) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No Tekken 8 backup found."
        stale = _drop_stale_backups(game_dir)
        (bdir / _TABLES).unlink(missing_ok=True)
        restored = sparse.restore_tree(game_dir)
        note = f" Skipped {stale} archives that a game update has replaced." if stale else ""
        return f"Restored {restored} Tekken 8 files.{note}"
