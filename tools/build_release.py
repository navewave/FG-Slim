"""Builds a release: the installer and the portable zip with Python included, the game scripts on their
own, and the signed list that tells installed copies about both.

Run with: python tools/build_release.py
For new game scripts only: python tools/build_release.py --scripts-only
The app for Linux is made first, on Linux, with tools/build_linux.py. When the one for this
version is in dist, the signed list has it too, and the Linux installer is made for it.
The Windows installer needs Inno Setup 6 (jrsoftware.org).
Raise the version in gui-rs/Cargo.toml (app) or fg_slim/__init__.py (scripts) first.

Python and its packages are taken from the Python that runs this script. The zip is not
made if a personal path (this PC's user folder or project folder) turns up in any file.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fg_slim import __version__  # noqa: E402
from fg_slim.core import updates  # noqa: E402

PRIVATE_KEY = Path.home() / ".fg-slim" / "update-key.pem"
# The oldest app that can use the current game scripts. Raise it when the two change together.
NEEDS_APP = "0.1.2"
GUI = ROOT / "gui-rs"
WINDOWS = sys.platform == "win32"
TARGET = "x86_64-pc-windows-msvc" if WINDOWS else "x86_64-unknown-linux-gnu"
PACKAGES = ("numpy", "pillow", "pycryptodome", "texture2ddecoder")
TAG = f"python{sys.version_info.major}{sys.version_info.minor}"

# Not used by the game scripts.
SKIP_STDLIB = {
    "__pycache__", "ensurepip", "idlelib", "lib2to3", "pydoc_data", "site-packages", "test",
    "tkinter", "turtledemo", "venv",
}
SKIP_DLLS = re.compile(r"_test|_tkinter|_ctypes_test|t[ck]l?\d+t|^xx", re.I)
SKIP_PACKAGE_FILES = re.compile(r"(^|/)(tests|SelfTest|__pycache__|include)/|\.(pyi|lib|a|h|c|pxd|pyx)$|/_avif\.")

READ_ME = """FG-Slim {version}

Install
1. Extract the whole folder.
2. Open FG-Slim.exe.

If Windows SmartScreen appears, choose "More info", then "Run anyway".

Licenses: THIRD-PARTY.md and the licenses folder.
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


def linux_name(version: str) -> str:
    return f"FG-Slim-{version}-Linux.tar.gz"


def inno_setup() -> Path:
    for base in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
        folder = Path(os.environ.get(base, ""), "Programs" if base == "LOCALAPPDATA" else "", "Inno Setup 6")
        if (folder / "ISCC.exe").is_file():
            return folder / "ISCC.exe"
    raise SystemExit("Not built: the installer needs Inno Setup 6 (jrsoftware.org).")


def windows_installer(version: str, files: Dict[str, bytes], dist: Path) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in files.items():
            to = Path(tmp, name)
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(data)
        run(str(inno_setup()), "/Qp", f"/DVersion={version}", f"/DFiles={tmp}", f"/DOut={dist}",
            str(ROOT / "installer" / "windows.iss"))
    return dist / f"FG-Slim-{version}-Setup.exe"


def linux_installer(version: str, tag: str, app: Path, dist: Path) -> List[Path]:
    """A file to open on the desktop, and the script it downloads and runs."""
    script, opens = dist / f"FG-Slim-{version}-Linux-install.sh", dist / f"FG-Slim-{version}-Linux-Setup.desktop"
    url = f"{updates.RELEASES}/download/{tag}"
    values = {"VERSION": version, "URL": f"{url}/{app.name}", "SCRIPT": f"{url}/{script.name}",
              "SHA256": hashlib.sha256(app.read_bytes()).hexdigest()}
    for source, to in (("linux.sh", script), ("linux.desktop", opens)):
        text = (ROOT / "installer" / source).read_text(encoding="utf-8")
        for name, value in values.items():
            text = text.replace(f"@{name}@", value)
        to.write_bytes(text.encode())
    return [opens, script]


