"""Automated Windows game launch, crash detection, input sending, and screenshot harness."""

from __future__ import annotations

import ctypes
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import ImageGrab

user32 = ctypes.windll.user32

VK_MAP = {
    "enter": 0x0D,
    "return": 0x0D,
    "space": 0x20,
    "esc": 0x1B,
    "escape": 0x1B,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "w": 0x57,
    "a": 0x41,
    "s": 0x53,
    "d": 0x44,
    "b": 0x42,
    "g": 0x47,
    "h": 0x48,
    "u": 0x55,
    "i": 0x49,
    "z": 0x5A,
    "x": 0x58,
    "c": 0x43,
    "j": 0x4A,
    "k": 0x4B,
    "tab": 0x09,
    "backspace": 0x08,
}

CRASH_KEYWORDS = (
    "fatal error",
    "lowlevelfatalerror",
    "failed to open",
    "crashreporter",
    "ue4-",
    "the application has crashed",
    "corrupt",
)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("padding", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUT_UNION)]


assert ctypes.sizeof(INPUT) == 40, f"Unexpected INPUT size: {ctypes.sizeof(INPUT)}"


def send_key(key_name: str, hold_s: float = 0.08) -> None:
    vk = VK_MAP[key_name.lower()]
    scan = user32.MapVirtualKeyW(vk, 0)
    ext = 0x0001 if key_name.lower() in ("up", "down", "left", "right") else 0
    inp_down = INPUT(type=1)
    inp_down.u.ki = KEYBDINPUT(wVk=0, wScan=scan, dwFlags=0x0008 | ext, time=0, dwExtraInfo=0)
    inp_up = INPUT(type=1)
    inp_up.u.ki = KEYBDINPUT(wVk=0, wScan=scan, dwFlags=0x0008 | 0x0002 | ext, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
    time.sleep(hold_s)
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


def enum_visible_windows() -> List[Tuple[int, int, str]]:
    """Return list of (hwnd, pid, title) for visible top-level windows."""
    res: List[Tuple[int, int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        res.append((hwnd, pid.value, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return res


def find_crash_windows() -> List[str]:
    hits = []
    for _, _, title in enum_visible_windows():
        tl = title.lower()
        if any(k in tl for k in CRASH_KEYWORDS):
            hits.append(title)
    return hits


def focus_window_by_pid(pids: set[int]) -> Optional[int]:
    kernel32 = ctypes.windll.kernel32
    for hwnd, pid, title in enum_visible_windows():
        if pid in pids and not any(k in title.lower() for k in CRASH_KEYWORDS):
            fg = user32.GetForegroundWindow()
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            cur_tid = kernel32.GetCurrentThreadId()
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, fg_tid, True)
            if user32.IsIconic(hwnd):
                user32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
            return hwnd
    return None


def capture_screenshot(out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = ImageGrab.grab()
    img.save(out_path)
    return out_path


def get_pids_by_exe(exe_names: Tuple[str, ...]) -> set[int]:
    pids: set[int] = set()
    out = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"], text=True, errors="replace")
    targets = {e.lower() for e in exe_names}
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() in targets:
            try:
                pids.add(int(parts[1]))
            except ValueError:
                pass
    return pids


def kill_exes(exe_names: Tuple[str, ...]) -> None:
    for name in exe_names:
        subprocess.run(["taskkill", "/F", "/IM", name], capture_output=True)
