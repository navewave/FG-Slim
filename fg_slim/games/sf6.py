"""Street Fighter 6 (RE Engine) module for FG-Slim.

Everything is changed in place inside re_chunk_000.pak and padded to its old length, so the
archive's index never changes:
- videos become a short black video of the same shape
- sounds keep their headers, but the audio itself is emptied
- textures become black, or drop their largest size and keep the rest

The archive holds no file names, only hashes of them; stub/sf6/files.bin lists the hashes per group.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from fg_slim.core import sparse, steps, zstd
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import _find_stub
from fg_slim.core.steam import dir_size_bytes

PAK = "re_chunk_000.pak"
MARK = b"FG-Slim blank"
_ENTRY = struct.Struct("<IIqqqqQ")
_MIN_SIZE = 256 * 1024
_MIN_PART = 128 * 1024
DONE = b"FG-Slim small"
_CLIP_SIZE = (480, 270)  # move list and character preview clips; everything else is larger


@dataclass
class _Video:
    start: int
    end: int
    width: int
    height: int
    audio: bool

    @property
    def category(self) -> str:
        return "movies_cmd" if (self.width, self.height) == _CLIP_SIZE else "movies"


def _moov(f, start: int, end: int) -> Optional[bytes]:
    pos = start
    while pos + 16 <= end:
        f.seek(pos)
        size, kind, big = struct.unpack(">I4sQ", f.read(16))
        size = big if size == 1 else size
        if size < 8 or pos + size > end:
            return None
        if kind == b"moov":
            f.seek(pos)
            return f.read(size)
        pos += size
    return None


def _shape(moov: bytes) -> Tuple[int, int]:
    at = moov.find(b"tkhd")
    while at >= 0:
        body = at + 4 + (76 if moov[at + 4] == 0 else 88)
        w, h = struct.unpack_from(">II", moov, body)
        if w and h:
            return w >> 16, h >> 16
        at = moov.find(b"tkhd", at + 4)
    return 0, 0


def _entries(f) -> List[tuple]:
    """The archive's index: (hash, hash, offset, size, unpacked size, flags, checksum)."""
    f.seek(0)
    magic, major, _minor, features, count, _ = struct.unpack("<4sBBHII", f.read(16))
    if magic != b"KPKA" or major != 4 or features != 0:
        return []  # a layout this module doesn't know
    return list(_ENTRY.iter_unpack(f.read(_ENTRY.size * count)))


def _videos(pak: Path) -> List[_Video]:
    """Every video that has not been blanked yet."""
    out: List[_Video] = []
    with open(pak, "rb") as f:
        limit = pak.stat().st_size
        seen = set()
        for _, _, off, size, full, attrs, _ in _entries(f):
            if attrs & 15 or size != full or size < _MIN_SIZE or off in seen or off + size > limit:
                continue
            seen.add(off)
            f.seek(off + 4)
            if f.read(4) != b"ftyp":
                continue
            moov = _moov(f, off, off + size)
            if moov is None or _is_blank(f, off):
                continue
            w, h = _shape(moov)
            out.append(_Video(off, off + size, w, h, b"mp4a" in moov))
    return sorted(out, key=lambda v: v.start)


def _is_blank(f, start: int) -> bool:
    f.seek(start)
    return MARK in f.read(16384)


@lru_cache(maxsize=None)
def _black(width: int, height: int, audio: bool) -> bytes:
    tail = "_audio.mp4" if audio else ".mp4"
    p = _find_stub(f"sf6/{width}x{height}{tail}") or _find_stub(f"sf6/1920x1080{tail}")
    if not p:
        raise RuntimeError("stub/sf6 is missing")
    return p.read_bytes()


def _blank(v: _Video) -> bytes:
    """The black video, a mark, and the header of a `free` box covering the rest."""
    raw = _black(v.width, v.height, v.audio)
    # The mark goes last in the file so no offsets inside the video move.
    head = raw + struct.pack(">I4s", 8 + len(MARK), b"free") + MARK
    left = v.end - v.start - len(head)
    return head + struct.pack(">I4s", left, b"free")


