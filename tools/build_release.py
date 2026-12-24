"""Builds the ready-to-use zip: dist/FG-Slim-<version>.zip, with Python included.

Run with: python tools/build_release.py

Python and its packages are taken from the Python that runs this script. The zip is not
made if a personal path (this PC's user folder or project folder) turns up in any file.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
GUI = ROOT / "gui-rs"
TARGET = "x86_64-pc-windows-msvc"
PACKAGES = ("numpy", "pillow", "pycryptodome")
TAG = f"python{sys.version_info.major}{sys.version_info.minor}"

# Not used by the game scripts.
SKIP_STDLIB = {
    "__pycache__", "ensurepip", "idlelib", "lib2to3", "pydoc_data", "site-packages", "test",
    "tkinter", "turtledemo", "venv",
}
SKIP_DLLS = re.compile(r"_test|_tkinter|_ctypes_test|t[ck]l?\d+t|^xx", re.I)
SKIP_PACKAGE_FILES = re.compile(r"(^|/)(tests|SelfTest|__pycache__|include)/|\.(pyi|lib|a|h|c|pxd|pyx)$|/_avif\.")
SKIP_SCRIPTS = {"fg_slim/gui.py", "fg_slim/core/test_harness.py"}

READ_ME = """FG-Slim {version}

1. Extract this whole folder first. FG-Slim can't run from inside the zip.
2. Open FG-Slim.exe. It finds your Steam games by itself.

Windows may say it doesn't recognize the app, because it isn't signed.
Choose "More info", then "Run anyway".

Licenses of everything included are in THIRD-PARTY.md and the licenses folder.
"""


def personal_paths() -> List[bytes]:
    found = set()
    for path in (Path.home(), ROOT):
        text = str(path).lower()
        for form in (text, text.replace("\\", "/"), text.replace("\\", "\\\\")):
            found |= {form.encode(), form.encode("utf-16-le")}
    return sorted(found)


class Bundle:
    def __init__(self) -> None:
        self.files: Dict[str, bytes] = {}
        self.personal = personal_paths()

    def check(self, name: str, data: bytes) -> bytes:
        low = data.lower()
        for p in self.personal:
            if p in low:
                raise SystemExit(f"Not built: {name} contains a personal path ({p!r}).")
        return data

    def add(self, name: str, data: bytes) -> None:
        self.files[name] = self.check(name, data)


def compiled(source: bytes, name: str) -> bytes:
    """A .pyc that is used as is, with only the short `name` in it instead of a full path."""
    code = compile(source, name, "exec", dont_inherit=True)
    return bytes(importlib._bootstrap_external._code_to_hash_pyc(  # type: ignore[attr-defined]
        code, importlib.util.source_hash(source), False
    ))


def run(*cmd: str, **kw) -> str:
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True, encoding="utf-8", **kw).stdout


def app_version() -> str:
    return re.search(r'^version = "(.+?)"', (GUI / "Cargo.toml").read_text(encoding="utf-8"), re.M)[1]


def build_app() -> bytes:
    cargo = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    rustup = Path(os.environ.get("RUSTUP_HOME") or Path.home() / ".rustup")
    # The last match wins, so the most specific folder comes last.
    renames = [(Path.home(), "home"), (rustup, "rustup"), (cargo, "cargo"), (ROOT, "fg-slim")]
    flags = [f"--remap-path-prefix={a}={b}" for a, b in renames]
    # Builds in the Visual C++ runtime, which not every PC has.
    flags += ["-C", "target-feature=+crt-static"]
    out = GUI / "target" / "dist"
    env = {**os.environ, "CARGO_ENCODED_RUSTFLAGS": "\x1f".join(flags)}
    run("cargo", "build", "--release", "--locked", "--target", TARGET, "--target-dir", str(out),
        "--manifest-path", str(GUI / "Cargo.toml"), env=env)
    exe = (out / TARGET / "release" / "fg-slim-gui.exe").read_bytes()
    if b"vcruntime140" in exe.lower():
        raise SystemExit("Not built: FG-Slim.exe needs the Visual C++ runtime.")
    return exe


def scripts() -> Iterator[Tuple[str, bytes]]:
    """What git knows about or would add, so ignored files such as Oodle's never get in."""
    listed = run("git", "ls-files", "-co", "--exclude-standard", "-z", "--",
                 "main.py", "fg_slim", "stub", "tools/texconv.exe", "THIRD-PARTY.md", cwd=ROOT)
    for name in sorted(filter(None, listed.split("\0"))):
        if name not in SKIP_SCRIPTS and (ROOT / name).is_file():
            yield name, (ROOT / name).read_bytes()


