"""Steam library discovery, appmanifest parsing, and install/launch/uninstall helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Dict, Iterator, List, Optional, Set, Tuple

from fg_slim.core import scan_cache

if sys.platform == "win32":
    import winreg

STEAM_VDF_CANDIDATES = (
    Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf"),
    Path(r"C:\Program Files\Steam\steamapps\libraryfolders.vdf"),
    Path(r"C:\Games\Steam\steamapps\libraryfolders.vdf"),
) if sys.platform == "win32" else ()

# Below the home folder: Steam's own package, Debian's, Flatpak's and Snap's.
_LINUX_STEAM = (
    ".local/share/Steam",
    ".steam/steam",
    ".steam/root",
    ".steam/debian-installation",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    "snap/steam/common/.local/share/Steam",
)


def _linux_roots() -> List[Path]:
    """Each Steam folder once; most of these are links to another one."""
    found: List[Path] = []
    for rel in _LINUX_STEAM:
        p = (Path.home() / rel).resolve()
        if p not in found and (p / "steamapps").is_dir():
            found.append(p)
    return found


def _get_registry_steam_vdf() -> Optional[Path]:
    if sys.platform != "win32":
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            val, _ = winreg.QueryValueEx(k, "SteamPath")
            p = Path(val) / "steamapps" / "libraryfolders.vdf"
            if p.is_file():
                return p
    except OSError:
        pass
    return None


@dataclass
class InstalledApp:
    app_id: str
    name: str
    install_dir: Path
    state_flags: int
    size_on_disk: int
    build_id: str = ""
    updated: int = 0  # when Steam last installed or updated it, in seconds since 1970


_LIBRARIES = "libraries"  # in settings.json


def added_libraries() -> List[Path]:
    """`steamapps` folders the player added by hand."""
    from fg_slim.core import scan_cache

    saved = scan_cache.read("settings.json")
    found = saved.get(_LIBRARIES) if isinstance(saved, dict) else None
    return [Path(p) for p in found if isinstance(p, str)] if isinstance(found, list) else []


def _save_libraries(libs: List[Path]) -> None:
    from fg_slim.core import scan_cache

    saved = scan_cache.read("settings.json")
    saved = saved if isinstance(saved, dict) else {}
    saved[_LIBRARIES] = [str(p) for p in libs]
    scan_cache.save("settings.json", saved)
    if added_libraries() != libs:
        raise RuntimeError("The setting couldn't be saved.")


def add_library(folder: Path) -> None:
    """Adds a Steam library. Any folder in it will do, down to a game's own."""
    folder = Path(os.path.abspath(folder))
    tries = [folder / "steamapps", *(p for p in (folder, *folder.parents) if p.name.lower() == "steamapps")]
    lib = next((p for p in tries if (p / "common").is_dir()), None)
    if lib is None:
        raise RuntimeError("That isn't a Steam library. Pick the folder that has \"steamapps\" in it.")
    if any(os.path.normcase(lib) == os.path.normcase(p) for p in get_steam_libraries()):
        raise RuntimeError("FG-Slim already looks there.")
    _save_libraries([*added_libraries(), lib])


def remove_library(lib: Path) -> None:
    """Stops looking in a library that was added by hand. Nothing in it is touched."""
    _save_libraries([p for p in added_libraries() if os.path.normcase(p) != os.path.normcase(lib)])


def get_steam_libraries() -> List[Path]:
    """All `steamapps` folders: the ones Steam lists, and the ones the player added."""
    libs: List[Path] = []
    candidates = list(STEAM_VDF_CANDIDATES)
    reg_vdf = _get_registry_steam_vdf()
    if reg_vdf and reg_vdf not in candidates:
        candidates.insert(0, reg_vdf)
    if sys.platform != "win32":
        candidates = [root / "steamapps" / "libraryfolders.vdf" for root in _linux_roots()]
    for vdf in candidates:
        if not vdf.is_file():
            continue
        txt = vdf.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            p = Path(m.group(1).replace("\\\\", "\\")) / "steamapps"
            if sys.platform != "win32":
                p = p.resolve()
            if p.is_dir() and p not in libs:
                libs.append(p)
        if vdf.parent not in libs and vdf.parent.is_dir():
            libs.append(vdf.parent)
    known = {os.path.normcase(p) for p in libs}
    libs += [p for p in added_libraries() if os.path.normcase(p) not in known and p.is_dir()]
    return libs


