"""Base classes and data models for FG-Slim game modules."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

BACKUP_DIR = "_fg_slim_backup"


@dataclass
class SlimOption:
    id: str
    label: str
    description: str
    default: bool = True
    size_bytes: int = 0
    count: int = 0
    aggressive: bool = True


@dataclass
class ScanResult:
    total_bytes: int
    options: List[SlimOption]
    notes: str = ""


ProgressCb = Optional[Callable[[int, int, str], None]]


def is_link(folder: Path) -> bool:
    """Whether a backup folder is really somewhere else: a junction on Windows, a symlink on Linux."""
    return os.path.isjunction(folder) or os.path.islink(folder)


def files_below(top: Path) -> Dict[Path, int]:
    """Every file below a folder with its size. Much faster than asking for each one."""
    out: Dict[Path, int] = {}
    todo = [str(top)] if top.is_dir() else []
    while todo:
        with os.scandir(todo.pop()) as entries:
            for e in entries:
                if e.is_dir():
                    todo.append(e.path)
                elif e.is_file():
                    out[Path(e.path)] = e.stat().st_size
    return out


class GameModule(ABC):
    id: str = ""
    name: str = ""
    app_id: str = ""
    dir_hints: tuple[str, ...] = ()
    launch_options_note: str = ""
    uses_oodle: bool = False  # some options read files that Oodle packed

    @abstractmethod
    def scan(self, game_dir: Path) -> ScanResult:
        """Scan game_dir and return total size and available SlimOptions."""

    @abstractmethod
    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        """Apply selected slim options and return a human-readable summary."""

    @abstractmethod
    def restore(self, game_dir: Path) -> str:
        """Restore backed-up files for this game."""

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        """Files (or whole folders) that fully decide what scan() returns.

        The result is then reused until one of them changes. Return [] to always scan.
        """
        return [game_dir]

    def backup_files(self, game_dir: Path) -> List[Path]:
        """Every file that belongs to this game's backup. Override if some live elsewhere."""
        return list(files_below(game_dir / BACKUP_DIR))

    def has_backup(self, game_dir: Path) -> bool:
        return bool(self.backup_files(game_dir))

    def delete_backup(self, game_dir: Path) -> None:
        """Permanently delete the backup. The slimmed game itself is not touched."""
        from fg_slim.core import copies

        # The second part is for leftovers that are no backup on their own.
        for p in {*self.backup_files(game_dir), *GameModule.backup_files(self, game_dir)}:
            p.unlink()
        copies.remove_empty(game_dir)


class PakBakMixin:
    """For games whose original pak is kept beside the slimmed one as `<name>.pak.bak`.

    When the player picked another place for copies, it is in the backup folder instead.
    """

    def _pak_path(self, game_dir: Path) -> Path:
        raise NotImplementedError

    def _bak_path(self, game_dir: Path) -> Path:
        pak = self._pak_path(game_dir)
        beside, bdir = pak.with_suffix(".pak.bak"), game_dir / BACKUP_DIR
        if beside.is_file() or not is_link(bdir):
            return beside
        return bdir / pak.relative_to(game_dir)

    def backup_files(self, game_dir: Path) -> List[Path]:
        bak = self._bak_path(game_dir)
        # Without the original pak there is nothing to restore, so a stray .sig in the
        # backup folder does not count as a backup.
        if not bak.is_file():
            return []
        return [bak, *(p for p in super().backup_files(game_dir) if p != bak)]

    def delete_backup(self, game_dir: Path) -> None:
        pak = self._pak_path(game_dir)
        if not pak.is_file():
            raise RuntimeError(
                f"{pak.name} is missing, so the backup is the only copy left. Restore it instead."
            )
        super().delete_backup(game_dir)
