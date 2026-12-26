"""Melty Blood: Type Lumina (French-Bread) module for FG-Slim.

Supports:
  - Whole-file removal of non-English language packs (data001/003/004/015/016/017.bin)
  - Whole-file removal of Append story/gallery packs (data019.bin, data020.bin)
  - NTFS sparse-punching of story art, gallery art, and story/gallery voices inside
    mixed archives (data005/008/010/012.bin) using offsets parsed from MBTL.exe
  - Stubbing loose Movie/*.wmv files
  - Full reversible backup & restore (including sparse byte-range backups)
"""

from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from fg_slim.core import compact, sparse, steps
from fg_slim.core.base import GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wmv_bytes
from fg_slim.core.steam import dir_size_bytes, file_size_on_disk

NON_ENGLISH_LANG_BINS = (
    "data001.bin",  # Korean
    "data003.bin",  # S_Chinese
    "data004.bin",  # T_Chinese
    "data015.bin",  # French
    "data016.bin",  # Portuguese
    "data017.bin",  # Spanish
)

# Whole-file pure story/gallery append archives
STORY_ART_WHOLE_BINS = ("data019.bin",)    # Append_0 (BattleRes/talk)
GALLERY_ART_WHOLE_BINS = ("data020.bin",)  # Append_1 (grpdat/Gallery)

# Only sparse-punch large media assets (never .txt/.csv/.lst/.ha6 tables/scripts)
MEDIA_EXTS = (".dds", ".wav", ".cg", ".pat", ".ogg")
MIN_SPARSE_ENTRY_SIZE = 65536

# Mixed archives mapped to category prefix rules
SPARSE_RULES: Dict[str, List[Tuple[str, Tuple[str, ...]]]] = {
    "story_art": [
        ("data005.bin", ("BattleRes/talk/",)),
        ("data008.bin", ("data/_talk/",)),
    ],
    "gallery_art": [
        ("data010.bin", ("grpdat/Gallery/",)),
    ],
    "story_voices": [
        ("data012.bin", ("se/talk/", "se/gallery/")),
    ],
}

# Win32 constants for NTFS sparse-punching


@dataclass
class _ExeEntry:
    bin_name: str
    path: str
    offset: int
    size: int


