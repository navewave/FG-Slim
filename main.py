"""The command line of FG-Slim. The app runs this for everything it does with a game.

For all commands: python main.py --help
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

# Updated scripts live in a folder of their own, and have to find each other there.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fg_slim import __version__
from fg_slim.core import copies, gentle, history, library, log, scan_cache, steps, updates
from fg_slim.core.base import GameModule
from fg_slim.core.library import backup_info, game_size, update_info
from fg_slim.core.steam import (
    add_library,
    apply_steam_launch_options,
    find_game_dir,
    find_steam_cover_image,
    find_steam_header_image,
    find_steam_icon_image,
    finish_after_closing,
    finish_launch_options,
    has_steam_launch_option,
    launch_option_after_trim,
    remove_library,
    require_closed,
    verify_in_steam,
)
from fg_slim.games import ALL_MODULES


def _fmt_gb(b: int) -> str:
    return f"{b / 1e9:.2f} GB"


def _sizes(mod: GameModule, game_dir: Path) -> Dict[str, int]:
    """Disk use before a change, to report next to the disk use after it."""
    return {
        "old_total_bytes": game_size(mod, game_dir),
        "old_backup_bytes": backup_info(mod, game_dir)[1],
    }


def _cleanup_empty_backup(game_dir: Path) -> None:
    copies.remove_empty(game_dir)


def main(argv: Optional[List[str]] = None) -> int:
    if argv is None and len(sys.argv) == 1:
        argv = ["--help"]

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
        "--redownload",
        action="store_true",
        help="Let Steam check the specified game and download what was removed",
    )
    p.add_argument(
        "--apply-launch-options",
        action="store_true",
        help="Auto-apply required Steam Launch Options (restarts Steam if running)",
    )
    p.add_argument("--also", metavar="GAMES", default="", help="With --apply-launch-options: more games, separated by commas")
    p.add_argument(
        "--closing-app",
        action="store_true",
        help="With --apply-launch-options: the app closes afterwards, so this can go on without Steam",
    )
    p.add_argument("--finish-launch-options", type=int, metavar="PID", help=argparse.SUPPRESS)
    p.add_argument("--gaming", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--options", type=str, default=None, help="Comma-separated option IDs (defaults to recommended)")
    p.add_argument("--no-backup", action="store_true", help="Do not keep backup files")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON / NDJSON")
    p.add_argument(
        "--set-copy-folder",
        metavar="FOLDER",
        help='Keep new safety copies in this folder ("" for inside each game\'s folder)',
    )
    p.add_argument("--stream", action="store_true", help="With --scan-all --json: one line per game as it is checked")
    p.add_argument("--libraries", action="store_true", help="List the Steam libraries that are searched")
    p.add_argument("--add-library", metavar="FOLDER", help="Also look for games in this Steam library")
    p.add_argument("--remove-library", metavar="FOLDER", help="Stop looking in a library added earlier")
    p.add_argument("--check-update", metavar="VERSION", help="Look for an app newer than this version")
    p.add_argument("--get-scripts", action="store_true", help="With --check-update: also fetch newer game scripts")
    p.add_argument("--get-app", nargs=2, metavar=("VERSION", "FOLDER"), help="Fetch an app newer than this version")
    args = p.parse_args(argv)

    gentle.step_back()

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

    if args.libraries or args.add_library or args.remove_library:
        try:
            if args.add_library:
                add_library(Path(args.add_library))
            if args.remove_library:
                remove_library(Path(args.remove_library) / "steamapps")
        except (OSError, RuntimeError) as exc:
            print(json.dumps({"type": "error", "error": str(exc)}) if args.json else f"ERROR: {exc}")
            return 1
        found = library.folders()
        if args.json:
            print(json.dumps({"libraries": found}))
        else:
            for f in found:
                print(f"{f['path']} ({f['games']} games)")
        return 0

    if args.check_update:
        try:
            info = updates.check(args.check_update, __version__, args.get_scripts)
        except RuntimeError as exc:
            print(json.dumps({"type": "error", "error": str(exc)}) if args.json else f"ERROR: {exc}")
            return 1
        if args.json:
            print(json.dumps(info))
        else:
            print(f"FG-Slim {info['app']['version']} is available." if info["app"] else "Up to date.")
        return 0

    if args.get_app:
        shown = 0.0

        def report(got: int, size: int) -> None:
            nonlocal shown
            if time.monotonic() - shown > 0.1 or got == size:
                shown = time.monotonic()
                print(json.dumps({"type": "progress", "current": got, "total": size}), flush=True)

        try:
            version = updates.get_app(args.get_app[0], Path(args.get_app[1]), report)
        except RuntimeError as exc:
            print(json.dumps({"type": "error", "error": str(exc)}), flush=True)
            return 1
        print(json.dumps({"type": "done", "version": version}), flush=True)
        return 0

    if args.scan_all:
        games = []
        for g in library.check_games():
            games.append(g)
            if args.stream:
                print(json.dumps({"type": "game", "total": len(ALL_MODULES), "game": g}), flush=True)
        games = library.in_order(games)
        if args.json:
            whole = {"version": __version__, "games": games, "libraries": library.folders()}
            print(json.dumps({"type": "library", **whole} if args.stream else whole), flush=True)
            # Lets the GUI show the library right away next time, while it checks again.
            scan_cache.save("last_scan.json", whole)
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
                has_bak, bak_bytes = backup_info(mod, gdir) if gdir else (False, 0)
                sz = game_size(mod, gdir) if gdir else 0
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

    more = args.also.split(",")
    needing = [m for m in (mod, *(m for m in ALL_MODULES if m.id in more and m is not mod)) if m.launch_options_note]
    wanted = [(m.app_id, m.launch_options_note) for m in needing]

    if args.finish_launch_options:
        run = log.Run(f"{', '.join(m.name for m in needing)}: launch option in Steam")
        try:
            run.end(finish_launch_options(wanted, args.finish_launch_options, args.gaming))
        except Exception as exc:
            run.end(str(exc), exc)
            return 1
        return 0

    gdir = find_game_dir(mod.app_id, mod.dir_hints)
    if not gdir:
        if args.json:
            print(json.dumps({"type": "error", "error": f"{mod.name} is not installed."}), flush=True)
        else:
            print(f"{mod.name} is not installed.")
        return 1

    old = _sizes(mod, gdir) if args.json and not args.scan else {}

    def _pcb(cur: int, tot: int, msg: str) -> None:
        if args.json:
            print(json.dumps({
                "type": "progress",
                "current": cur,
                "total": tot,
                "message": msg,
                **steps.state(),
            }), flush=True)

    if args.apply_launch_options:
        has_bak, bak_bytes = backup_info(mod, gdir)
        if not wanted:
            summary = "No launch options required for this game."
        else:
            try:
                if args.closing_app:
                    summary = finish_after_closing([m.id for m in needing], os.getppid())
                else:
                    summary = apply_steam_launch_options(wanted)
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
                "new_total_bytes": game_size(mod, gdir),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
            }), flush=True)
        else:
            print(summary)
        return 0

    if args.redownload:
        try:
            verify_in_steam(mod.app_id)
        except OSError as exc:
            print(json.dumps({"type": "error", "error": str(exc)}) if args.json else f"ERROR: {exc}", flush=True)
            return 1
        history.forget(mod)
        scan_cache.forget(mod)
        summary = f"Steam is checking {mod.name} and downloads what is missing."
        if args.json:
            has_bak, bak_bytes = backup_info(mod, gdir)
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "new_total_bytes": old["old_total_bytes"],
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
            }), flush=True)
        else:
            print(summary)
        return 0

    if args.delete_backup:
        has_bak, bak_bytes = backup_info(mod, gdir)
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
                "new_total_bytes": game_size(mod, gdir),
                "has_backup": False,
                "backup_bytes": 0,
            }), flush=True)
        else:
            print(summary)
        return 0

    if args.restore:
        run = log.Run(f"Restore {mod.name}")
        try:
            require_closed(gdir)
            gentle.stay_awake()
            copies.require_reachable(gdir)
            copies.drop_unfinished(gdir)
            summary = history.undo(mod, gdir, run.watch(_pcb))
            run.end(summary)
        except Exception as exc:
            run.end(str(exc), exc)
            if args.json:
                print(json.dumps({"type": "error", "error": str(exc)}), flush=True)
            else:
                print(f"ERROR: {exc}")
            return 1
        finally:
            scan_cache.forget(mod)
        _cleanup_empty_backup(gdir)
        if args.json:
            has_bak, bak_bytes = backup_info(mod, gdir)
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "new_total_bytes": game_size(mod, gdir),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
            }), flush=True)
        else:
            print(summary)
        return 0

    scan = scan_cache.scan(mod, gdir)
    if args.scan:
        if args.json:
            has_bak, bak_bytes = backup_info(mod, gdir)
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
                **update_info(mod, gdir),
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

        kept = "without a safety copy" if args.no_backup else "with a safety copy"
        run = log.Run(f"Trim {mod.name} {kept}: {', '.join(sorted(selected))}")
        try:
            require_closed(gdir)
            gentle.stay_awake()
            if args.no_backup:
                copies.require_reachable(gdir)
            else:
                copies.prepare(mod, gdir)
            offered = {o.id: o.size_bytes for o in scan.options}
            summary = history.slim(
                mod, gdir, selected, offered, not args.no_backup, run.watch(_pcb), old.get("old_total_bytes") or game_size(mod, gdir)
            )
            run.end(summary)
        except Exception as exc:
            run.end(str(exc), exc)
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
        note = mod.launch_options_note
        option_there = not note or launch_option_after_trim(mod.app_id, note)
        if args.json:
            has_bak, bak_bytes = backup_info(mod, gdir)
            print(json.dumps({
                "type": "done",
                **old,
                "summary": summary,
                "new_total_bytes": game_size(mod, gdir),
                "has_backup": has_bak,
                "backup_bytes": bak_bytes,
                "launch_options_applied": option_there,
            }), flush=True)
        else:
            print(summary)
        return 0

    p.error("Specify --scan, --apply, --restore, --redownload, or --delete-backup")
    return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()  # some games are trimmed in several processes
    if sys.platform != "win32":
        multiprocessing.set_start_method("spawn")  # what Windows does; copying a process with threads can hang
    sys.exit(main())
