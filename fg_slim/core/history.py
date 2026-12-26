"""Remembers how each game was trimmed, to notice when a game update undid some of it.

A record holds Steam's build number, the chosen options, what each of them freed, how big the
game was before, and the size and modified time of
every file that has a backup. When the build number changes, a file that no longer matches
was replaced by the update, so its backup belongs to the old version and must not be put back.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

from fg_slim.core import scan_cache, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb
from fg_slim.core.steam import scan_installed_apps

NOTHING = "Nothing selected."


def _name(mod: GameModule) -> str:
    return f"trim_{mod.id}.json"


def _load(mod: GameModule) -> Optional[Dict[str, Any]]:
    rec = scan_cache.read(_name(mod))
    if not isinstance(rec, dict):
        return None
    ok = (
        isinstance(rec.get("build"), str)
        and isinstance(rec.get("files_build"), str)
        and isinstance(rec.get("options"), list)
        and isinstance(rec.get("files"), dict)
    )
    return rec if ok else None


def forget(mod: GameModule) -> None:
    try:
        (scan_cache.data_dir() / _name(mod)).unlink(missing_ok=True)
    except OSError:
        pass


def _build(mod: GameModule) -> str:
    """Steam's build number of the installed game, or "" if unknown."""
    app = scan_installed_apps().get(mod.app_id)
    return app.build_id if app else ""


def _live_file(game_dir: Path, backup: Path) -> Path:
    """The game file that a backup belongs to."""
    bdir = game_dir / BACKUP_DIR
    if bdir not in backup.parents:
        return backup.with_suffix("")  # <name>.pak.bak, beside the archive
    folder = game_dir / backup.parent.relative_to(bdir)
    return folder / (sparse.backup_target(backup.name) or backup.name)


def _state(path: Path) -> Optional[List[int]]:
    try:
        st = path.stat()
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return None


def _snapshot(mod: GameModule, game_dir: Path) -> Dict[str, Optional[List[int]]]:
    live = {_live_file(game_dir, b) for b in mod.backup_files(game_dir)}
    return {p.relative_to(game_dir).as_posix(): _state(p) for p in live}


def _outdated(mod: GameModule, game_dir: Path, rec: Dict[str, Any], build: str) -> List[Path]:
    """Backups of files that a game update has replaced."""
    if not build or build == rec["files_build"]:
        return []
    backups = [(b, _live_file(game_dir, b)) for b in mod.backup_files(game_dir)]

    def group(live: Path) -> tuple:
        # An archive and its table and signature only work as a set.
        return live.parent, live.name.split(".")[0].lower()

    replaced = set()
    for _, live in backups:
        key = live.relative_to(game_dir).as_posix()
        now = _state(live)
        # A file that is gone was moved out by us, and the update did not bring it back.
        if key in rec["files"] and now is not None and now != rec["files"][key]:
            replaced.add(group(live))
    return [b for b, live in backups if group(live) in replaced]


def status(mod: GameModule, game_dir: Path) -> Dict[str, Any]:
    """What the interface needs to know about updates since the last trim."""
    build = _build(mod)
    rec = _load(mod)
    if build and rec is None and mod.has_backup(game_dir):
        # Trimmed before FG-Slim kept records: start watching from now on.
        rec = {"build": build, "options": [], "files_build": build, "files": _snapshot(mod, game_dir)}
        scan_cache.save(_name(mod), rec)
    updated = bool(rec and build and rec["build"] != build)
    old = _outdated(mod, game_dir, rec, build) if rec else []
    return {
        "updated": updated,
        "last_options": rec["options"] if rec else [],
        "outdated_backup_bytes": sum((_state(p) or [0])[0] for p in old),
        # Zero and empty for games that were trimmed before FG-Slim noted these.
        "was_bytes": rec.get("was", 0) if rec else 0,
        "removed": rec.get("removed", {}) if rec else {},
        "trimmed_at": rec.get("at", 0) if rec else 0,
    }


def _drop_outdated(mod: GameModule, game_dir: Path, rec: Dict[str, Any], build: str) -> int:
    old = _outdated(mod, game_dir, rec, build)
    for p in old:
        p.unlink()
    if build and build != rec["files_build"]:
        # What is left fits this build. Saved now, so a failure later can't make
        # the next run mistake new backups for old ones.
        rec["files_build"] = build
        rec["files"] = _snapshot(mod, game_dir)
        scan_cache.save(_name(mod), rec)
    return len(old)


def slim(
    mod: GameModule,
    game_dir: Path,
    selected: Set[str],
    offered: Iterable[str],
    keep_backup: bool = True,
    progress_cb: ProgressCb = None,
    was: int = 0,
) -> str:
    """mod.apply(), without outdated backups in the way, and remembered for next time.

    `offered` may map each option to what it frees, and `was` is the size of the game now.
    Both are kept to show later what was taken out.
    """
    steps.reset()
    build = _build(mod)
    rec = _load(mod)
    if rec:
        _drop_outdated(mod, game_dir, rec, build)
    summary = NOTHING
    try:
        if selected:
            summary = mod.apply(game_dir, selected, keep_backup=keep_backup, progress_cb=progress_cb)
    except BaseException:
        if rec:  # still counts as updated, but backups made so far are good ones
            rec["files"] = _snapshot(mod, game_dir)
            scan_cache.save(_name(mod), rec)
        raise
    steps.finish(progress_cb)
    if not build or (rec is None and summary == NOTHING):
        return summary
    before = set(rec["options"]) if rec else set()
    if rec and rec["build"] != build:
        # Options that are no longer offered are still in effect; the rest was a new choice.
        before -= set(offered)
    sizes = dict(offered) if isinstance(offered, Mapping) else {}
    old = rec.get("removed", {}) if rec else {}
    # After an update the same option may only have a part to remove again.
    removed = {i: max(old.get(i, 0), sizes.get(i, 0)) for i in before | selected}
    known = rec is None or "was" in rec
    scan_cache.save(_name(mod), {
        "build": build,
        "options": sorted(before | selected),
        "removed": {i: n for i, n in removed.items() if n},
        "was": max(was, rec.get("was", 0) if rec else 0) if known else 0,
        "at": int(time.time()) if selected else (rec or {}).get("at", 0),
        "files_build": build,
        "files": _snapshot(mod, game_dir),
    })
    return summary


def undo(mod: GameModule, game_dir: Path, progress_cb: ProgressCb = None) -> str:
    """mod.restore(), leaving out backups that a game update has made useless."""
    if progress_cb:
        progress_cb(0, 1, "Checking the safety copy")
    rec = _load(mod)
    dropped = _drop_outdated(mod, game_dir, rec, _build(mod)) if rec else 0
    if dropped and not any(p.suffix != ".json" for p in mod.backup_files(game_dir)):
        mod.delete_backup(game_dir)
        forget(mod)
        return f"A game update had already replaced the trimmed files of {mod.name}."
    total = sum((_state(p) or [0])[0] for p in mod.backup_files(game_dir))
    with sparse.watched(total, progress_cb):
        summary = mod.restore(game_dir)
    if not summary.startswith("No "):
        forget(mod)
    return summary