def _parse_mbtl_exe_table(game_dir: Path) -> Dict[str, List[_ExeEntry]]:
    """Dynamically locate and parse MBTL.exe's embedded filename/offset table."""
    exe_path = game_dir / "MBTL.exe"
    if not exe_path.is_file():
        return {}
    exe = exe_path.read_bytes()

    # Parse PE sections for VA <-> file offset mapping
    if exe[:2] != b"MZ":
        return {}
    pe_off = struct.unpack_from("<I", exe, 0x3C)[0]
    if exe[pe_off : pe_off + 4] != b"PE\x00\x00":
        return {}
    n_sec = struct.unpack_from("<H", exe, pe_off + 6)[0]
    opt_sz = struct.unpack_from("<H", exe, pe_off + 20)[0]
    magic = struct.unpack_from("<H", exe, pe_off + 24)[0]
    is64 = magic == 0x20B
    img_base = struct.unpack_from("<Q" if is64 else "<I", exe, pe_off + (48 if is64 else 52))[0]
    sec_off = pe_off + 24 + opt_sz

    sections = []
    for i in range(n_sec):
        s = exe[sec_off + i * 40 : sec_off + (i + 1) * 40]
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", s, 8)
        sections.append((vaddr, vsize, rptr, rsize))

    def raw_to_va(raw: int) -> Optional[int]:
        for vaddr, vsize, rptr, rsize in sections:
            if rptr <= raw < rptr + rsize:
                return img_base + vaddr + (raw - rptr)
        return None

    def va_to_raw(va: int) -> Optional[int]:
        rva = va - img_base
        for vaddr, vsize, rptr, rsize in sections:
            if vaddr <= rva < vaddr + max(vsize, rsize):
                return rptr + (rva - vaddr)
        return None

    # Anchor on a known path in the table
    s_raw = exe.find(b"se/talk/00Arc/Arc05_0000.wav\x00")
    if s_raw < 0:
        return {}
    s_va = raw_to_va(s_raw)
    if s_va is None:
        return {}

    step = 8 if is64 else 4
    fmt = "<Q" if is64 else "<I"
    p_raw = exe.find(struct.pack(fmt, s_va))
    if p_raw < 0:
        return {}

    # Walk to start/end of pointer table
    start = p_raw
    while start >= step:
        v = struct.unpack_from(fmt, exe, start - step)[0]
        r = va_to_raw(v)
        if r is None or r >= len(exe) or not (32 <= exe[r] < 127):
            break
        start -= step
    end = p_raw
    while end + step <= len(exe):
        v = struct.unpack_from(fmt, exe, end)[0]
        r = va_to_raw(v)
        if r is None or r >= len(exe) or not (32 <= exe[r] < 127):
            break
        end += step

    count = (end - start) // step
    names: List[str] = []
    for i in range(count):
        v = struct.unpack_from(fmt, exe, start + i * step)[0]
        r = va_to_raw(v)
        if r is None:
            return {}
        z = exe.find(b"\x00", r)
        names.append(exe[r:z].decode("ascii", errors="replace"))

    # Locate the paired offsets table right after the name pointer table:
    # preceded by 0x3f800000 (1.0f) and starting at 0x00000000
    sentinel = struct.pack("<II", 0x3F800000, 0)
    sent_pos = exe.find(sentinel, end, end + 0x400)
    if sent_pos < 0:
        return {}
    off_tbl = sent_pos + 4
    if off_tbl + count * 4 > len(exe):
        return {}
    offsets = struct.unpack_from(f"<{count}I", exe, off_tbl)

    # Split into contiguous offset runs (Run k == data{k:03d}.bin)
    runs: List[List[Tuple[str, int]]] = []
    cur: List[Tuple[str, int]] = [(names[0], offsets[0])]
    for i in range(1, count):
        if offsets[i] < offsets[i - 1]:
            runs.append(cur)
            cur = [(names[i], offsets[i])]
        else:
            cur.append((names[i], offsets[i]))
    runs.append(cur)

    if len(runs) != 21:
        return {}

    by_bin: Dict[str, List[_ExeEntry]] = {}
    bdir = game_dir / "_fg_slim_backup"
    for r_idx, run in enumerate(runs):
        bin_name = f"data{r_idx:03d}.bin"
        live_p = game_dir / bin_name
        bak_p = bdir / bin_name
        if live_p.is_file():
            arc_sz = live_p.stat().st_size
        elif bak_p.is_file():
            arc_sz = bak_p.stat().st_size
        else:
            arc_sz = run[-1][1]
        entries: List[_ExeEntry] = []
        for j, (nm, off) in enumerate(run):
            nxt = run[j + 1][1] if j + 1 < len(run) else arc_sz
            sz = max(0, nxt - off)
            entries.append(_ExeEntry(bin_name, nm, off, sz))
        by_bin[bin_name] = entries
    return by_bin


def _find_wmv_movies(game_dir: Path) -> List[Path]:
    hits: List[Path] = []
    for p in game_dir.rglob("*.wmv"):
        if "_fg_slim_backup" in p.parts:
            continue
        if p.is_file() and p.stat().st_size > 16384:
            hits.append(p)
    return hits


def _existing_bins(game_dir: Path, names: Tuple[str, ...]) -> List[Path]:
    return [game_dir / n for n in names if (game_dir / n).is_file() and (game_dir / n).stat().st_size > 0]


# Archives Windows can pack well, with the share of their size that is saved. The others
# are compressed already or mostly voices.
COMPACT_SAVINGS = {
    "data000.bin": 0.6,
    "data002.bin": 0.5,
    "data005.bin": 0.5,
    "data006.bin": 0.3,
    "data008.bin": 0.5,
    "data010.bin": 0.7,
}


