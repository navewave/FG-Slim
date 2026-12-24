"""Base classes and data models for FG-Slim game modules."""

from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Set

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


class GameModule(ABC):
    id: str = ""
    name: str = ""
    app_id: str = ""
    dir_hints: tuple[str, ...] = ()
    launch_options_note: str = ""
    uses_oodle: bool = False  # some options need oo2core_9_win64.dll, which we can't ship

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
        """Files (or whole folders) that fully decide what scan() returns, for games that are slow to scan.

        The result is then reused until one of them changes. Return [] to always scan.
        """
        return []

    def backup_files(self, game_dir: Path) -> List[Path]:
        """Every file that belongs to this game's backup. Override if some live elsewhere."""
        bdir = game_dir / BACKUP_DIR
        return [p for p in bdir.rglob("*") if p.is_file()] if bdir.is_dir() else []

    def has_backup(self, game_dir: Path) -> bool:
        return bool(self.backup_files(game_dir))

    def delete_backup(self, game_dir: Path) -> None:
        """Permanently delete the backup. The slimmed game itself is not touched."""
        for p in self.backup_files(game_dir):
            p.unlink()
        shutil.rmtree(game_dir / BACKUP_DIR, ignore_errors=True)


class PakBakMixin:
    """For games whose original pak is kept beside the slimmed one as `<name>.pak.bak`."""

    def _pak_path(self, game_dir: Path) -> Path:
        raise NotImplementedError

    def backup_files(self, game_dir: Path) -> List[Path]:
        bak = self._pak_path(game_dir).with_suffix(".pak.bak")
        # Without the original pak there is nothing to restore, so a stray .sig in the
        # backup folder does not count as a backup.
        return [bak, *super().backup_files(game_dir)] if bak.is_file() else []

    def delete_backup(self, game_dir: Path) -> None:
        pak = self._pak_path(game_dir)
        if not pak.is_file():
            raise RuntimeError(
                f"{pak.name} is missing, so the backup is the only copy left. Restore it instead."
            )
        super().delete_backup(game_dir)