def cargo_build(folder: Path, made: str) -> bytes:
    cargo = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    rustup = Path(os.environ.get("RUSTUP_HOME") or Path.home() / ".rustup")
    # The last match wins, so the most specific folder comes last.
    renames = [(Path.home(), "home"), (rustup, "rustup"), (cargo, "cargo"), (ROOT, "fg-slim")]
    flags = [f"--remap-path-prefix={a}={b}" for a, b in renames]
    if WINDOWS:  # builds in the Visual C++ runtime, which not every PC has
        flags += ["-C", "target-feature=+crt-static"]
    out = Path(os.environ.get("CARGO_TARGET_DIR") or folder / "target") / "dist"
    env = {**os.environ, "CARGO_ENCODED_RUSTFLAGS": "\x1f".join(flags)}
    run("cargo", "build", "--release", "--locked", "--target", TARGET, "--target-dir", str(out),
        "--manifest-path", str(folder / "Cargo.toml"), env=env)
    data = (out / TARGET / "release" / made).read_bytes()
    if b"vcruntime140" in data.lower():
        raise SystemExit(f"Not built: {made} needs the Visual C++ runtime.")
    return data


def build_app() -> bytes:
    return cargo_build(GUI, "fg-slim-gui.exe")


def build_unkraken() -> bytes:
    """Its source is in the unkraken folder; tools/unkraken.dll is what the scripts use."""
    return cargo_build(ROOT / "unkraken", "unkraken.dll")


def scripts() -> Iterator[Tuple[str, bytes]]:
    """What git knows about or would add, so ignored files never get in."""
    listed = run("git", "ls-files", "-co", "--exclude-standard", "-z", "--",
                 "main.py", "fg_slim", "stub", "tools/texconv.exe", "tools/unkraken.dll", "tools/*.so",
                 "THIRD-PARTY.md", "LICENSE", cwd=ROOT)
    for name in sorted(filter(None, listed.split("\0"))):
        if (ROOT / name).is_file():
            yield name, (ROOT / name).read_bytes()


def only_for(system: str, files: Dict[str, bytes]) -> Dict[str, bytes]:
    """The scripts are for both systems. An app only needs the libraries for its own."""
    other = (".so",) if system == "windows" else (".dll", ".exe")
    return {name: data for name, data in files.items() if not name.endswith(other)}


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

    add_packages(b, "python/packages")


def add_packages(b: Bundle, to: str) -> None:
    for package in PACKAGES:
        dist = importlib.metadata.distribution(package)
        for f in dist.files or []:
            name, path = f.as_posix(), Path(dist.locate_file(f))
            if re.search(r"\.dist-info/licen[sc]e", name, re.I) and "/licenses/" not in name:
                b.add(f"licenses/{package}/{path.name}", path.read_bytes())
            if ".dist-info/licenses/" in name:
                b.add(f"licenses/{package}/{name.split('/licenses/', 1)[1]}", path.read_bytes())
            if name.startswith("..") or ".dist-info/" in name or SKIP_PACKAGE_FILES.search(name):
                continue
            data = path.read_bytes()
            b.add(f"{to}/{name}", data)
            if name.endswith(".py"):
                folder, _, file = name.rpartition("/")
                pyc = f"{folder}/__pycache__/{file[:-3]}.{sys.implementation.cache_tag}.pyc"
                b.add(f"{to}/{pyc}", compiled(data, name))


def check_imports(b: Bundle, python: str) -> None:
    """Every import in the scripts has to work with the Python that goes along, also the ones
    inside functions, which would otherwise only fail in the middle of a trim."""
    wanted = set()
    for name, data in b.files.items():
        if name == "main.py" or name.startswith("fg_slim/") and name.endswith(".py"):
            for n in ast.walk(ast.parse(data)):
                if isinstance(n, ast.Import):
                    wanted |= {a.name for a in n.names}
                elif isinstance(n, ast.ImportFrom) and not n.level:
                    wanted.add(n.module or "")
    if not WINDOWS:
        wanted -= {"_winapi", "msvcrt", "winreg"}
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in b.files.items():
            to = Path(tmp, name)
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(data)
        test = "import importlib, sys\nfor m in sys.argv[1:]: importlib.import_module(m)"
        Path(tmp, python).chmod(0o755)
        done = subprocess.run([str(Path(tmp, python)), "-c", test, *sorted(wanted)],
                              cwd=tmp, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("Not built: the scripts need something that isn't included.\n" + done.stderr)


def rust_licenses(*folders: Path) -> str:
    texts: Dict[str, List[str]] = {}
    packages = {}
    for folder in folders:
        meta = json.loads(run("cargo", "metadata", "--format-version", "1", "--locked",
                              "--filter-platform", TARGET, "--manifest-path", str(folder / "Cargo.toml")))
        used = {n["id"] for n in meta["resolve"]["nodes"]}
        packages.update({p["id"]: p for p in meta["packages"] if p["id"] in used and p["source"]})
    for p in packages.values():
        name = f"{p['name']} {p['version']} ({p['license']})"
        folder = Path(p["manifest_path"]).parent
        found = [f for f in sorted(folder.iterdir())
                 if f.is_file() and re.match(r"(licen[sc]e|copying|copyright|notice|unlicense)", f.name, re.I)]
        for text in [f.read_text(encoding="utf-8", errors="replace").strip() for f in found] or [
            f"No license file is included. See {p['repository']}"
        ]:
            texts.setdefault(text, []).append(name)
    parts = ["FG-Slim is built with these Rust packages."]
    parts += ["\n".join(sorted(names)) + "\n\n" + text for text, names in texts.items()]
    return ("\n\n" + "=" * 80 + "\n\n").join(parts) + "\n"


def write_zip(out: Path, below: str, files: Dict[str, bytes]) -> bytes:
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files.items()):
            z.writestr(f"{below}/{name}", data)
    os.replace(tmp, out)
    return out.read_bytes()