def scan_installed_apps() -> Dict[str, InstalledApp]:
    """Return mapping of app_id -> InstalledApp across all Steam libraries."""
    apps: Dict[str, InstalledApp] = {}
    for steamapps in get_steam_libraries():
        for acf in steamapps.glob("appmanifest_*.acf"):
            txt = acf.read_text(encoding="utf-8", errors="replace")
            m_id = re.search(r'"appid"\s+"(\d+)"', txt)
            m_name = re.search(r'"name"\s+"([^"]+)"', txt)
            m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
            m_state = re.search(r'"StateFlags"\s+"(\d+)"', txt)
            m_size = re.search(r'"SizeOnDisk"\s+"(\d+)"', txt)
            m_updated = re.search(r'"LastUpdated"\s+"(\d+)"', txt)
            m_build = re.search(r'"buildid"\s+"(\d+)"', txt)
            if not (m_id and m_dir):
                continue
            app_id = m_id.group(1)
            install_path = steamapps / "common" / m_dir.group(1)
            if not install_path.is_dir():
                continue
            apps[app_id] = InstalledApp(
                app_id=app_id,
                name=m_name.group(1) if m_name else m_dir.group(1),
                install_dir=install_path,
                state_flags=int(m_state.group(1)) if m_state else 0,
                size_on_disk=int(m_size.group(1)) if m_size else 0,
                build_id=m_build.group(1) if m_build else "",
                updated=int(m_updated.group(1)) if m_updated else 0,
            )
    return apps


def find_game_dir(app_id: str, dir_hints: tuple[str, ...] = ()) -> Optional[Path]:
    """Find installed game directory by Steam AppID or folder name fallback."""
    apps = scan_installed_apps()
    if app_id in apps and apps[app_id].state_flags == 4:
        return apps[app_id].install_dir
    for steamapps in get_steam_libraries():
        for hint in dir_hints:
            p = steamapps / "common" / hint
            if p.is_dir() and any(p.iterdir()) and dir_size_bytes(p) > 50_000_000:
                return p
    return None


@contextmanager
def new_archive(tmp: Path, original: Path) -> Iterator[BinaryIO]:
    """Open `tmp` to write a smaller version of `original`; removed again if that fails."""
    require_space_for(original)
    try:
        with open(tmp, "wb") as f:
            yield f
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def require_space_for(original: Path, need: int | None = None) -> None:
    """Rewriting an archive needs room for a second copy (or `need` bytes) while it runs."""
    free = shutil.disk_usage(original.parent).free
    if need is None:
        need = file_size_on_disk(original)
    if free < need:
        raise RuntimeError(
            f"Not enough free space: rewriting {original.name} needs {need / 1e9:.1f} GB "
            f"for a moment, and the drive has {free / 1e9:.1f} GB free."
        )


if sys.platform == "win32":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetCompressedFileSizeW.restype = wintypes.DWORD


def file_size_on_disk(path: Path) -> int:
    """Return actual allocated bytes on disk (handles sparse and compressed files)."""
    if sys.platform == "win32":
        high = wintypes.DWORD(0)
        ctypes.set_last_error(0)
        low = _kernel32.GetCompressedFileSizeW(str(path), ctypes.byref(high))
        if low != 0xFFFFFFFF or ctypes.get_last_error() == 0:
            return (high.value << 32) | low
        return path.stat().st_size
    st = path.stat()
    return min(st.st_size, st.st_blocks * 512)


def dir_size_bytes(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d != "_fg_slim_backup"]
        for fn in files:
            try:
                total += file_size_on_disk(Path(root) / fn)
            except OSError:
                pass
    return total


def _steam_root_candidates() -> List[Path]:
    if sys.platform != "win32":
        return _linux_roots()
    roots: List[Path] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            val, _ = winreg.QueryValueEx(k, "SteamPath")
            roots.append(Path(val))
    except OSError:
        pass
    for c in STEAM_VDF_CANDIDATES:
        roots.append(c.parent.parent)
    return roots


def find_steam_header_image(app_id: str) -> Optional[Path]:
    """Return local Steam librarycache header image path for app_id if available."""
    for root in _steam_root_candidates():
        cache_dir = root / "appcache" / "librarycache" / str(app_id)
        if cache_dir.is_dir():
            for rel in ("header.jpg", "library_header.jpg"):
                p = cache_dir / rel
                if p.is_file():
                    return p
            for p in cache_dir.rglob("library_header.jpg"):
                if p.is_file():
                    return p
            for p in cache_dir.rglob("*header*.jpg"):
                if p.is_file() and "blur" not in p.name.lower():
                    return p
        flat = root / "appcache" / "librarycache" / f"{app_id}_header.jpg"
        if flat.is_file():
            return flat
    return None


