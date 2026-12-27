"""A small log of what was done to which game, for when something goes wrong or takes long.

It stays on the PC, in log.txt next to the settings. The home folder's name is left out.
"""

from __future__ import annotations

import platform
import sys
import time
import traceback
from pathlib import Path
from typing import Callable, List, Optional

from fg_slim import __version__
from fg_slim.core import gentle, steps
from fg_slim.core.scan_cache import data_dir

_MOST = 200_000  # bytes, before the older half goes


def _asleep() -> float:
    """A count of seconds that only goes up while the PC sleeps."""
    try:
        if sys.platform == "win32":
            import ctypes

            awake = ctypes.c_ulonglong()
            ctypes.WinDLL("kernel32").QueryUnbiasedInterruptTime(ctypes.byref(awake))
            return time.monotonic() - awake.value / 1e7
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)
    except (AttributeError, OSError):
        return 0.0


def _system() -> str:
    try:
        return platform.freedesktop_os_release()["PRETTY_NAME"]
    except (AttributeError, KeyError, OSError):
        return f"{platform.system()} {platform.release()}"


def _clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}"


def write(text: str) -> None:
    """Never gets in the way of the work: without a log, everything else still goes on."""
    path = data_dir() / "log.txt"
    home = str(Path.home())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > _MOST:
            kept = path.read_bytes()[-_MOST // 2:]
            path.write_bytes(kept[kept.find(b"\n") + 1:])
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            f.write(text.replace(home, "~").replace(home.replace("\\", "\\\\"), "~") + "\n")
    except OSError:
        pass


class Run:
    """One change to one game. A run without a last line was stopped halfway."""

    def __init__(self, what: str) -> None:
        self._began, self._slept = time.time(), _asleep()
        self._now: List[str] = []
        write(
            f"\n{time.strftime('%Y-%m-%d %H:%M:%S')}  {what}\n"
            f"  scripts {__version__}, {_system()}, {gentle.workers()} threads"
        )

    def _at(self) -> str:
        return _clock(time.time() - self._began)

    def watch(self, report: Callable[[int, int, str], None]) -> Callable[[int, int, str], None]:
        """The same `report`, with a line in the log whenever other changes are begun."""

        def both(current: int, total: int, message: str) -> None:
            now = steps.state()["now"]
            if now != self._now:
                self._now = now
                if now:
                    write(f"  {self._at()}  {', '.join(now)}")
            report(current, total, message)

        return both

    def end(self, summary: str, error: Optional[BaseException] = None) -> None:
        slept = _asleep() - self._slept
        nap = f" ({_clock(slept)} of it asleep)" if slept > 5 else ""
        write(f"  {self._at()}  {'FAILED' if error else 'done'}{nap}: {summary}")
        if error:
            write("".join(traceback.format_exception(type(error), error, error.__traceback__)).rstrip())