def add_python(b: Bundle) -> None:
    base = Path(sys.base_prefix)
    for name in ("python.exe", f"{TAG}.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        b.add(f"python/{name}", (base / name).read_bytes())
    for p in sorted((base / "DLLs").iterdir()):
        if p.suffix.lower() in (".dll", ".pyd") and not SKIP_DLLS.search(p.name):
            b.add(f"python/{p.name}", p.read_bytes())

    lib, packed = base / "Lib", io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(lib.rglob("*.py")):
            rel = p.relative_to(lib)
            if SKIP_STDLIB.isdisjoint(rel.parts):
                name = rel.as_posix()
                z.writestr(name + "c", b.check(name, compiled(p.read_bytes(), name)))
    b.add(f"python/{TAG}.zip", packed.getvalue())
    # Makes this Python ignore any other one on the PC. ".." is the folder with main.py.
    b.add(f"python/{TAG}._pth", f"{TAG}.zip\n.\npackages\n..\n".encode())
    b.add("licenses/python.txt", (base / "LICENSE.txt").read_bytes())

    for package in PACKAGES:
        dist = importlib.metadata.distribution(package)
        for f in dist.files or []:
            name, path = f.as_posix(), Path(dist.locate_file(f))
            if ".dist-info/licenses/" in name:
                b.add(f"licenses/{package}/{name.split('/licenses/', 1)[1]}", path.read_bytes())
            if name.startswith("..") or ".dist-info/" in name or SKIP_PACKAGE_FILES.search(name):
                continue
            data = path.read_bytes()
            b.add(f"python/packages/{name}", data)
            if name.endswith(".py"):
                folder, _, file = name.rpartition("/")
                pyc = f"{folder}/__pycache__/{file[:-3]}.{sys.implementation.cache_tag}.pyc"
                b.add(f"python/packages/{pyc}", compiled(data, name))


def rust_licenses() -> str:
    meta = json.loads(run("cargo", "metadata", "--format-version", "1", "--locked",
                          "--filter-platform", TARGET, "--manifest-path", str(GUI / "Cargo.toml")))
    used = {n["id"] for n in meta["resolve"]["nodes"]}
    texts: Dict[str, List[str]] = {}
    for p in meta["packages"]:
        if p["id"] not in used or p["source"] is None:
            continue
        name = f"{p['name']} {p['version']} ({p['license']})"
        folder = Path(p["manifest_path"]).parent
        found = [f for f in sorted(folder.iterdir())
                 if f.is_file() and re.match(r"(licen[sc]e|copying|copyright|notice|unlicense)", f.name, re.I)]
        for text in [f.read_text(encoding="utf-8", errors="replace").strip() for f in found] or [
            f"No license file is included. See {p['repository']}"
        ]:
            texts.setdefault(text, []).append(name)
    parts = ["FG-Slim.exe is built with these Rust packages."]
    parts += ["\n".join(sorted(names)) + "\n\n" + text for text, names in texts.items()]
    return ("\n\n" + "=" * 80 + "\n\n").join(parts) + "\n"


def main() -> None:
    version = app_version()
    b = Bundle()
    b.add("FG-Slim.exe", build_app())
    for name, data in scripts():
        b.add(name, data)
    add_python(b)
    b.add("licenses/rust-packages.txt", rust_licenses().encode())
    b.add("READ ME.txt", READ_ME.format(version=version).replace("\n", "\r\n").encode())

    out = ROOT / "dist" / f"FG-Slim-{version}.zip"
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(b.files.items()):
            z.writestr(f"FG-Slim/{name}", data)
    os.replace(tmp, out)
    unpacked = sum(map(len, b.files.values()))
    print(f"{out}\n{len(b.files)} files, {out.stat().st_size / 1e6:.1f} MB ({unpacked / 1e6:.1f} MB unpacked)")
    print(f"SHA-256 {hashlib.sha256(out.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