def find_steam_cover_image(app_id: str) -> Optional[Path]:
    """Return local Steam portrait (600x900) library art path for app_id if available."""
    for root in _steam_root_candidates():
        cache = root / "appcache" / "librarycache"
        cache_dir = cache / str(app_id)
        if cache_dir.is_dir():
            for name in ("library_600x900.jpg", "library_capsule.jpg"):
                for p in cache_dir.rglob(name):
                    return p
        flat = cache / f"{app_id}_library_600x900.jpg"
        if flat.is_file():
            return flat
    return None


def find_steam_icon_image(app_id: str) -> Optional[Path]:
    """Return the game's icon if available: the sharp one of its shortcut, else Steam's small one."""
    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App {app_id}"
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY) if sys.platform == "win32" else ():
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | view) as k:
                icon = Path(winreg.QueryValueEx(k, "DisplayIcon")[0])
        except OSError:
            continue
        if icon.suffix.lower() == ".ico" and icon.is_file():
            return icon
    for root in _steam_root_candidates():
        cache_dir = root / "appcache" / "librarycache" / str(app_id)
        if cache_dir.is_dir():
            # Top-level 40-char hex .jpg in librarycache/<app_id>/ is Steam's square game icon
            for p in sorted(cache_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in (".jpg", ".png") and len(p.stem) == 40:
                    return p
            for p in sorted(cache_dir.glob("*icon*.jpg")):
                return p
    return None


def _open_in_steam(action: str, app_id: str) -> None:
    """At normal priority: Steam may start from this, and must not take over FG-Slim's lower one."""
    if sys.platform != "win32":
        _start_steam(f"steam://{action}/{app_id}")
        return
    flags = getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(["cmd", "/c", "start", "", f"steam://{action}/{app_id}"], creationflags=flags)


def verify_in_steam(app_id: str) -> None:
    """Steam compares every file with the original and downloads the ones that differ."""
    _open_in_steam("validate", app_id)


Wanted = List[Tuple[str, str]]  # app IDs, each with the launch option it needs

_APPS_SECTION_PATH = ("userlocalconfigstore", "software", "valve", "steam", "apps")
_VDF_SINGLE_KEY_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*(?://.*)?$')
_VDF_KV_LINE_RE = re.compile(r'^(\s*)"((?:[^"\\]|\\.)*)"(\s+)"((?:[^"\\]|\\.)*)"(\s*(?://.*)?)$')


def _count_unescaped_quotes(s: str) -> int:
    count = 0
    escaped = False
    for ch in s:
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            count += 1
    return count


def _steam_command() -> List[str]:
    """What starts Steam on Linux, or an empty list."""
    if steam := shutil.which("steam"):
        return [steam]
    if ".var/app/com.valvesoftware.Steam" in "".join(map(str, _linux_roots())) and shutil.which("flatpak"):
        return ["flatpak", "run", "com.valvesoftware.Steam"]
    return []


def _start_steam(*args: str) -> None:
    command = _steam_command()
    if not command:
        raise OSError("Steam couldn't be found. Open it yourself first.")
    quiet = subprocess.DEVNULL
    subprocess.Popen([*command, *args], stdin=quiet, stdout=quiet, stderr=quiet, start_new_session=True)


def require_closed(game_dir: Path) -> None:
    """Windows itself refuses changes to files that are in use. Linux doesn't, so this looks first."""
    if sys.platform == "win32":
        return
    inside = os.path.realpath(game_dir) + os.sep
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            for f in os.listdir(proc / "fd"):
                if os.readlink(proc / "fd" / f).startswith(inside):
                    raise RuntimeError("The game is open, or Steam is updating it. Wait until it's closed, then try again.")
        except OSError:
            continue  # another user's program, or one that just closed


def find_steam_exe() -> Optional[Path]:
    """Locate steam.exe via Windows registry or standard install paths."""
    if sys.platform == "win32":
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                for val_name in ("SteamExe", "SteamPath"):
                    try:
                        val, _ = winreg.QueryValueEx(k, val_name)
                    except OSError:
                        continue
                    p = Path(val)
                    if p.is_dir():
                        p = p / "steam.exe"
                    if p.is_file():
                        return p
        except OSError:
            pass
    for root in _steam_root_candidates():
        cand = root / "steam.exe"
        if cand.is_file():
            return cand
    return None


def find_localconfig_vdfs() -> List[Path]:
    """Return existing userdata/*/config/localconfig.vdf files under the active Steam root."""
    for root in _steam_root_candidates():
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        vdfs = [p for p in userdata.glob("*/config/localconfig.vdf") if p.is_file()]
        if vdfs:
            vdfs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return vdfs
    return []


def _parse_apps_section_and_patch_vdf(text: str, app_id: str, flag: str) -> Tuple[str, Optional[bool]]:
    """Insert or append `flag` in LaunchOptions for `app_id` strictly inside Steam Apps section.

    Also returns whether that changed anything, or None if the file has no place for it."""
    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    out: List[str] = []

    section_stack: List[str] = []
    pending_key: Optional[str] = None
    in_multiline_quote = False
    apps_indent = "\t\t\t\t"
    app_indent = "\t\t\t\t\t"

    seen_app_block = False
    seen_launch_opts = False
    changed = False
    app_id_str = str(app_id)
    target_app_path = _APPS_SECTION_PATH + (app_id_str,)

    for line in lines:
        raw_no_eol = line.rstrip("\r\n")
        stripped = raw_no_eol.strip()

        if in_multiline_quote:
            out.append(line)
            if _count_unescaped_quotes(raw_no_eol) % 2 == 1:
                in_multiline_quote = False
            continue

        if stripped == "{":
            if pending_key is not None:
                section_stack.append(pending_key)
                indent = raw_no_eol[: len(raw_no_eol) - len(raw_no_eol.lstrip(" \t"))]
                if tuple(section_stack) == _APPS_SECTION_PATH:
                    apps_indent = indent
                elif tuple(section_stack) == target_app_path:
                    seen_app_block = True
                    app_indent = indent
            else:
                section_stack.append("")
            pending_key = None
            out.append(line)
            continue

        if stripped == "}":
            cur_path = tuple(section_stack)
            if cur_path == target_app_path and not seen_launch_opts:
                out.append(f'{app_indent}\t"LaunchOptions"\t\t"{flag}"{eol}')
                seen_launch_opts = True
                changed = True
            elif cur_path == _APPS_SECTION_PATH and not seen_app_block:
                out.append(f'{apps_indent}\t"{app_id_str}"{eol}')
                out.append(f'{apps_indent}\t{{{eol}')
                out.append(f'{apps_indent}\t\t"LaunchOptions"\t\t"{flag}"{eol}')
                out.append(f'{apps_indent}\t}}{eol}')
                seen_app_block = True
                seen_launch_opts = True
                changed = True
            elif cur_path == _APPS_SECTION_PATH[:-1] and not seen_app_block:
                # An account that hasn't kept anything about a game yet.
                inner = raw_no_eol[: len(raw_no_eol) - len(raw_no_eol.lstrip(" \t"))] + "\t"
                for depth, part in (
                    (0, '"apps"'), (0, "{"), (1, f'"{app_id_str}"'), (1, "{"),
                    (2, f'"LaunchOptions"\t\t"{flag}"'), (1, "}"), (0, "}"),
                ):
                    out.append(inner + "\t" * depth + part + eol)
                seen_app_block = True
                seen_launch_opts = True
                changed = True
            if section_stack:
                section_stack.pop()
            pending_key = None
            out.append(line)
            continue

        m_key = _VDF_SINGLE_KEY_RE.match(stripped)
        if m_key:
            pending_key = m_key.group(1).lower()
            out.append(line)
            continue

        pending_key = None
        if tuple(section_stack) == target_app_path:
            m_kv = _VDF_KV_LINE_RE.match(raw_no_eol)
            if m_kv and m_kv.group(2).lower() == "launchoptions":
                seen_launch_opts = True
                indent, key_name, sep, val, trailing = m_kv.groups()
                # Whatever stands before %command% isn't for the game.
                if flag in val.rpartition("%command%")[2].split():
                    out.append(line)
                else:
                    new_val = f"{val} {flag}".strip() if val.strip() else flag
                    line_eol = line[len(raw_no_eol):] or eol
                    out.append(f'{indent}"{key_name}"{sep}"{new_val}"{trailing}{line_eol}')
                    changed = True
                continue

        if _count_unescaped_quotes(raw_no_eol) % 2 == 1:
            in_multiline_quote = True
        out.append(line)

    return ("".join(out) if changed else text), (changed if seen_launch_opts else None)


# The launch options FG-Slim added while Steam was closed, by app ID. "" for one it still has to add.
_ADDED = "steam_options.json"


def _added() -> Dict[str, str]:
    known = scan_cache.read(_ADDED)
    return known if isinstance(known, dict) else {}


def launch_option_after_trim(app_id: str, flag: str) -> bool:
    """Whether FG-Slim added `flag` before and it is still there, so Steam can stay open.
    If not, it counts as missing until `apply_steam_launch_options` is done."""
    known = _added()
    if known.get(app_id) == flag and has_steam_launch_option(app_id, flag):
        return True
    scan_cache.save(_ADDED, {**known, app_id: ""})
    return False


def has_steam_launch_option(app_id: str, flag: str) -> bool:
    """Whether the account used last has `flag` in the Launch Options of `app_id`.

    Steam doesn't write changes down right away, so this can be behind while it is open."""
    if _added().get(app_id) == "":
        return False
    for vdf in find_localconfig_vdfs():
        try:
            txt = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        _, changed = _parse_apps_section_and_patch_vdf(txt, app_id, flag)
        if changed is not None:
            return not changed
    return False


def _program(pid: str) -> str:
    """The name of a running program on Linux, or "". One that ended may stay listed for a while."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(errors="replace")
    except OSError:
        return ""
    name, _, rest = stat.partition("(")[2].rpartition(")")
    return "" if rest.split()[0] in "ZX" else name


def _is_steam_running() -> bool:
    if sys.platform != "win32":
        return any(_program(p) == "steam" for p in os.listdir("/proc") if p.isdigit())
    kwargs = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    res = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq steam.exe", "/NH"],
        capture_output=True,
        text=True,
        check=False,
        **kwargs,
    )
    return "steam.exe" in res.stdout.lower()


def _opened_from_steam() -> bool:
    """Whether closing Steam would close FG-Slim along with it. Only matters on Linux."""
    return sys.platform != "win32" and bool(
        os.environ.get("SteamGameId") or os.environ.get("GAMESCOPE_WAYLAND_DISPLAY")
    )


# What the desktop needs to show a program. The rest of what Steam sets is for games.
_DESKTOP_VARS = (
    "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
    "KDE_FULL_SESSION", "KDE_SESSION_VERSION", "LANG", "PATH", "FG_SLIM_HOME", "PYTHONNOUSERSITE",
)


_HELPER = "fg-slim-steam-"


def finish_after_closing(game_ids: List[str], app_pid: int) -> str:
    """Has the system's own service manager run `main.py --finish-launch-options`, so it goes on
    when FG-Slim and Steam close, however that happens. Takes the place of an earlier one."""
    main = Path(__file__).resolve().parents[2] / "main.py"
    kept = [f"--setenv={v}={os.environ[v]}" for v in _DESKTOP_VARS if os.environ.get(v)]
    gaming = ["--gaming"] if os.environ.get("GAMESCOPE_WAYLAND_DISPLAY") else []
    command = [
        # Steam is started from there, and has to stay open once the rest is done.
        "systemd-run", "--user", "--collect", "--quiet", "--property=KillMode=process",
        f"--unit={_HELPER}{time.time_ns()}", *kept,
        sys.executable, str(main), "--game", game_ids[0], "--also", ",".join(game_ids[1:]), "--finish-launch-options", str(app_pid), *gaming,
    ]
    try:
        subprocess.run(["systemctl", "--user", "stop", f"{_HELPER}*"], capture_output=True, timeout=15)
        subprocess.run(command, check=True, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            "FG-Slim was opened from Steam, and this system doesn't let it go on without it. "
            "Open FG-Slim from the app menu instead"
        ) from exc
    return "Steam gets the setting as soon as FG-Slim is closed."


def _reapers() -> Set[str]:
    """Steam starts each game through a program with this name, which stays until the game ends."""
    return {p for p in os.listdir("/proc") if p.isdigit() and _program(p) == "reaper"}


def _above(pid: str) -> Set[str]:
    """The programs that started this one, up to the first."""
    found: Set[str] = set()
    while pid not in found and pid not in ("", "0"):
        found.add(pid)
        try:
            pid = Path(f"/proc/{pid}/stat").read_text(errors="replace").rpartition(")")[2].split()[1]
        except (OSError, IndexError):
            break
    return found


def finish_launch_options(wanted: Wanted, app_pid: int, gaming: bool) -> str:
    """The rest of it: waits for FG-Slim to close, then does what needs Steam closed."""
    ours = _above(str(app_pid))
    while _program(str(app_pid)):
        time.sleep(0.3)
    # Closing Steam would close a game that is still open. FG-Slim's own entry in Steam doesn't count.
    while _reapers() - ours:
        time.sleep(2)
    # Gaming Mode opens Steam again by itself.
    return apply_steam_launch_options(wanted, restart_steam=not gaming, on_its_own=True)


def _game_running() -> bool:
    """Whether a game that Steam started is open. Closing Steam would close it too."""
    if sys.platform != "win32":
        return bool(_reapers())
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return bool(winreg.QueryValueEx(k, "RunningAppID")[0])
    except OSError:
        return False


def _patch_all(text: str, wanted: Wanted) -> Tuple[str, Optional[bool]]:
    """`text` with every option in it, and the same answer as for a single one."""
    states = []
    for app_id, flag in wanted:
        text, changed = _parse_apps_section_and_patch_vdf(text, app_id, flag)
        states.append(changed)
    return text, None if None in states else any(states)


def apply_steam_launch_options(wanted: Wanted, restart_steam: bool = True, on_its_own: bool = False) -> str:
    """Add launch options, each an app ID and a flag, restarting Steam once if it is running.
    What Steam wrote down only counts once it is closed, so it restarts even if they seem to be there.
    `launch_option_after_trim` says when this isn't needed.

    `on_its_own`: this doesn't depend on Steam, even if the settings around it look that way."""
    flags_text = " ".join(sorted({flag for _, flag in wanted}))
    vdfs = find_localconfig_vdfs()
    if not vdfs:
        raise RuntimeError("Could not find Steam userdata localconfig.vdf.")

    states = [
        _patch_all(vdf.read_text(encoding="utf-8", errors="replace"), wanted)[1]
        for vdf in vdfs
    ]
    if not any(states) and False not in states:
        raise RuntimeError(f"Steam's settings file couldn't be read. Add {flags_text} to the game's Launch Options in Steam.")

    was_running = _is_steam_running()
    if was_running and not on_its_own and _opened_from_steam():
        # Closing Steam would close FG-Slim along with it.
        raise RuntimeError(
            f"Steam has to close for this, and FG-Slim was opened from Steam. Open FG-Slim in Desktop "
            f"Mode, or add {flags_text} yourself in the game's Properties in Steam, under Launch Options."
        )
    if was_running and not on_its_own and _game_running():
        raise RuntimeError("A game is running. Close it first, because Steam has to restart.")
    steam_exe = find_steam_exe() if sys.platform == "win32" else next(map(Path, _steam_command()), None)
    if was_running:
        if not steam_exe:
            raise RuntimeError("Steam is open but couldn't be closed. Close it yourself and try again.")
        kwargs = {}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        if sys.platform == "win32":
            subprocess.Popen([str(steam_exe), "-shutdown"], **kwargs)
        else:
            _start_steam("-shutdown")
        deadline = time.monotonic() + (15.0 if sys.platform == "win32" else 40.0)
        while time.monotonic() < deadline:
            if not _is_steam_running():
                break
            # Gaming Mode opens Steam again soon after.
            time.sleep(0.5 if sys.platform == "win32" else 0.05)
        else:
            raise RuntimeError(
                "Steam didn't close in time. Close it yourself and try again."
            )

    patched_count = 0
    for vdf in vdfs:
        txt = vdf.read_text(encoding="utf-8", errors="replace")
        new_txt, changed = _patch_all(txt, wanted)
        if not changed:
            continue
        bak = vdf.with_suffix(".vdf.fg_slim.bak")
        if not bak.exists():
            shutil.copy2(vdf, bak)
        tmp = vdf.with_suffix(".vdf.fg_slim.tmp")
        tmp.write_text(new_txt, encoding="utf-8", newline="")
        os.replace(tmp, vdf)
        patched_count += 1

    scan_cache.save(_ADDED, {**_added(), **dict(wanted)})
    summary = f"Added '{flags_text}' to Steam Launch Options ({patched_count} config)" if patched_count \
        else f"Steam launch option '{flags_text}' is already configured"
    if was_running and restart_steam and steam_exe:
        flags = 0
        if hasattr(subprocess, "DETACHED_PROCESS"):
            flags |= subprocess.DETACHED_PROCESS
        if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        flags |= getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0)
        if sys.platform == "win32":
            subprocess.Popen([str(steam_exe)], creationflags=flags)
        else:
            _start_steam()
        return summary + ". Steam was restarted."

    return summary + "."