@dataclass
class _Group:
    label: str
    description: str
    how: str  # "silence", "black" or "half"
    saves: float  # typical share of the packed size that is freed
    default: bool


GROUPS: Dict[str, _Group] = {
    "old_music": _Group("Silence Jukebox Music", "Songs from older games", "silence", 0.98, True),
    "endcards": _Group("Blank Old End Cards", "End card pictures", "black", 0.98, True),
    # Only music is ever silenced: World Tour and commentary banks hold sounds that fights need.
    "wt_music": _Group("Silence World Tour Music", "World Tour city and cutscene music", "silence", 0.97, True),
    "music_off": _Group("Remove Music", "Stage, fighter and menu songs", "silence", 0.99, False),
    "wt_chars": _Group("Blank World Tour Characters", "World Tour character textures", "black", 0.95, False),
    "avatar": _Group("Blank Avatar Gear", "Avatar clothing textures", "black", 0.93, False),
    "stages": _Group("Halve Stage Textures", "Drop the largest texture size", "half", 0.69, False),
    "fighters": _Group("Halve Fighter Textures", "Drop the largest texture size", "half", 0.69, False),
}


# Many songs are in the archive once for the fights and again for the jukebox or World Tour.
_MUSIC = {"old_music", "wt_music", "music_off"}


@dataclass
class _Part:
    group: str
    start: int
    end: int
    full: int  # unpacked size
    packing: int  # 0 none, 1 deflate, 2 zstd


@lru_cache(maxsize=1)
def _file_groups() -> Dict[int, str]:
    """Name hash -> group."""
    p = _find_stub("sf6/files.bin")
    if not p:
        raise RuntimeError("stub/sf6/files.bin is missing")
    raw = p.read_bytes()
    out: Dict[int, str] = {}
    pos = 0
    while pos < len(raw):
        name, n = struct.unpack_from("<16sI", raw, pos)
        pos += 20
        group = name.rstrip(b"\0").decode("ascii")
        for h in struct.unpack_from(f"<{n}I", raw, pos):
            out[h] = group
        pos += 4 * n
    return out


def name_hash(path: str) -> int:
    """How the archive refers to a file: MurmurHash3 of its lower-case UTF-16 name."""
    data = path.lower().encode("utf-16-le")
    m = 0xFFFFFFFF
    h = m

    def mix(k: int) -> int:
        k = k * 0xCC9E2D51 & m
        return ((k << 15 | k >> 17) & m) * 0x1B873593 & m

    whole = len(data) // 4 * 4
    for (k,) in struct.iter_unpack("<I", data[:whole]):
        h ^= mix(k)
        h = ((h << 13 | h >> 19) * 5 + 0xE6546B64) & m
    if len(data) > whole:
        h ^= mix(int.from_bytes(data[whole:], "little"))
    h ^= len(data)
    h = (h ^ h >> 16) * 0x85EBCA6B & m
    h = (h ^ h >> 13) * 0xC2B2AE35 & m
    return h ^ h >> 16


def _used_by_mods(game_dir: Path) -> Set[int]:
    """Textures of the game that installed mods point to. Those stay as they are."""
    text = re.compile(rb"(?:[\x20-\x7e]\x00){8,}")
    out: Set[int] = set()
    for p in (game_dir / "natives").rglob("*"):
        if not p.is_file() or ".tex." in p.name or ".mesh." in p.name:
            continue
        for m in text.findall(p.read_bytes()):
            s = m[::2].decode("ascii").lower().lstrip("@")
            if s.endswith(".tex"):
                for where in ("natives/stm/", "natives/stm/streaming/"):
                    out.add(name_hash(f"{where}{s}.241101895"))
    return out


