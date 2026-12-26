"""Keeps FG-Slim from taking over the PC while it works.

Every pool of threads or processes asks here how many it may have. Together with a lower
priority, that leaves the PC free for whatever else is running.
"""

from __future__ import annotations

import os
import sys

_BELOW_NORMAL = 0x4000
_sharing = 1


def workers(most: int = 64) -> int:
    """How many things to work on at once: half the processor, and never more than `most`."""
    return max(1, min(most, (os.cpu_count() or 2) // 2 // _sharing))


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
