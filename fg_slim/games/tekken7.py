"""TEKKEN 7 (UE4 Pak v3, unencrypted + loose CRIWARE .usm movies) module for FG-Slim.

Supports:
  - Stubbing loose Story .usm movies (13.81 GB, 131 files).
  - Stubbing loose Gallery .usm movies (11.69 GB, 297 files).
  - 64 KB-aligned NTFS sparse-punching of uncompressed GAL_ILLUST_L Gallery art
    inside pakchunk0-WindowsNoEditor.pak (7.33 GB) and _P.pak (0.45 GB).
  - Freeing files in the base paks that the _P patch paks replace (~7.8 GB).
  - Windows' lossless LZX compression of the paks, which store everything uncompressed.
  - Optional 1024 px limit for character and stage textures, trimmed in place.
  - Optional stubbing of non-essential UI movies (Opening.usm, Bowling_10pin.usm,
    Story.usm; keeps MainMenuCS*, CharacterSelect_loop, StageSelect_* intact).
  - Full reversible backup & restore in _fg_slim_backup/.
"""

from __future__ import annotations

import hashlib
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Set, Tuple

from fg_slim.core import compact, sparse, ue4_textures
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.steam import dir_size_bytes, file_size_on_disk, require_space_for

PAK_MAGIC = 0x5A6F12E1


GALLERY_PAKS = (
    "pakchunk0-WindowsNoEditor.pak",
    "pakchunk0-WindowsNoEditor_P.pak",
)

# Share of what is on disk that Windows' LZX compression frees (measured).
COMPACT_SAVINGS = {
    "pakchunk0-WindowsNoEditor.pak": 0.50,
    "pakchunk0-WindowsNoEditor_P.pak": 0.54,
    "pakchunk1-WindowsNoEditor.pak": 0.56,
    "pakchunk1-WindowsNoEditor_P.pak": 0.57,
}

TEXTURE_MAX = 1024
TEXTURE_MIN_BYTES = 1_300_000  # a 2048 px texture is larger than this
TEXTURE_HEAD = 16384
TEXTURE_PACKED = 0.53  # what these textures take up after LZX compression (measured)
ENTRY_HEADER = 53  # what precedes each uncompressed file in a v3 pak

OPTIONAL_UI_MOVIES = (
    "opening.usm",
    "bowling_10pin.usm",
    "story.usm",
)


def _movies_dir(game_dir: Path) -> Path:
    return game_dir / "TekkenGame" / "Content" / "Movies"


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "TekkenGame" / "Content" / "Paks"


def _compact_targets(game_dir: Path) -> List[Path]:
    return [p for name in COMPACT_SAVINGS if (p := _paks_dir(game_dir) / name).is_file()]