def _parts(game_dir: Path) -> List[_Part]:
    """Every sound and texture this module can shrink and hasn't yet."""
    groups = _file_groups()
    keep = _used_by_mods(game_dir)
    out: List[_Part] = []
    with open(game_dir / PAK, "rb") as f:
        entries = _entries(f)
        limit = f.seek(0, 2)
        users: Dict[int, List[int]] = {}
        for e in entries:
            users.setdefault(e[2], []).append(e[0])
        seen = set()
        for lower, _, off, size, full, attrs, _ in entries:
            group = groups.get(lower)
            if group is None or lower in keep or size < _MIN_PART or off + size > limit:
                continue
            shared = {None if u in keep else groups.get(u) for u in users[off]}
            if len(shared) > 1 and shared <= _MUSIC:
                group = "music_off"  # goes silent only when all music does
            elif shared != {group}:
                continue  # shared with a file that must stay
            if off in seen:
                continue
            seen.add(off)
            f.seek(off + size - len(DONE))
            if f.read(len(DONE)) != DONE:
                out.append(_Part(group, off, off + size, full, attrs & 15))
    return sorted(out, key=lambda p: p.start)


def _unpack(p: _Part, raw: bytes) -> bytes:
    if p.packing == 1:
        return zlib.decompress(raw, -15)
    return zstd.decompress(raw, p.full) if p.packing == 2 else raw


def _pack(p: _Part, data: bytes, room: int) -> Optional[Tuple[bytes, bytes]]:
    """`data` packed like the original, padded to `room` bytes with DONE at the very end."""
    if p.packing == 1:
        z = zlib.compressobj(9, zlib.DEFLATED, -15)
        head = z.compress(data) + z.flush()
    elif p.packing == 2:
        head = zstd.compress(data)
        head += zstd.skippable(room - len(head)) if room - len(head) >= 8 + len(DONE) else b""
    else:
        head = data.rstrip(b"\0")
    # Not worth it, or no room for the mark.
    return (head, DONE) if len(head) + len(DONE) < room - sparse.ALIGN else None


def _silenced(raw: bytes) -> Optional[Tuple[bytes, bytes]]:
    """A Wwise package or bank with its headers intact and no audio data."""
    if raw[:4] == b"AKPK":
        return raw[: 8 + struct.unpack_from("<I", raw, 4)[0]], DONE
    pos = 0
    while pos + 8 <= len(raw):
        kind, n = struct.unpack_from("<4sI", raw, pos)
        if kind == b"DATA":
            # Anything after the audio describes how sounds behave and must stay.
            return (raw[: pos + 8], DONE) if pos + 8 + n == len(raw) else None
        pos += 8 + n
    return None


