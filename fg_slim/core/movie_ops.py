"""Minimal valid MP4 and WMV dummy loaders/generators for stripping movie assets safely."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path


def _find_stub(filename: str) -> Path | None:
    meipass = getattr(sys, "_MEIPASS", None)
    candidates = []
    if meipass:
        candidates.append(Path(meipass) / "stub" / filename)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "stub" / filename)
    here = Path(__file__).resolve().parent
    candidates.append(here.parent.parent / "stub" / filename)
    candidates.append(here / "stub" / filename)
    for c in candidates:
        if c.is_file():
            return c
    return None


@lru_cache(maxsize=1)
def get_dummy_wma_bytes() -> bytes:
    """One second of silence, in the same format as the game soundtracks it replaces."""
    found = _find_stub("stub.wma")
    if not found:
        raise RuntimeError("stub/stub.wma is missing")
    return found.read_bytes()


@lru_cache(maxsize=1)
def get_dummy_mp4_bytes(ffmpeg_path: str | None = None) -> bytes:
    """Load bundled stub/stub.mp4, else generate via ffmpeg."""
    found = _find_stub("stub.mp4")
    if found:
        return found.read_bytes()

    exe = ffmpeg_path or shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("stub/stub.mp4 missing and ffmpeg not found on PATH")

    with tempfile.TemporaryDirectory() as tmpdir:
        out_mp4 = Path(tmpdir) / "dummy.mp4"
        cmd = [
            exe, "-y",
            "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.04:r=25",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", "0.04", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-movflags", "+faststart", str(out_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_mp4.is_file():
            raise RuntimeError(f"ffmpeg failed: {res.stderr}")
        return out_mp4.read_bytes()


@lru_cache(maxsize=1)
def get_dummy_wmv_bytes(ffmpeg_path: str | None = None) -> bytes:
    """Load bundled stub/stub.wmv, else generate via ffmpeg."""
    found = _find_stub("stub.wmv")
    if found:
        return found.read_bytes()

    exe = ffmpeg_path or shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("stub/stub.wmv missing and ffmpeg not found on PATH")

    with tempfile.TemporaryDirectory() as tmpdir:
        out_wmv = Path(tmpdir) / "dummy.wmv"
        cmd = [
            exe, "-y",
            "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.04:r=25",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", "0.04", "-c:v", "wmv2", "-c:a", "wmav2", str(out_wmv),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_wmv.is_file():
            raise RuntimeError(f"ffmpeg failed: {res.stderr}")
        return out_wmv.read_bytes()


@lru_cache(maxsize=1)
def get_ggst_mp4_bytes() -> bytes:
    """The black clip that is known to work in Guilty Gear -Strive-."""
    found = _find_stub("ggst.mp4")
    if not found:
        raise RuntimeError("stub/ggst.mp4 is missing")
    return found.read_bytes()


@lru_cache(maxsize=1)
def get_sfv_wmv_bytes() -> bytes:
    """The black clip that is known to work in Street Fighter V."""
    found = _find_stub("sfv.wmv")
    if not found:
        raise RuntimeError("stub/sfv.wmv is missing")
    return found.read_bytes()


@lru_cache(maxsize=1)
def get_silent_ogg_bytes() -> bytes:
    """A fifth of a second of silence, from the bundled stub/stub.ogg."""
    found = _find_stub("stub.ogg")
    if not found:
        raise RuntimeError("stub/stub.ogg is missing")
    return found.read_bytes()
