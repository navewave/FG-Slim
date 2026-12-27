"""Which of the picked changes is being worked on, for the interface's list of steps.

Games call `begin` before each change. Changes that are made in one go are begun together.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

_Report = Optional[Callable[[int, int, str], None]]

_now: List[str] = []
_done: Set[str] = set()
_part: Optional[float] = None
_share: Optional[float] = None
_whole: Optional[float] = None


def begin(ids: Iterable[str], progress_cb: _Report = None) -> None:
    """These changes are next; whatever was being worked on is done."""
    global _now, _part, _share
    ids = sorted(ids)
    if ids == _now:
        return
    _done.update(_now)
    _done.difference_update(ids)
    _now, _part, _share = ids, None, None
    if progress_cb:
        progress_cb(0, 0, "")


def finish(progress_cb: _Report = None) -> None:
    begin((), progress_cb)


def reset() -> None:
    global _now, _part, _share, _whole
    _now, _part, _share, _whole = [], None, None, None
    _done.clear()


def state() -> Dict[str, Any]:
    """`part` is how far the current changes are (0 to 1), or None to go by the overall count.

    `whole` is how far all changes together are, for games that can tell.
    """
    out = {"now": _now, "part": _share if _part is None else _part, "done": sorted(_done)}
    if _whole is not None:
        out["whole"] = _whole
    return out


def worked(share: float, whole: Optional[float] = None) -> None:
    """How much of the work is done (0 to 1), when the files take very different times.

    Goes before a report, whose count is then only shown. `share` is about what that count is
    about, and `whole` about everything the game does.
    """
    global _share, _whole
    _share = min(1.0, share)
    if whole is not None:
        _whole = min(1.0, whole)


def along(ids: Sequence[str]) -> Callable[[int], None]:
    """For a list of files that is done in order. `ids` holds the change each file is for.

    Returns a function to call with the number of files that are finished.
    """
    first: Dict[str, int] = {}
    count: Dict[str, int] = {}
    for i, name in enumerate(ids):
        first.setdefault(name, i)
        count[name] = count.get(name, 0) + 1

    def at(finished: int) -> None:
        global _part
        if not ids:
            return
        name = ids[min(finished, len(ids) - 1)]
        begin([name])
        _part = min(1.0, max(0, finished - first[name]) / count[name])

    at(0)
    return at


def by_size(progress_cb: _Report, files: Sequence[Path]) -> Iterator[Tuple[Path, _Report]]:
    """For changes that go through several large files, one after the other.

    Yields each file with the callback to use for it, so its own count from start to end only
    fills that file's share of the whole.
    """
    sizes = [p.stat().st_size for p in files]
    total, before = max(1, sum(sizes)), 0
    for p, size in zip(files, sizes):
        _forget_share()
        yield p, within(progress_cb, before / total, (before + size) / total)
        before += size


def _forget_share() -> None:
    global _share
    _share = None


def within(progress_cb: _Report, start: float, end: float) -> _Report:
    """Reports to `progress_cb`, with the current changes going from `start` to `end`."""
    if progress_cb is None:
        return None

    def report(current: int, total: int, message: str) -> None:
        global _part
        share = _share
        if share is None:
            share = min(1.0, current / total) if total > 0 else 0.0
        _part = start + (end - start) * share
        progress_cb(current, total, message)

    return report