def _halved(tex: bytes) -> Optional[bytes]:
    """The texture without its largest size, padded with zeros to the old length."""
    if tex[:4] != b"TEX\0":
        return None
    w, h, depth, images, table = struct.unpack_from("<HHHBB", tex, 8)
    mips = table >> 4
    if depth != 1 or images != 1 or mips < 3 or min(w, h) < 512:
        return None
    sizes = [struct.unpack_from("<QII", tex, 40 + 16 * i) for i in range(mips)]
    out = bytearray(tex[:40])
    struct.pack_into("<HHHBB", out, 8, w // 2, h // 2, depth, images, table - 16)
    pos = 40 + 16 * (mips - 1)
    body = bytearray()
    for off, pitch, n in sizes[1:]:
        out += struct.pack("<QII", pos + len(body), pitch, n)
        body += tex[off : off + n]
    out += body
    return bytes(out) + bytes(len(tex) - len(out))


def _blackened(tex: bytes) -> Optional[bytes]:
    if tex[:4] != b"TEX\0":
        return None
    images, table = tex[14], tex[15]
    start = 40 + table * images
    return tex[:start] + bytes(len(tex) - start)


def _smaller(p: _Part, raw: bytes) -> Optional[Tuple[bytes, bytes]]:
    how = GROUPS[p.group].how
    if how == "silence":
        return _silenced(raw) if p.packing == 0 else None
    data = _unpack(p, raw)
    new = _halved(data) if how == "half" else _blackened(data)
    return None if new is None else _pack(p, new, len(raw))


class SF6Module(GameModule):
    id = "sf6"
    name = "Street Fighter 6"
    app_id = "1364780"
    dir_hints = ("Street Fighter 6",)

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        pak = game_dir / PAK
        mods = game_dir / "natives"
        return [pak, *([mods] if mods.is_dir() else [])] if pak.is_file() else []

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        pak = game_dir / PAK
        vids = _videos(pak) if pak.is_file() else []
        for cid, label, desc in (
            ("movies", "Blank Videos", "Black out Battle Hub, story and menu videos"),
            ("movies_cmd", "Blank Move List Clips", "Black out the small move and character preview clips"),
        ):
            hits = [v for v in vids if v.category == cid]
            if hits:
                size = sum(v.end - v.start for v in hits)
                opts.append(SlimOption(cid, label, f"{desc} ({len(hits)} videos)", True, size, len(hits)))
        by_group: Dict[str, List[_Part]] = {}
        for p in _parts(game_dir) if pak.is_file() else []:
            by_group.setdefault(p.group, []).append(p)
        for gid, g in GROUPS.items():
            hits = by_group.get(gid, [])
            if hits:
                size = int(sum(p.end - p.start for p in hits) * g.saves)
                opts.append(SlimOption(gid, g.label, f"{g.description} ({len(hits)} files)", g.default, size, len(hits)))
        return ScanResult(dir_size_bytes(game_dir), opts, notes="RE Engine pak v4; changed in place.")

    def apply(
        self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None
    ) -> str:
        pak = game_dir / PAK
        if not pak.is_file():
            return "Nothing selected."
        jobs = {
            (v.start, v.end): (lambda raw, v=v: (_blank(v), b""))
            for v in _videos(pak)
            if v.category in selected_ids
        }
        if selected_ids & GROUPS.keys():
            for p in _parts(game_dir):
                if p.group in selected_ids:
                    jobs[(p.start, p.end)] = lambda raw, p=p: _smaller(p, raw)
        if not jobs:
            return "Nothing selected."
        before = dir_size_bytes(game_dir)
        ranges = sorted(jobs)
        makers = [jobs[r] for r in ranges]
        steps.begin(selected_ids)  # in the order they are in the archive, so all at once
        if progress_cb:
            progress_cb(0, len(ranges), "Saving the safety copy" if keep_backup else PAK)
        sparse.overwrite(
            pak,
            ranges,
            lambda i, raw: makers[i](raw),
            game_dir / BACKUP_DIR / f"{PAK}.ranges" if keep_backup else None,
            (lambda i: progress_cb(i, len(ranges), PAK)) if progress_cb else None,
        )
        after = dir_size_bytes(game_dir)
        return f"SF6 slimmed: {before/1e9:.2f} GB -> {after/1e9:.2f} GB (saved {(before-after)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        if not self.has_backup(game_dir):
            return "No SF6 backup found."
        pak = game_dir / PAK
        # After a Steam update or repair the saved parts no longer belong to this file.
        with open(pak, "rb") as f:
            files = {(e[2], e[2] + e[3]) for e in _entries(f)}
            for b in self.backup_files(game_dir):
                if ".ranges" not in b.name or b.name.endswith(".tmp"):
                    continue
                if not files.issuperset(sparse.saved_ranges(b)):
                    raise RuntimeError(
                        "Steam has updated Street Fighter 6 since it was trimmed, so the safety "
                        "copy no longer fits. Use Verify integrity of game files in Steam instead."
                    )
        n = sparse.restore_tree(game_dir)
        return f"Restored {n} SF6 file(s)."