class MBTLModule(GameModule):
    id = "mbtl"
    name = "Melty Blood: Type Lumina"
    app_id = "1372280"
    dir_hints = ("MELTY BLOOD TYPE LUMINA",)

    def _collect_sparse_targets(self, game_dir: Path, category: str, table: Dict[str, List[_ExeEntry]]) -> Dict[str, List[Tuple[int, int]]]:
        result: Dict[str, List[Tuple[int, int]]] = {}
        for bin_name, prefixes in SPARSE_RULES.get(category, []):
            bin_path = game_dir / bin_name
            if not bin_path.is_file():
                continue
            entries = table.get(bin_name, [])
            ranges = [
                (e.offset, e.offset + e.size)
                for e in entries
                if e.size >= MIN_SPARSE_ENTRY_SIZE
                and e.path.startswith(prefixes)
                and e.path.lower().endswith(MEDIA_EXTS)
            ]
            ranges = [sparse.aligned(s, e) for s, e in sparse.merge_ranges(ranges)]
            # Leaves out what was freed before, even if its backup is gone.
            ranges = sparse.still_allocated(bin_path, ranges)
            if ranges:
                result[bin_name] = ranges
        return result

    def _compact_targets(self, game_dir: Path) -> List[Path]:
        return [p for n in COMPACT_SAVINGS if (p := game_dir / n).is_file() and p.stat().st_size]

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        table = _parse_mbtl_exe_table(game_dir)

        # story_art
        sa_bins = _existing_bins(game_dir, STORY_ART_WHOLE_BINS)
        sa_sparse = self._collect_sparse_targets(game_dir, "story_art", table)
        sa_sz = sum(file_size_on_disk(p) for p in sa_bins) + sum(e - s for rs in sa_sparse.values() for s, e in rs)
        sa_cnt = len(sa_bins) + len(sa_sparse)
        if sa_sz > 0:
            opts.append(
                SlimOption(
                    "story_art",
                    "Remove Story Art & Dialogue Data",
                    "Remove data019.bin + sparse-punch BattleRes/talk in data005.bin & data/_talk in data008.bin",
                    True,
                    sa_sz,
                    sa_cnt,
                )
            )

        # gallery_art
        ga_bins = _existing_bins(game_dir, GALLERY_ART_WHOLE_BINS)
        ga_sparse = self._collect_sparse_targets(game_dir, "gallery_art", table)
        ga_sz = sum(file_size_on_disk(p) for p in ga_bins) + sum(e - s for rs in ga_sparse.values() for s, e in rs)
        ga_cnt = len(ga_bins) + len(ga_sparse)
        if ga_sz > 0:
            opts.append(
                SlimOption(
                    "gallery_art",
                    "Remove Gallery Art Packs",
                    "Remove data020.bin + sparse-punch grpdat/Gallery in data010.bin",
                    True,
                    ga_sz,
                    ga_cnt,
                )
            )

        # story_voices
        sv_sparse = self._collect_sparse_targets(game_dir, "story_voices", table)
        sv_sz = sum(e - s for rs in sv_sparse.values() for s, e in rs)
        if sv_sz > 0:
            opts.append(
                SlimOption(
                    "story_voices",
                    "Remove Story & Gallery Voices",
                    "NTFS sparse-punch se/talk & se/gallery in data012.bin (keeps battle/normal/win voices)",
                    True,
                    sv_sz,
                    len(sv_sparse),
                )
            )

        # unused_langs
        lang_bins = _existing_bins(game_dir, NON_ENGLISH_LANG_BINS)
        if lang_bins:
            sz = sum(file_size_on_disk(p) for p in lang_bins)
            opts.append(
                SlimOption(
                    "unused_langs",
                    "Remove Non-English Language Packs",
                    "Remove Korean, S/T Chinese, French, Portuguese, Spanish .bin packs (keeps English data000.bin & Region data002.bin)",
                    True,
                    sz,
                    len(lang_bins),
                )
            )

        # movies
        movies = _find_wmv_movies(game_dir)
        if movies:
            sz = sum(file_size_on_disk(p) for p in movies)
            opts.append(
                SlimOption(
                    "movies",
                    "Stub Opening/Ending WMV Movies",
                    f"Replace {len(movies)} .wmv movie(s) in Movie/ with 4 KB black stub",
                    True,
                    sz,
                    len(movies),
                )
            )

        opts += compact.option(self._compact_targets(game_dir), lambda p: COMPACT_SAVINGS[p.name])

        notes = "Uses MBTL.exe embedded archive table + NTFS sparse-punching (actual size on disk)."
        if not table:
            notes = "Warning: could not parse MBTL.exe table; only whole-file packs and movies available."
        return ScanResult(dir_size_bytes(game_dir), opts, notes=notes)

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        table = _parse_mbtl_exe_table(game_dir)
        whole_bins: List[Path] = []
        if "story_art" in selected_ids:
            whole_bins += _existing_bins(game_dir, STORY_ART_WHOLE_BINS)
        if "gallery_art" in selected_ids:
            whole_bins += _existing_bins(game_dir, GALLERY_ART_WHOLE_BINS)
        if "unused_langs" in selected_ids:
            whole_bins += _existing_bins(game_dir, NON_ENGLISH_LANG_BINS)

        sparse_jobs: List[Tuple[str, str, List[Tuple[int, int]]]] = []
        for cat in ("story_art", "gallery_art", "story_voices"):
            if cat in selected_ids:
                for bn, ranges in self._collect_sparse_targets(game_dir, cat, table).items():
                    sparse_jobs.append((cat, bn, ranges))

        movies = _find_wmv_movies(game_dir) if "movies" in selected_ids else []
        total_steps = len(whole_bins) + len(sparse_jobs) + len(movies)
        if total_steps == 0 and "compact" not in selected_ids:
            return "Nothing selected."

        bdir = game_dir / "_fg_slim_backup"
        orig_total = dir_size_bytes(game_dir)
        step = 0

        def going(p: Path) -> str:
            for oid, names in (("story_art", STORY_ART_WHOLE_BINS), ("gallery_art", GALLERY_ART_WHOLE_BINS)):
                if oid in selected_ids and p in _existing_bins(game_dir, names):
                    return oid
            return "unused_langs"

        at = steps.along(
            [going(p) for p in whole_bins] + [cat for cat, _, _ in sparse_jobs] + ["movies"] * len(movies)
        )
        for p in whole_bins:
            at(step)
            step += 1
            if progress_cb:
                progress_cb(step, total_steps, p.name)
            if keep_backup:
                dst = bdir / p.relative_to(game_dir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    sparse.move_file(p, dst)
                else:
                    p.unlink()
            else:
                p.unlink()

        for cat, bn, ranges in sparse_jobs:
            at(step)
            step += 1
            if progress_cb:
                progress_cb(step, total_steps, bn)
            bak_file = (bdir / f"{bn}.{cat}.ranges") if keep_backup else None
            sparse.punch(game_dir / bn, ranges, bak_file)

        if movies:
            wmv_stub = get_dummy_wmv_bytes()
            for p in movies:
                at(step)
                step += 1
                if keep_backup:
                    dst = bdir / p.relative_to(game_dir)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if not dst.exists():
                        sparse.move_file(p, dst)
                p.write_bytes(wmv_stub)
                if progress_cb:
                    progress_cb(step, total_steps, p.name)

        if "compact" in selected_ids:
            steps.begin(["compact"], progress_cb)
            compact.compress_files(self._compact_targets(game_dir), progress_cb)

        new_total = dir_size_bytes(game_dir)
        return f"MBTL slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / "_fg_slim_backup"
        if not bdir.is_dir():
            return "No MBTL backup found."
        restored = sparse.restore_tree(game_dir)
        return f"Restored {restored} MBTL items."
