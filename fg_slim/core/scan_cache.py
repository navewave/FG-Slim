"""Remembers scan results so unchanged games don't have to be read again.

Entries are tied to the size and modified time of every file the result depends on,
including FG-Slim's own code. Any problem with the cache just means a normal scan.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, List, Optional

from fg_slim.core.base import BACKUP_DIR, GameModule, ScanResult, SlimOption


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "FG-Slim"


def read(name: str) -> Any:
    try:
        return json.loads((data_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(name: str, value: Any) -> None:
    path = data_dir() / name
    tmp = path.with_name(f"{name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(value), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)


# Core files that have no say in what a scan finds.
_NOT_SCANNING = {"gentle.py", "steps.py", "library.py", "updates.py", "update_key.py", "copies.py", "history.py", "log.py"}


def _code_files(mod: GameModule) -> List[Path]:
    if getattr(sys, "frozen", False):
        return [Path(sys.executable)]
    source = sys.modules[type(mod).__module__].__file__
    core = sorted(Path(__file__).parent.glob("*.py"))
    return [Path(source), *(p for p in core if p.name not in _NOT_SCANNING)]


def _tree_hash(folder: Path) -> str:
    """Changes when any file below `folder` is added, removed, resized or rewritten."""
    h = hashlib.md5()
    todo = [str(folder)]
    while todo:
        with os.scandir(todo.pop()) as entries:
            for e in sorted(entries, key=lambda e: e.name):
                if e.name == BACKUP_DIR:
                    continue
                if e.is_dir(follow_symlinks=False):
                    todo.append(e.path)
                else:
                    st = e.stat()
                    h.update(f"{e.path}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "replace"))
    return h.hexdigest()


def _fingerprint(files: List[Path]) -> Optional[List[List[Any]]]:
    try:
        return [
            [str(p), _tree_hash(p)]
            if p.is_dir()
            else [str(p), (st := p.stat()).st_size, st.st_mtime_ns]
            for p in files
        ]
    except OSError:
        return None


def forget(mod: GameModule) -> None:
    """For changes the fingerprint can't see, such as compressing files in place."""
    try:
        (data_dir() / f"scan_{mod.id}.json").unlink(missing_ok=True)
    except OSError:
        pass


def _state(mod: GameModule, game_dir: Path) -> Optional[List[List[Any]]]:
    inputs = mod.scan_inputs(game_dir)
    return _fingerprint(inputs + _code_files(mod)) if inputs else None


def _known(mod: GameModule, state: Optional[List[List[Any]]]) -> Optional[ScanResult]:
    hit = read(f"scan_{mod.id}.json") if state is not None else None
    try:
        if hit["fingerprint"] == state:
            res = hit["result"]
            return ScanResult(
                res["total_bytes"], [SlimOption(**o) for o in res["options"]], res["notes"]
            )
    except (KeyError, TypeError):
        pass
    return None


def known(mod: GameModule, game_dir: Path) -> Optional[ScanResult]:
    """The remembered result, or None when the game has to be read again."""
    return _known(mod, _state(mod, game_dir))


def scan(mod: GameModule, game_dir: Path) -> ScanResult:
    """mod.scan(), skipped when nothing it depends on has changed."""
    before = _state(mod, game_dir)
    if before is None:
        return mod.scan(game_dir)
    if (hit := _known(mod, before)) is not None:
        return hit

    result = mod.scan(game_dir)
    # Don't remember a result if the files changed while they were being read.
    if _state(mod, game_dir) == before:
        save(f"scan_{mod.id}.json", {"fingerprint": before, "result": asdict(result)})
    return result
