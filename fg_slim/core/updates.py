"""Gets newer game scripts and newer versions of the app from FG-Slim's own releases.

A release has a signed list, update.json, of the newest app and the newest scripts. Nothing is
used unless the list was signed with our key and the download matches the list.

New scripts go in a folder of their own next to the settings, so the ones that came with the
app always stay as they were. A new app is only unpacked here. The program puts it in place,
because this Python is one of the files that get replaced.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterator, Optional, Tuple

from fg_slim.core import scan_cache, update_key

REPO = "navewave/FG-Slim"
RELEASES = f"https://github.com/{REPO}/releases"
LIST = "update.json"
SIGNED_FOR = b"FG-Slim update 1\n"
WINDOWS = sys.platform == "win32"
# The app for this system in the list. Copies from before there was one for Linux only know "app".
OURS = "app" if WINDOWS else "app_linux"
PROGRAM = ("FG-Slim.exe", "python/python.exe") if WINDOWS else ("FG-Slim", "python/bin/python3")
# Far above what these really are; only there to stop at some point.
MOST = {"app": 300_000_000, "app_linux": 300_000_000, "scripts": 50_000_000}
MOST_UNPACKED = 1_000_000_000

Progress = Optional[Callable[[int, int], None]]


def number(version: str) -> Tuple[int, ...]:
    parts = [int(n) for n in re.findall(r"\d+", version)[:3]]
    return tuple(parts + [0] * (3 - len(parts)))


def _open(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "FG-Slim"}), timeout=20)


def _checked(name: str, entry: Any) -> Dict[str, Any]:
    """One item of the list. Raises ValueError when something about it is off."""
    entry = dict(entry)
    for key in ("version", "tag", "file"):
        if not re.fullmatch(r"[\w.-]{1,80}", entry[key]):
            raise ValueError(key)
    if not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) or not 0 < int(entry["size"]) <= MOST[name]:
        raise ValueError("size")
    entry["notes"] = str(entry.get("notes") or "")[:300]
    return entry


def read_list(raw: bytes) -> Dict[str, Dict[str, Any]]:
    """The signed list. Raises ValueError for one that isn't ours."""
    from Crypto.Signature import eddsa

    outer = json.loads(raw)
    body = outer["body"].encode()
    key = eddsa.import_public_key(bytes.fromhex(update_key.PUBLIC))
    eddsa.new(key, "rfc8032").verify(SIGNED_FOR + body, bytes.fromhex(outer["signature"]))
    listed = json.loads(body)
    found = {name: _checked(name, listed[name]) for name in ("app", "scripts")}
    if "app_linux" in listed:
        found["app_linux"] = _checked("app_linux", listed["app_linux"])
    return found


def fetch_list() -> Dict[str, Dict[str, Any]]:
    """Raises RuntimeError with a reason to show."""
    if not update_key.PUBLIC:
        raise RuntimeError("This copy of FG-Slim isn't set up for updates.")
    try:
        with _open(f"{RELEASES}/latest/download/{LIST}") as reply:
            raw = reply.read(1_000_000)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError("There's no release to compare with yet.") from None
        raise RuntimeError("GitHub didn't answer. Try again later.") from None
    except OSError:
        raise RuntimeError("Couldn't reach GitHub. Check your internet connection.") from None
    try:
        return read_list(raw)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RuntimeError("The update list couldn't be verified, so it was ignored.") from None


def _download(name: str, entry: Dict[str, Any], to: Path, progress: Progress) -> None:
    size, got, h = int(entry["size"]), 0, hashlib.sha256()
    try:
        with _open(f"{RELEASES}/download/{entry['tag']}/{entry['file']}") as reply, open(to, "wb") as out:
            while part := reply.read(256 * 1024):
                got += len(part)
                if got > size:
                    break
                h.update(part)
                out.write(part)
                if progress:
                    progress(got, size)
    except OSError as exc:
        if isinstance(exc, PermissionError):
            raise RuntimeError(f"FG-Slim can't write to {to.parent}.") from None
        raise RuntimeError("The download stopped. Check your internet connection and free space.") from None
    if got != size or h.hexdigest() != entry["sha256"]:
        raise RuntimeError("The download was damaged, so it wasn't used. Try again.")