def _read_fstring(buf: bytes, pos: int) -> Tuple[str, int]:
    (n,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if n == 0:
        return "", pos
    if n < 0:
        n = -n
        return buf[pos : pos + n * 2].decode("utf-16le").rstrip("\x00"), pos + n * 2
    return buf[pos : pos + n].decode("utf-8", errors="replace").rstrip("\x00"), pos + n


class _Record(NamedTuple):
    offset: int
    size: int
    compression: int
    path: str  # full, lowercase
    at: int  # where the record sits in the index


def _read_records(pak_path: Path) -> Tuple[List[_Record], bytes, int]:
    """Every file in a v3 pak by offset, the raw index, and the index offset."""
    sz = pak_path.stat().st_size
    with open(pak_path, "rb") as f:
        f.seek(max(0, sz - 256))
        tail = f.read(256)
        mp = tail.rfind(struct.pack("<I", PAK_MAGIC))
        if mp < 0:
            raise ValueError(f"UE4 pak magic not found in {pak_path.name}")
        _ver, idx_off, idx_sz = struct.unpack_from("<IQQ", tail, mp + 4)
        f.seek(idx_off)
        idx = f.read(idx_sz)

    mount, pos = _read_fstring(idx, 0)
    (num_entries,) = struct.unpack_from("<i", idx, pos)
    pos += 4
    records: List[_Record] = []
    for _ in range(num_entries):
        fname, pos = _read_fstring(idx, pos)
        off, csz, _usz, cm = struct.unpack_from("<QQQI", idx, pos)
        records.append(_Record(off, csz, cm, (mount + fname).lower(), pos))
        pos += 48
        if cm != 0:
            (b_cnt,) = struct.unpack_from("<I", idx, pos)
            pos += 4 + b_cnt * 16
        pos += 5
    records.sort()
    return records, idx, idx_off


def _read_index(pak_path: Path) -> Tuple[List[Tuple[int, int, str]], int]:
    """Every file in a v3 pak as (offset, compression, full lowercase path), and the index offset."""
    records, _idx, idx_off = _read_records(pak_path)
    return [(r.offset, r.compression, r.path) for r in records], idx_off


def _slot_ranges(entries, idx_off: int, wanted: Callable[[int, str], bool]) -> Tuple[List[sparse.Range], int]:
    """The parts of a pak that can be freed when all files matching `wanted` go, and their count."""
    slots = []
    for i, (off, cm, path) in enumerate(entries):
        if wanted(cm, path):
            slots.append((off, entries[i + 1][0] if i + 1 < len(entries) else idx_off))
    # Neighbours are joined before aligning, so small files next to each other count too.
    return [sparse.aligned(s, e) for s, e in sparse.merge_ranges(slots)], len(slots)


def _is_gallery_art(cm: int, path: str) -> bool:
    return cm == 0 and "gal_illust_l/" in path


def _pak_ranges(game_dir: Path) -> Dict[str, Dict[Path, Tuple[List[sparse.Range], int]]]:
    """What can be freed inside the paks, per option.

    The game loads a file from a `_P` pak in preference to any other pak, so the older copy in
    a normal pak is never read.
    """
    paks = sorted(_paks_dir(game_dir).glob("*.pak"))
    index = {p: _read_index(p) for p in paks}
    patched = {path for p in paks if p.stem.endswith("_P") for _, _, path in index[p][0]}
    out: Dict[str, Dict[Path, Tuple[List[sparse.Range], int]]] = {"gallery_art": {}, "replaced": {}}
    for p in paks:
        if p.name in GALLERY_PAKS:
            out["gallery_art"][p] = _slot_ranges(*index[p], _is_gallery_art)
        if not p.stem.endswith("_P"):
            out["replaced"][p] = _slot_ranges(*index[p], lambda _cm, path: path in patched)
    return {
        key: {p: (sparse.merge_ranges(r), n) for p, (r, n) in per_pak.items() if n}
        for key, per_pak in out.items()
    }


def _textures(game_dir: Path) -> Dict[Path, List[int]]:
    """Character and stage textures above TEXTURE_MAX that the game reads, as places in `_read_records`."""
    paks = sorted(_paks_dir(game_dir).glob("pakchunk*.pak"))
    records = {p: _read_records(p)[0] for p in paks}
    patched = {r.path for p in paks if p.stem.endswith("_P") for r in records[p]}

    def scan(pak: Path) -> List[int]:
        found = []
        with open(pak, "rb") as f:
            for i, r in enumerate(records[pak]):
                if (
                    r.compression == 0
                    and TEXTURE_MIN_BYTES < r.size
                    and r.path.endswith(".uasset")
                    and ("/character/" in r.path or "/stage/" in r.path)
                    and (pak.stem.endswith("_P") or r.path not in patched)
                ):
                    f.seek(r.offset + ENTRY_HEADER)
                    if ue4_textures.droppable_bytes(f.read(TEXTURE_HEAD), TEXTURE_MAX):
                        found.append(i)
        return found

    with ThreadPoolExecutor(4) as pool:
        return {p: found for p, found in zip(paks, pool.map(scan, paks)) if found}


def _textures_saving(todo: Dict[Path, List[int]]) -> int:
    total = 0
    for pak, places in todo.items():
        records = _read_records(pak)[0]
        with open(pak, "rb") as f:
            for i in places:
                f.seek(records[i].offset + ENTRY_HEADER)
                total += ue4_textures.droppable_bytes(f.read(TEXTURE_HEAD), TEXTURE_MAX)
    return total


def _shrink_textures(pak: Path, places: List[int], backup: Optional[Path], progress=None) -> int:
    """Drop the oversized mips of these textures in place; every file keeps its position in the pak."""
    records, idx, idx_off = _read_records(pak)
    index = bytearray(idx)
    ends = [r.offset for r in records[1:]] + [idx_off]
    spans = [(records[i].offset, ends[i]) for i in places]
    new_records: Dict[int, bytes] = {}
    # Writing to a compressed file unpacks it first.
    require_space_for(pak, pak.stat().st_size - file_size_on_disk(pak) + 1_000_000_000)

    def make(n: int, original: bytes):
        r = records[places[n]]
        data = original[ENTRY_HEADER : ENTRY_HEADER + r.size]
        # Size, uncompressed size, method, hash; the same in the file's own header and the index.
        old = original[8 : ENTRY_HEADER - 5]
        if old != idx[r.at + 8 : r.at + 48] or hashlib.sha1(data).digest() != old[20:]:
            return None
        new = ue4_textures.drop_mips(data, TEXTURE_MAX)
        if new is None:
            return None
        rec = struct.pack("<QQI", len(new), len(new), 0) + hashlib.sha1(new).digest()
        new_records[r.at] = rec
        return original[:8] + rec + original[ENTRY_HEADER - 5 : ENTRY_HEADER] + new, b""

    changed = sparse.overwrite(pak, spans, make, backup, progress)
    if changed:
        for at, rec in new_records.items():
            index[at + 8 : at + 48] = rec
        end = pak.stat().st_size

        def new_index(_n: int, original: bytes):
            footer = original[len(idx) :]
            assert len(footer) == 44 and original[: len(idx)] == idx
            return bytes(index) + footer[:24] + hashlib.sha1(index).digest(), b""

        sparse.overwrite(pak, [(idx_off, end)], new_index, backup)
    return changed


def _stub_files(files: List[Path], game_dir: Path, keep_backup: bool) -> None:
    bdir = game_dir / BACKUP_DIR
    for p in files:
        if p.stat().st_size == 0:
            continue
        dst = bdir / p.relative_to(game_dir)
        if keep_backup and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            sparse.move_file(p, dst)
        else:
            p.unlink()
        p.write_bytes(b"")


class Tekken7Module(GameModule):
    id = "tekken7"
    name = "TEKKEN 7"
    app_id = "389730"
    dir_hints = ("TEKKEN 7",)
    launch_options_note = ""

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        mdir = _movies_dir(game_dir)

        for key, folder, label, desc in (
            ("movies_story", "Story", "Stub Story Mode USM Movies", "Replaces TekkenGame/Content/Movies/Story/*.usm with 0-byte stubs"),
            ("movies_gallery", "Gallery", "Stub Gallery USM Movies", "Replaces TekkenGame/Content/Movies/Gallery/*.usm with 0-byte stubs"),
        ):
            d = mdir / folder
            if d.is_dir():
                files = [p for p in d.rglob("*.usm") if p.is_file() and p.stat().st_size > 0]
                if files:
                    opts.append(
                        SlimOption(key, label, desc, True, sum(p.stat().st_size for p in files), len(files))
                    )

        ranges = _pak_ranges(game_dir)
        for key, label, desc in (
            ("replaced", "Remove Outdated Files Replaced by Patches", "Frees old copies inside the archives that the game no longer reads"),
            ("gallery_art", "Sparse-Punch Gallery Illustration Art (pakchunk0)", "NTFS sparse-punches uncompressed GAL_ILLUST_L textures inside pakchunk0 & _P.pak"),
        ):
            size = count = 0
            for pak, (parts, n) in ranges[key].items():
                left = sparse.total(sparse.still_allocated(pak, parts))
                size += left
                count += n if left else 0
            if size > 0:
                opts.append(SlimOption(key, label, desc, True, size, count))

        ui_dir = mdir / "Ui"
        if ui_dir.is_dir():
            ui_files = [
                p for p in ui_dir.glob("*.usm")
                if p.name.lower() in OPTIONAL_UI_MOVIES and p.stat().st_size > 0
            ]
            if ui_files:
                opts.append(
                    SlimOption(
                        "movies_ui",
                        "Stub Opening / Story / Bowling Intro Movies",
                        "Replaces Opening.usm, Story.usm, and Bowling_10pin.usm with 0-byte stubs (keeps menus intact)",
                        False,
                        sum(p.stat().st_size for p in ui_files),
                        len(ui_files),
                        aggressive=True,
                    )
                )

        def saving(pak: Path) -> float:
            # Leave out what the options above free, so the sizes can be added up.
            dead = sparse.merge_ranges([r for k in ranges for r in ranges[k].get(pak, ([], 0))[0]])
            left = sparse.total(sparse.still_allocated(pak, dead))
            return COMPACT_SAVINGS[pak.name] * max(0.0, 1 - left / max(1, file_size_on_disk(pak)))

        todo = _textures(game_dir)
        if todo:
            opts.append(
                SlimOption(
                    "textures_1024",
                    "Limit Character & Stage Textures to 1024 px",
                    "Drops the 2048/4096 px versions; slightly softer in close-ups",
                    False,
                    int(_textures_saving(todo) * TEXTURE_PACKED),
                    sum(map(len, todo.values())),
                    aggressive=True,
                )
            )

        opts += compact.option(_compact_targets(game_dir), saving)

        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE4 Pak v3 (unencrypted, no .sig) + loose CRIWARE .usm movies.",
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        mdir = _movies_dir(game_dir)
        bdir = game_dir / BACKUP_DIR
        orig_total = dir_size_bytes(game_dir)
        did = False

        if "movies_story" in selected_ids and (mdir / "Story").is_dir():
            files = [p for p in (mdir / "Story").rglob("*.usm") if p.is_file() and p.stat().st_size > 0]
            if files:
                if progress_cb:
                    progress_cb(1, 5, f"Stubbing {len(files)} Story movies")
                _stub_files(files, game_dir, keep_backup)
                did = True

        if "movies_gallery" in selected_ids and (mdir / "Gallery").is_dir():
            files = [p for p in (mdir / "Gallery").rglob("*.usm") if p.is_file() and p.stat().st_size > 0]
            if files:
                if progress_cb:
                    progress_cb(2, 5, f"Stubbing {len(files)} Gallery movies")
                _stub_files(files, game_dir, keep_backup)
                did = True

        if "movies_ui" in selected_ids and (mdir / "Ui").is_dir():
            files = [
                p for p in (mdir / "Ui").glob("*.usm")
                if p.name.lower() in OPTIONAL_UI_MOVIES and p.stat().st_size > 0
            ]
            if files:
                if progress_cb:
                    progress_cb(3, 5, f"Stubbing {len(files)} optional UI movies")
                _stub_files(files, game_dir, keep_backup)
                did = True

        if selected_ids & {"replaced", "gallery_art"}:
            todo: Dict[Path, List[sparse.Range]] = {}
            for key, per_pak in _pak_ranges(game_dir).items():
                if key in selected_ids:
                    for pak, (parts, _n) in per_pak.items():
                        todo.setdefault(pak, []).extend(parts)
            for pak, parts in todo.items():
                parts = sparse.merge_ranges(parts)
                if not sparse.still_allocated(pak, parts):
                    continue
                if progress_cb:
                    progress_cb(4, 5, f"Freeing unused files in {pak.name}")
                bak = (bdir / pak.relative_to(game_dir)).with_suffix(".pak.ranges") if keep_backup else None
                sparse.punch(pak, parts, bak)
                did = True

        if "textures_1024" in selected_ids:
            for pak, places in _textures(game_dir).items():
                packed = compact.is_compressed(pak)
                label = f"Shrinking textures in {pak.name}"
                bak = (bdir / pak.relative_to(game_dir)).with_suffix(".pak.ranges") if keep_backup else None
                did |= bool(
                    _shrink_textures(
                        pak, places, bak, progress_cb and (lambda i: progress_cb(i, len(places), label))
                    )
                )
                if packed:  # one at a time, so only one archive is unpacked at any moment
                    if progress_cb:
                        progress_cb(5, 5, f"Compressing {pak.name}")
                    compact.compress(pak)

        # Last, because writing to a compressed file unpacks it.
        packable = [p for p in _compact_targets(game_dir) if not compact.is_compressed(p)]
        if "compact" in selected_ids and packable:
            if progress_cb:
                progress_cb(5, 5, "Compressing archives (this takes a few minutes)")
            compact.compress_files(packable)
            did = True

        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return (
            f"Tekken 7 slimmed: {orig_total / 1e9:.2f} GB -> "
            f"{new_total / 1e9:.2f} GB (saved {(orig_total - new_total) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No Tekken 7 backup found."
        # Putting parts back into a compressed archive unpacks it to full size.
        unpack = sum(
            pak.stat().st_size - file_size_on_disk(pak)
            for pak in _paks_dir(game_dir).glob("*.pak")
            if any((bdir / pak.relative_to(game_dir)).parent.glob(f"{pak.name}.ranges*"))
        )
        movies = sum(p.stat().st_size for p in bdir.rglob("*.usm"))
        require_space_for(game_dir / "TEKKEN 7.exe", unpack + movies)
        restored = sparse.restore_tree(game_dir)
        return f"Restored {restored} Tekken 7 files."
