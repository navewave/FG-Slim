"""Where safety copies are kept.

By default a game's copy is in a folder inside the game. If the player picked another place,
that folder is a link (on Windows an NTFS junction) to `<place>/FG-Slim safety copies/<game>`, so
everything else finds the copy where it always was. Copies made earlier are not moved.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Optional

from fg_slim.core import scan_cache
from fg_slim.core.base import BACKUP_DIR, GameModule, is_link

_SETTINGS = "settings.json"
_KEY = "copy_folder"
STORE = "FG-Slim safety copies"
_DRIVE_FIXED, _DRIVE_REMOVABLE = 3, 2


def folder() -> Optional[Path]:
    """The place the player picked, or None for the default."""
    saved = scan_cache.read(_SETTINGS)
    value = saved.get(_KEY) if isinstance(saved, dict) else None
    return Path(value) if isinstance(value, str) and value else None


def set_folder(path: Optional[Path]) -> None:
    """Used for copies made from now on. Raises RuntimeError with a reason it can't be used."""
    if path is not None:
        path = Path(os.path.abspath(path))
        _check_usable(path)
    saved = scan_cache.read(_SETTINGS)
    saved = saved if isinstance(saved, dict) else {}
    saved[_KEY] = str(path) if path else ""
    scan_cache.save(_SETTINGS, saved)
    if folder() != path:
        raise RuntimeError("The setting couldn't be saved.")


def _check_usable(path: Path) -> None:
    if not path.is_dir():
        raise RuntimeError("That folder doesn't exist.")
    if "steamapps" in (part.lower() for part in path.resolve().parts):
        raise RuntimeError("Pick a folder outside your Steam library, so Steam can't delete it.")
    if sys.platform == "win32":
        _check_drive(path)
    probe = path / f".fg_slim_{os.getpid()}.tmp"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        raise RuntimeError("FG-Slim isn't allowed to save in that folder.") from None


def _check_drive(path: Path) -> None:
    root = path.resolve().anchor
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if k32.GetDriveTypeW(ctypes.c_wchar_p(root)) not in (_DRIVE_FIXED, _DRIVE_REMOVABLE):
        raise RuntimeError("Pick a folder on a drive in this PC. Network folders don't work.")
    kind = ctypes.create_unicode_buffer(64)
    ok = k32.GetVolumeInformationW(ctypes.c_wchar_p(root), None, 0, None, None, None, kind, 64)
    if not ok or kind.value != "NTFS":
        raise RuntimeError("That drive isn't formatted as NTFS, which safety copies need.")


def is_linked(game_dir: Path) -> bool:
    return is_link(game_dir / BACKUP_DIR)


def require_reachable(game_dir: Path) -> None:
    """Stops before touching a game whose copy is on a drive that isn't there."""
    if is_linked(game_dir) and not (game_dir / BACKUP_DIR).is_dir():
        where = os.readlink(game_dir / BACKUP_DIR).removeprefix("\\\\?\\")
        raise RuntimeError(f"The safety copy can't be reached at {where}. Connect that drive first.")


def drop_unfinished(game_dir: Path) -> None:
    """Clears half-copied files left by an interrupted move to another drive."""
    if is_linked(game_dir):
        for p in (game_dir / BACKUP_DIR).rglob("*.tmp"):
            p.unlink(missing_ok=True)


def prepare(mod: GameModule, game_dir: Path) -> None:
    """Call before trimming with a copy: sets up the link if the player picked a place."""
    require_reachable(game_dir)
    drop_unfinished(game_dir)
    place = folder()
    # One game's copy always stays together, so an existing one decides.
    if place is None or is_linked(game_dir) or mod.has_backup(game_dir):
        return
    remove_empty(game_dir)
    link = game_dir / BACKUP_DIR
    if os.path.lexists(link):
        return
    _check_usable(place)
    target, n = place / STORE / mod.id, 1
    while target.exists() and any(target.iterdir()):
        n += 1
        target = place / STORE / f"{mod.id}-{n}"
    target.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError as exc:
        raise RuntimeError(f"The safety copy folder couldn't be linked ({exc.strerror}).") from exc


def remove_empty(game_dir: Path) -> None:
    """Removes the copy folder, and what it links to, once no file is left in it."""
    top = game_dir / BACKUP_DIR
    if not top.is_dir() or any(p.is_file() for p in top.rglob("*")):
        return
    target = Path(os.path.realpath(top)) if is_linked(game_dir) else None
    # Only ever removes folders that are empty.
    try:
        for root, _, _ in os.walk(top, topdown=False):
            if Path(root) != top:
                os.rmdir(root)
        if os.path.islink(top):
            os.unlink(top)
        else:
            os.rmdir(top)  # for a junction this removes just the link
        if target is not None and target.parent.name == STORE:
            os.rmdir(target)
            os.rmdir(target.parent)
    except OSError:
        pass