def listed(version: str, tag: str, out: Path, data: bytes, **more: str) -> Dict[str, object]:
    return {"version": version, "tag": tag, "file": out.name, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), **more}


def sign(entries: Dict[str, object]) -> bytes:
    """The list that installed copies look at. See fg_slim/core/updates.py."""
    from Crypto.PublicKey import ECC
    from Crypto.Signature import eddsa

    body = json.dumps(entries)
    key = ECC.import_key(PRIVATE_KEY.read_text())
    signature = eddsa.new(key, "rfc8032").sign(updates.SIGNED_FOR + body.encode()).hex()
    raw = json.dumps({"body": body, "signature": signature}).encode()
    updates.read_list(raw)  # raises when it doesn't fit the key that FG-Slim has
    return raw


def main() -> None:
    p = argparse.ArgumentParser(description="Builds what goes in a release, in the dist folder.")
    p.add_argument("--scripts-only", action="store_true", help="Only new game scripts; the app stays as it was")
    p.add_argument("--notes", default="", help="What's new in the app, in a sentence or two")
    args = p.parse_args()
    dist, version = ROOT / "dist", app_version()
    list_file, signed = dist / updates.LIST, PRIVATE_KEY.is_file()
    if args.scripts_only and not (signed and list_file.is_file()):
        raise SystemExit("Needs the update key, and dist/update.json from the last full release.")
    tag = f"scripts-{__version__}" if args.scripts_only else f"v{version}"

    (ROOT / "tools" / "unkraken.dll").write_bytes(build_unkraken())
    pack = Bundle()
    for name, data in scripts():
        pack.add(name, data)
    made = []
    out = dist / f"FG-Slim-scripts-{__version__}.zip"
    entry = listed(__version__, tag, out, write_zip(out, "scripts", pack.files), needs_app=NEEDS_APP)
    made.append(out)

    if args.scripts_only:
        apps = {name: e for name, e in updates.read_list(list_file.read_bytes()).items() if name != "scripts"}
    else:
        b = Bundle()
        b.add("FG-Slim.exe", build_app())
        b.files.update(only_for("windows", pack.files))
        add_python(b)
        check_imports(b, "python/python.exe")
        b.add("licenses/rust-packages.txt", rust_licenses(GUI).encode())
        b.add("READ ME.txt", READ_ME.format(version=version).replace("\n", "\r\n").encode())
        out = dist / f"FG-Slim-{version}-Portable.zip"
        apps = {"app": listed(version, tag, out, write_zip(out, "FG-Slim", b.files), notes=args.notes)}
        made += [windows_installer(version, b.files, dist), out]
        linux = dist / linux_name(version)
        if linux.is_file():
            apps["app_linux"] = listed(version, tag, linux, linux.read_bytes(), notes=args.notes)
            made += [linux, *linux_installer(version, tag, linux, dist)]
        else:
            print("Without an app for Linux: run tools/build_linux.py there first.")
    if signed:
        list_file.write_bytes(sign({**apps, "scripts": entry}))
        made.append(list_file)

    for f in made:
        print(f"{f}  {f.stat().st_size / 1e6:.1f} MB")
    if signed:
        print(f"Put these in a GitHub release with the tag {tag}, marked as the latest release.")
    else:
        print("Not signed, so nobody gets this as an update. Run tools/make_update_key.py once first.")


if __name__ == "__main__":
    main()
