"""Keeps FG-Slim from taking over the PC while it works.

Every pool of threads or processes asks here how many it may have. Together with a lower
priority, that leaves the PC free for whatever else is running.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Optional

_BELOW_NORMAL = 0x4000
_sharing = 1
_part: Optional[float] = None


def _share() -> float:
    """Half the processor. A Steam Deck rarely has something else to do, so a little more there."""
    global _part
    if _part is None:
        _part = 0.5
        try:
            with open("/sys/devices/virtual/dmi/id/sys_vendor") as f:
                if f.read().strip() == "Valve":
                    _part = 0.625
        except OSError:
            pass
    return _part


def workers(most: int = 64) -> int:
    """How many things to work on at once: a share of the processor, and never more than `most`."""
    return max(1, min(most, int((os.cpu_count() or 2) * _share()) // _sharing))


def share_with(processes: int) -> None:
    """Called at the start of a process that works next to others, so they split what there is."""
    global _sharing
    _sharing = max(1, processes)


def step_back() -> None:
    """Lets every other program go first. Programs started from here do the same."""
    try:
        if sys.platform == "win32":
            import ctypes

            k = ctypes.WinDLL("kernel32")
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), _BELOW_NORMAL)
        else:
            os.nice(5)
    except OSError:
        pass


def stay_awake() -> None:
    """Keeps the PC from going to sleep until this program ends. The screen may still go dark."""
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.WinDLL("kernel32").SetThreadExecutionState(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            return
        quiet = subprocess.DEVNULL
        wait = ["tail", f"--pid={os.getpid()}", "-f", "/dev/null"]
        for command in (
            ["systemd-inhibit", "--what=idle:sleep", "--who=FG-Slim", "--why=Changing a game", *wait],
            ["kde-inhibit", "--power", *wait],
        ):
            if shutil.which(command[0]):
                subprocess.Popen(command, stdin=quiet, stdout=quiet, stderr=quiet, start_new_session=True)
    except OSError:
        pass