def _packed_files(packed: Path) -> Iterator[Tuple[str, int, bool, BinaryIO]]:
    """The name, size, contents of every file in a zip or tar, and whether it is a program."""
    if zipfile.is_zipfile(packed):
        with zipfile.ZipFile(packed) as z:
            for i in z.infolist():
                if not i.is_dir():
                    with z.open(i) as src:
                        yield i.filename, i.file_size, False, src
        return
    with tarfile.open(packed) as t:
        for m in t:
            if m.isdir():
                continue
            src = t.extractfile(m) if m.isreg() else None
            if src is None:  # a link, which could point anywhere
                raise RuntimeError("The update has a file that doesn't belong in it, so it wasn't used.")
            yield m.name, m.size, bool(m.mode & 0o100), src


def _unpack(packed: Path, to: Path, below: str) -> None:
    """Unpacks what is in the folder `below` of the zip or tar. Its hash was already checked."""
    total = 0
    for name, size, runs, src in _packed_files(packed):
        total += size
        if total > MOST_UNPACKED:
            raise RuntimeError("The update is larger than it should be, so it wasn't used.")
        parts = name.split("/")
        if parts[0] != below or any(p in ("", ".", "..") or set(p) & set('\\:*?"<>|') for p in parts):
            raise RuntimeError("The update has a file that doesn't belong in it, so it wasn't used.")
        target = to.joinpath(*parts[1:])
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        if runs:
            target.chmod(0o755)


def packs_dir() -> Path:
    return scan_cache.data_dir() / "scripts"


def get_scripts(entry: Dict[str, Any], app: str, current: str) -> bool:
    """Puts newer scripts in place, for the next time FG-Slim opens. True when they are there."""
    version = entry["version"]
    if number(version) <= number(current) or number(str(entry.get("needs_app") or "0")) > number(app):
        return False
    home = packs_dir()
    place = home / version
    if place.exists():
        return not (place / "bad").exists()
    tmp = home / f".new-{os.getpid()}"
    packed = tmp.with_suffix(".zip")
    try:
        home.mkdir(parents=True, exist_ok=True)
        _download("scripts", entry, packed, None)
        _unpack(packed, tmp, "scripts")
        if not (tmp / "main.py").is_file() or not (tmp / "fg_slim" / "__init__.py").is_file():
            raise RuntimeError("The new game scripts aren't complete, so they weren't used.")
        (tmp / "needs_app").write_text(str(entry.get("needs_app") or "0"))
        # Being there under its final name is what makes a pack count, so that comes last.
        os.replace(tmp, place)
    except OSError:
        raise RuntimeError("The new game scripts couldn't be saved.") from None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        packed.unlink(missing_ok=True)
    _tidy(home, current)
    return True


def _tidy(home: Path, current: str) -> None:
    """Keeps the pack in use and newer ones."""
    for p in home.iterdir():
        if p.is_dir() and re.fullmatch(r"[\d.]+", p.name) and number(p.name) < number(current):
            shutil.rmtree(p, ignore_errors=True)


def check(app: str, scripts: str, get: bool) -> Dict[str, Any]:
    """What is newer than this. With `get`, newer scripts are fetched right away."""
    listed = fetch_list()
    new = listed.get(OURS)
    newer = new is not None and number(new["version"]) > number(app)
    return {
        "app": {"version": new["version"], "notes": new["notes"], "size": new["size"]} if newer else None,
        "scripts": get and get_scripts(listed["scripts"], app, scripts),
    }


def get_app(app: str, folder: Path, progress: Progress) -> str:
    """Unpacks a newer app in `folder`/.update/new. Returns its version."""
    entry = fetch_list().get(OURS)
    if entry is None or number(entry["version"]) <= number(app):
        raise RuntimeError("You already have the newest version.")
    work = folder / ".update"
    packed, new = work / "packed", work / "new"
    try:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        _download("app", entry, packed, progress)
        _unpack(packed, new, "FG-Slim")
        packed.unlink()
        if not all((new / n).is_file() for n in ("main.py", *PROGRAM)):
            raise RuntimeError("The new version isn't complete, so it wasn't used.")
    except (OSError, RuntimeError) as exc:
        shutil.rmtree(work, ignore_errors=True)
        if isinstance(exc, OSError):
            raise RuntimeError(f"FG-Slim can't write to its own folder, {folder}.") from None
        raise
    return entry["version"]
