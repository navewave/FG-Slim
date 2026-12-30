"""Builds the app for Linux and the Steam Deck: dist/FG-Slim-Linux-SteamDeck-Portable.tar.gz.

Run on Linux, before tools/build_release.py on Windows, with a Python from python-build-standalone
(github.com/astral-sh) that has the packages in build_release.PACKAGES. That Python goes along.
The system it runs on should be an old one: the app needs a glibc at least as new as the one here.

The libraries in tools that the game scripts use on Linux are built too.
"""

from __future__ import annotations

import io
import os
import re
import sys
import tarfile
from pathlib import Path

import build_release as release
from build_release import GUI, ROOT, SKIP_STDLIB, Bundle, add_packages, cargo_build, compiled

PYTHON = "python/bin/python3"
VERSION = f"python{sys.version_info.major}.{sys.version_info.minor}"
SKIP_MODULES = re.compile(r"^(_tkinter|_xx|xx|_curses|_dbm|readline)")
RUNS = {"FG-Slim", PYTHON}

READ_ME = """FG-Slim {version} for Linux and the Steam Deck

Install
1. Extract this folder to a permanent location, such as your home folder.
2. Open FG-Slim. On a Steam Deck, do this in Desktop Mode.
   If asked, choose "Execute" or "Launch".

Gaming Mode
Right-click FG-Slim in the app menu and choose "Add to Steam".

Uninstall
Delete this folder and ~/.local/share/FG-Slim.

Licenses: THIRD-PARTY.md and the licenses folder.
"""


def add_python(b: Bundle) -> None:
    base = Path(sys.base_prefix)
    lib = base / "lib" / VERSION
    b.add(PYTHON, (base / "bin" / VERSION).read_bytes())
    for p in sorted(lib.rglob("*.py")):
        name = p.relative_to(lib).as_posix()
        if SKIP_STDLIB.isdisjoint(p.relative_to(lib).parts):
            b.add(f"python/lib/{VERSION}/{name}c", compiled(p.read_bytes(), name))
    for p in sorted((lib / "lib-dynload").iterdir()):
        if not SKIP_MODULES.search(p.name):
            b.add(f"python/lib/{VERSION}/lib-dynload/{p.name}", p.read_bytes())
    b.add("licenses/python.txt", (lib / "LICENSE.txt").read_bytes())
    add_packages(b, f"python/lib/{VERSION}/site-packages")


def write_tar(out: Path, b: Bundle) -> None:
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with tarfile.open(tmp, "w:gz", compresslevel=9) as t:
        for name, data in sorted(b.files.items()):
            info = tarfile.TarInfo(f"FG-Slim/{name}")
            info.size, info.mode = len(data), 0o755 if name in RUNS else 0o644
            info.mtime = int(os.environ.get("SOURCE_DATE_EPOCH") or (ROOT / "main.py").stat().st_mtime)
            t.addfile(info, io.BytesIO(data))
    os.replace(tmp, out)


def main() -> None:
    if sys.platform != "linux":
        raise SystemExit("Run this on Linux.")
    version = release.app_version()
    for name in ("unkraken", "texpack"):
        (ROOT / "tools" / f"lib{name}.so").write_bytes(cargo_build(ROOT / "rust" / name, f"lib{name}.so"))
    b = Bundle()
    b.add("FG-Slim", cargo_build(GUI, "fg-slim-gui"))
    pack = Bundle()
    for name, data in release.scripts():
        pack.add(name, data)
    b.files.update(release.only_for("linux", pack.files))
    add_python(b)
    release.check_imports(b, PYTHON)
    b.add("licenses/rust-packages.txt", release.rust_licenses(GUI, ROOT / "rust" / "texpack").encode())
    b.add("READ ME.txt", READ_ME.format(version=version).encode())
    # File managers don't show what is listed here, so only what matters to people is left.
    shown = {"FG-Slim", "READ ME.txt"}
    b.add(".hidden", "".join(f"{n}\n" for n in sorted({f.split("/")[0] for f in b.files} - shown)).encode())
    out = ROOT / "dist" / release.LINUX_PORTABLE
    write_tar(out, b)
    print(f"{out}  {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
