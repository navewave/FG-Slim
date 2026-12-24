"""Remembers which archives already had their picture quality lowered.

Doing it twice would shrink the same pictures again. The record is tied to the size of the
rewritten archive, so undoing it or letting Steam download the file again clears it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

_FILE = "_fg_slim_applied.json"


def _load(game_dir: Path) -> Dict[str, Dict[str, int]]:
    try:
        data = json.loads((game_dir / _FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mark(game_dir: Path, option: str, archive: Path) -> None:
    data = _load(game_dir)
    data.setdefault(option, {})[archive.name] = archive.stat().st_size
    (game_dir / _FILE).write_text(json.dumps(data), encoding="utf-8")


def is_marked(game_dir: Path, option: str, archive: Path) -> bool:
    size = _load(game_dir).get(option, {}).get(archive.name)
    return size is not None and archive.is_file() and archive.stat().st_size == size
