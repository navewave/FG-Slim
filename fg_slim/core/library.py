"""Checks every supported game at once and reports each one as soon as it is ready."""

from __future__ import annotations

import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fg_slim.core import gentle, history, scan_cache
from fg_slim.core.base import BACKUP_DIR, GameModule, ScanResult, files_below
from fg_slim.core.pak_io import OodleCodec
from fg_slim.core.steam import (
    added_libraries,
    dir_size_bytes,
    file_size_on_disk,
    find_game_dir,
    find_steam_cover_image,
    find_steam_header_image,
    find_steam_icon_image,
    get_steam_libraries,
    has_steam_launch_option,
    InstalledApp,
    scan_installed_apps,
)
from fg_slim.games import ALL_MODULES


def backup_info(mod: GameModule, game_dir: Path) -> Tuple[bool, int]:
    files = mod.backup_files(game_dir)
    known = files_below(game_dir / BACKUP_DIR) if files else {}
    total = 0
    for p in files:
        try:
            total += known[p] if p in known else p.stat().st_size
        except OSError:
            pass
    return bool(files), total


def game_size(mod: GameModule, game_dir: Path) -> int:
    """Size of the game without its backup, wherever the backup is stored."""
    bdir = game_dir / BACKUP_DIR
    beside = sum(file_size_on_disk(p) for p in mod.backup_files(game_dir) if bdir not in p.parents)
    return dir_size_bytes(game_dir) - beside


def update_info(mod: GameModule, game_dir: Path) -> Dict[str, Any]:
    """Whether Steam updated the game since it was trimmed, and which options need a missing file."""
    info = history.status(mod, game_dir)
    info["trimmed_on"] = _day(info.pop("trimmed_at"))
    info["missing_dll"] = mod.uses_oodle and not OodleCodec().available
    return info


def _day(seconds: int) -> str:
    if not seconds:
        return ""
    t = time.localtime(seconds)
    return f"{time.strftime('%b', t)} {t.tm_mday}, {t.tm_year}"


def _entry(mod: GameModule, game_dir: Optional[Path], app: Optional[InstalledApp]) -> Dict[str, Any]:
    """What the interface shows about a game, before its options are known."""
    has_backup, backup_bytes = backup_info(mod, game_dir) if game_dir else (False, 0)
    note = mod.launch_options_note
    return {
        "id": mod.id,
        "name": mod.name,
        "app_id": mod.app_id,
        "installed": game_dir is not None,
        "game_dir": str(game_dir or ""),
        "build_id": app.build_id if app and game_dir else "",
        "updated_on": _day(app.updated) if app and game_dir else "",
        "header_image": str((game_dir and find_steam_header_image(mod.app_id)) or ""),
        "icon_image": str(find_steam_icon_image(mod.app_id) or ""),
        "cover_image": str((game_dir and find_steam_cover_image(mod.app_id)) or ""),
        "launch_options_note": note,
        "launch_options_applied": has_steam_launch_option(mod.app_id, note) if note else True,
        "has_backup": has_backup,
        "backup_bytes": backup_bytes,
        "total_bytes": 0,
        "notes": "",
        "options": [],
    }


def _finish(entry: Dict[str, Any], mod: GameModule, game_dir: Path, result: ScanResult) -> Dict[str, Any]:
    return {
        **entry,
        **update_info(mod, game_dir),
        "total_bytes": result.total_bytes,
        "notes": result.notes,
        "options": [asdict(o) for o in result.options],
    }


def _read_game(mod_id: str, game_dir: str) -> ScanResult:
    """Runs in a process of its own."""
    mod = next(m for m in ALL_MODULES if m.id == mod_id)
    return scan_cache.scan(mod, Path(game_dir))


def check_games() -> Iterator[Dict[str, Any]]:
    """Every supported game, unchanged ones first."""
    apps = scan_installed_apps()
    todo: List[Tuple[GameModule, Path, Dict[str, Any]]] = []
    for mod in ALL_MODULES:
        game_dir = find_game_dir(mod.app_id, mod.dir_hints)
        entry = _entry(mod, game_dir, apps.get(mod.app_id))
        if game_dir is None:
            yield entry
        elif (hit := scan_cache.known(mod, game_dir)) is not None:
            yield _finish(entry, mod, game_dir, hit)
        else:
            todo.append((mod, game_dir, entry))

    if not todo:
        return
    # Each of them also uses threads, so they divide the processor between them.
    workers = gentle.workers(min(len(todo), 4))
    with ProcessPoolExecutor(workers, initializer=gentle.share_with, initargs=(workers,)) as pool:
        jobs = {pool.submit(_read_game, mod.id, str(d)): (mod, d, entry) for mod, d, entry in todo}
        for job in as_completed(jobs):
            mod, game_dir, entry = jobs[job]
            try:
                yield _finish(entry, mod, game_dir, job.result())
            except Exception as exc:
                size = game_size(mod, game_dir)
                yield {**entry, "total_bytes": size, "notes": f"Scan error: {exc}"}


def in_order(games: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    place = {m.id: i for i, m in enumerate(ALL_MODULES)}
    return sorted(games, key=lambda g: place[g["id"]])


def folders() -> List[Dict[str, Any]]:
    """Where FG-Slim looks for games, and how many supported ones each place has."""
    ours = {m.app_id for m in ALL_MODULES}
    dirs = [os.path.normcase(a.install_dir) for i, a in scan_installed_apps().items() if i in ours]
    added = {os.path.normcase(p) for p in added_libraries()}
    out = []
    for lib in get_steam_libraries():
        inside = os.path.normcase(lib) + os.sep
        out.append({
            "path": str(lib.parent),
            "games": sum(d.startswith(inside) for d in dirs),
            "added": os.path.normcase(lib) in added,
        })
    # A drive that isn't plugged in still has to be removable from the list.
    out += [
        {"path": str(p.parent), "games": 0, "added": True} for p in added_libraries() if not p.is_dir()
    ]
    return out
