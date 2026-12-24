"""FG-Slim entry point (GUI when run with no arguments, CLI otherwise)."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fg_slim import __version__
from fg_slim.core import copies, history, scan_cache
from fg_slim.core.base import BACKUP_DIR, GameModule
from fg_slim.core.pak_io import find_oodle_dll
from fg_slim.core.steam import (
    apply_steam_launch_option,
    dir_size_bytes,
    file_size_on_disk,
    find_game_dir,
    find_steam_cover_image,
    find_steam_header_image,
    find_steam_icon_image,
    has_steam_launch_option,
)
from fg_slim.games import ALL_MODULES


def _fmt_gb(b: int) -> str:
    return f"{b / 1e9:.2f} GB"


def _backup_info(mod: GameModule, game_dir: Path) -> Tuple[bool, int]:
    files = mod.backup_files(game_dir)
    total = 0
    for p in files:
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return bool(files), total


def _game_size(mod: GameModule, game_dir: Path) -> int:
    """Size of the game without its backup, wherever the backup is stored."""
    bdir = game_dir / BACKUP_DIR
    beside = sum(
        file_size_on_disk(p) for p in mod.backup_files(game_dir) if bdir not in p.parents
    )
    return dir_size_bytes(game_dir) - beside


def _sizes(mod: GameModule, game_dir: Path) -> Dict[str, int]:
    """Disk use before a change, to report next to the disk use after it."""
    return {
        "old_total_bytes": _game_size(mod, game_dir),
        "old_backup_bytes": _backup_info(mod, game_dir)[1],
    }


def _update_info(mod: GameModule, game_dir: Path) -> Dict[str, Any]:
    """Whether Steam updated the game since it was trimmed, and which options need a missing file."""
    info = history.status(mod, game_dir)
    info["missing_dll"] = mod.uses_oodle and find_oodle_dll() is None
    return info


def _cleanup_empty_backup(game_dir: Path) -> None:
    copies.remove_empty(game_dir)


def main(argv: Optional[List[str]] = None) -> int:
    if argv is None and len(sys.argv) == 1:
        try:
            from fg_slim.gui import launch_gui
        except ImportError:  # left out of the ready-to-use zip
            argv = ["--help"]
        else:
            launch_gui()
            return 0

    p = argparse.ArgumentParser(description="FG-Slim: Steam Fighting Game Shrinker")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--list", action="store_true", help="List supported games and install status")
    p.add_argument("--scan-all", action="store_true", help="Scan all installed games and output full options")
    p.add_argument("--game", type=str, help="Game module ID (e.g. gbvsr, ggst, sfv, usf4)")
    p.add_argument("--scan", action="store_true", help="Scan the specified game")
    p.add_argument("--apply", action="store_true", help="Apply slimming to the specified game")
    p.add_argument("--restore", action="store_true", help="Restore backup for the specified game")
    p.add_argument("--delete-backup", action="store_true", help="Delete the backup of the specified game")
    p.add_argument(
        "--apply-launch-options",
        action="store_true",
        help="Auto-apply required Steam Launch Options (restarts Steam if running)",
    )
    p.add_argument("--options", type=str, default=None, help="Comma-separated option IDs (defaults to recommended)")
    p.add_argument("--no-backup", action="store_true", help="Do not keep backup files")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON / NDJSON")
    p.add_argument(
        "--set-copy-folder",
        metavar="FOLDER",
        help='Keep new safety copies in this folder ("" for inside each game\'s folder)',
    )
    args = p.parse_args(argv)

    if args.set_copy_folder is not None:
        chosen = args.set_copy_folder.strip()
        try:
            copies.set_folder(Path(chosen) if chosen else None)
        except (OSError, RuntimeError) as exc:
            print(json.dumps({"type": "error", "error": str(exc)}) if args.json else f"ERROR: {exc}")
            return 1
        where = str(copies.folder() or "")
        print(json.dumps({"copy_folder": where}) if args.json else where or "Inside each game's folder")
        return 0

    if args.scan_all:
        games = []
        for mod in ALL_MODULES:
            gdir = find_game_dir(mod.app_id, mod.dir_hints)
            if gdir:
                has_bak, bak_bytes = _backup_info(mod, gdir)
                hdr = find_steam_header_image(mod.app_id)
                ico = find_steam_icon_image(mod.app_id)
                cov = find_steam_cover_image(mod.app_id)
                try:
                    sc = scan_cache.scan(mod, gdir)
                    games.append({
                        "id": mod.id,
                        "name": mod.name,
                        "app_id": mod.app_id,
                        "installed": True,
                        "game_dir": str(gdir),
                        "header_image": str(hdr) if hdr else "",
                        "icon_image": str(ico) if ico else "",
                        "cover_image": str(cov) if cov else "",
                        "launch_options_note": mod.launch_options_note,
                        "launch_options_applied": (
                            has_steam_launch_option(mod.app_id, mod.launch_options_note)
                            if mod.launch_options_note
                            else True
                        ),
                        "has_backup": has_bak,
                        "backup_bytes": bak_bytes,
                        **_update_info(mod, gdir),
                        "total_bytes": sc.total_bytes,
                        "notes": sc.notes,
                        "options": [
                            {
                                "id": o.id,
                                "label": o.label,
                                "description": o.description,
                                "default": o.default,
                                "aggressive": o.aggressive,
                                "size_bytes": o.size_bytes,
                                "count": o.count,
                            }
                            for o in sc.options
                        ],
                    })
                except Exception as exc:
                    games.append({
                        "id": mod.id,
                        "name": mod.name,
                        "app_id": mod.app_id,
                        "installed": True,
                        "game_dir": str(gdir),
                        "launch_options_note": mod.launch_options_note,
                        "launch_options_applied": (
                            has_steam_launch_option(mod.app_id, mod.launch_options_note)
                            if mod.launch_options_note
                            else True
                        ),
                        "has_backup": has_bak,
                        "backup_bytes": bak_bytes,
                        "total_bytes": _game_size(mod, gdir),
                        "notes": f"Scan error: {exc}",
                        "options": [],
                    })
            else:
                games.append({
                    "id": mod.id,
                    "name": mod.name,
                    "app_id": mod.app_id,
                    "installed": False,
                    "game_dir": "",
                    "header_image": "",
                    "icon_image": str(find_steam_icon_image(mod.app_id) or ""),
                    "cover_image": "",
                    "launch_options_note": mod.launch_options_note,
                    "launch_options_applied": (
                        has_steam_launch_option(mod.app_id, mod.launch_options_note)
                        if mod.launch_options_note
                        else True
                    ),
                    "has_backup": False,
                    "backup_bytes": 0,
                    "total_bytes": 0,
                    "notes": "",
                    "options": [],
                })
        if args.json:
            library = {"version": __version__, "games": games}
            print(json.dumps(library), flush=True)
            # Lets the GUI show the library right away next time, while it checks again.
            scan_cache.save("last_scan.json", library)
        else:
            for g in games:
                st = f"INSTALLED ({_fmt_gb(g['total_bytes'])}, {len(g['options'])} opts)" if g["installed"] else "not installed"
                print(f"{g['id']:<10} | {g['name']:<36} | {st}")
        return 0

    if args.list:
        if args.json:
            games = []
            for mod in ALL_MODULES:
                gdir = find_game_dir(mod.app_id, mod.dir_hints)
                has_bak, bak_bytes = _backup_info(mod, gdir) if gdir else (False, 0)
                sz = _game_size(mod, gdir) if gdir else 0
                hdr = find_steam_header_image(mod.app_id)
                ico = find_steam_icon_image(mod.app_id)
                cov = find_steam_cover_image(mod.app_id)
                games.append({
                    "id": mod.id,
                    "name": mod.name,
                    "app_id": mod.app_id,
                    "installed": gdir is not None,
                    "game_dir": str(gdir) if gdir else "",
                    "header_image": str(hdr) if hdr else "",
                    "icon_image": str(ico) if ico else "",
                    "cover_image": str(cov) if cov else "",
                    "launch_options_note": mod.launch_options_note,
                    "launch_options_applied": (
                        has_steam_launch_option(mod.app_id, mod.launch_options_note)
                        if mod.launch_options_note
                        else True
                    ),
                    "has_backup": has_bak,
                    "backup_bytes": bak_bytes,
                    "size_bytes": sz,
                })
            print(json.dumps({"games": games}), flush=True)
            return 0
        for mod in ALL_MODULES:
            gdir = find_game_dir(mod.app_id, mod.dir_hints)
            status = f"INSTALLED ({gdir})" if gdir else "not installed"
            print(f"{mod.id:<10} | {mod.app_id:<8} | {mod.name:<36} | {status}")
        return 0

    if not args.game:
        p.error("--game is required unless --list is used")

    mod = next((m for m in ALL_MODULES if m.id == args.game.lower()), None)
    if mod is None:
        if args.json:
            print(json.dumps({"type": "error", "error": f"Unknown game ID: {args.game}"}), flush=True)
        else:
            print(f"Unknown game ID: {args.game}")
        return 1

    gdir = find_game_dir(mod.app_id, mod.dir_hints)
    if not gdir:
        if args.json:
            print(json.dumps({"type": "error", "error": f"{mod.name} is not installed."}), flush=True)
        else:
            print(f"{mod.name} is not installed.")
        return 1

    old = _sizes(mod, gdir) if args.json and not args.scan else {}

    if args.apply_launch_options:
        has_bak, bak_bytes = _backup_info(mod, gdir)
        if not mod.launch_options_note:
            summary = "No launch options required for this game."
        else:
            try:
                summary = apply_steam_launch_option(mod.app_id, mod.launch_options_note)
            except Exception as exc:
                if args.json:
                    print(json.dumps({"type": "error", "error": str(exc)}), flush=True)
                else:
                    print(f"ERROR: {exc}")
                return 1
        if args.json:
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "new_total_bytes": _game_size(mod, gdir),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
            }), flush=True)
        else:
            print(summary)
        return 0

    if args.delete_backup:
        has_bak, bak_bytes = _backup_info(mod, gdir)
        if has_bak:
            try:
                mod.delete_backup(gdir)
            except (OSError, RuntimeError) as exc:
                if args.json:
                    print(json.dumps({"type": "error", "error": str(exc)}), flush=True)
                else:
                    print(f"ERROR: {exc}")
                return 1
            summary = f"Deleted backup for {mod.name} (freed {_fmt_gb(bak_bytes)})."
        else:
            summary = "No backup found."
        if args.json:
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "freed_bytes": bak_bytes if has_bak else 0,
                "new_total_bytes": _game_size(mod, gdir),
                "has_backup": False,
                "backup_bytes": 0,
            }), flush=True)
        else:
            print(summary)
        return 0

    if args.restore:
        try:
            copies.require_reachable(gdir)
            copies.drop_unfinished(gdir)
            summary = history.undo(mod, gdir)
        except Exception as exc:
            if args.json:
                print(json.dumps({"type": "error", "error": str(exc)}), flush=True)
            else:
                print(f"ERROR: {exc}")
            return 1
        finally:
            scan_cache.forget(mod)
        _cleanup_empty_backup(gdir)
        if args.json:
            has_bak, bak_bytes = _backup_info(mod, gdir)
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "new_total_bytes": _game_size(mod, gdir),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
            }), flush=True)
        else:
            print(summary)
        return 0

    scan = scan_cache.scan(mod, gdir)
    if args.scan:
        if args.json:
            has_bak, bak_bytes = _backup_info(mod, gdir)
            print(json.dumps({
                "id": mod.id,
                "name": mod.name,
                "app_id": mod.app_id,
                "game_dir": str(gdir),
                "total_bytes": scan.total_bytes,
                "notes": scan.notes,
                "launch_options_note": mod.launch_options_note,
                "launch_options_applied": (
                    has_steam_launch_option(mod.app_id, mod.launch_options_note)
                    if mod.launch_options_note
                    else True
                ),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
                **_update_info(mod, gdir),
                "options": [
                    {
                        "id": o.id,
                        "label": o.label,
                        "description": o.description,
                        "default": o.default,
                        "aggressive": o.aggressive,
                        "size_bytes": o.size_bytes,
                        "count": o.count,
                    }
                    for o in scan.options
                ],
            }), flush=True)
            return 0
        print(f"=== {mod.name} ({_fmt_gb(scan.total_bytes)}) ===")
        if mod.launch_options_note:
            print(f"Note: {mod.launch_options_note}")
        if scan.notes:
            print(scan.notes)
        for o in scan.options:
            mark = "*" if o.default else " "
            print(f" [{mark}] {o.id:<16} {_fmt_gb(o.size_bytes):>10} ({o.count:>6} files) - {o.label}")
        return 0

    if args.apply:
        if args.options is not None:
            selected = {x.strip() for x in args.options.split(",") if x.strip()}
        else:
            selected = {o.id for o in scan.options if o.default}

        def _pcb(cur: int, tot: int, msg: str) -> None:
            if args.json:
                print(json.dumps({
                    "type": "progress",
                    "current": cur,
                    "total": tot,
                    "message": msg,
                }), flush=True)

        try:
            if args.no_backup:
                copies.require_reachable(gdir)
            else:
                copies.prepare(mod, gdir)
            offered = [o.id for o in scan.options]
            summary = history.slim(mod, gdir, selected, offered, not args.no_backup, _pcb)
        except Exception as exc:
            # A half-written archive is of no use, and can be as big as the game.
            for pattern in ("*.pak.new", "*.pak.tmp"):
                for tmp in gdir.rglob(pattern):
                    tmp.unlink(missing_ok=True)
            if args.json:
                print(json.dumps({"type": "error", "error": str(exc)}), flush=True)
            else:
                print(f"ERROR: {exc}")
            return 1
        finally:
            scan_cache.forget(mod)
            _cleanup_empty_backup(gdir)
        if args.json:
            has_bak, bak_bytes = _backup_info(mod, gdir)
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "new_total_bytes": _game_size(mod, gdir),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
            }), flush=True)
        else:
            print(summary)
        return 0

    p.error("Specify --scan, --apply, --restore, or --delete-backup")
    return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()  # some games are trimmed in several processes
    sys.exit(main())
