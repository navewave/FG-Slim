"""FATAL FURY: City of the Wolves (UE5 IoStore + Pak) module for FG-Slim.

Supports:
  - 64 KB-aligned NTFS sparse-punching of Arcade/Story/Command-List .mp4 movies
    inside pakchunk0/1/4-Windows.pak (~16.10 GB freed on disk), keeping all .pak,
    .sig, index blocks, OP/Title/SpcialMovie videos, and .ucas/.utoc IoStore
    containers mounted cleanly with zero launch options.
  - Freeing empty padding inside the (encrypted, signed) IoStore containers, which is lossless.
  - Moving out the pakchunk*optional containers. They only hold the largest size of each
    texture (.uptnl); Unreal uses the next size when they are not installed.
  - Backups are dropped once a game update has replaced the files they belong to.
  - Full reversible backup & restore in _fg_slim_backup/ (.ranges).
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Dict, List, Set, Tuple

from Crypto.Cipher import AES

from fg_slim.core import iostore, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.steam import dir_size_bytes, file_size_on_disk

COTW_AES_KEY = bytes.fromhex(
    "2732554A3AE54CFCB7BDCE9A635E756CB9BB4D58B1B69585AF2EEAC75AD9E0CB"
)
PAK_MAGIC = 0x5A6F12E1
FOOTER_SIZE = 221
_VERSIONS = "archive_versions.json"


MOVIE_PAKS = (
    "pakchunk0-Windows.pak",
    "pakchunk1-Windows.pak",
    "pakchunk4-Windows.pak",
)


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "CotW" / "Content" / "Paks"


def _aes_dec(data: bytes) -> bytes:
    pad = (16 - len(data) % 16) % 16
    return AES.new(COTW_AES_KEY, AES.MODE_ECB).decrypt(data + b"\x00" * pad)[: len(data)]


def _read_fstring(buf: bytes, pos: int) -> Tuple[str, int]:
    (n,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if n == 0:
        return "", pos
    if n < 0:
        n = -n
        return buf[pos : pos + n * 2].decode("utf-16le").rstrip("\x00"), pos + n * 2
    return buf[pos : pos + n].decode("utf-8", errors="replace").rstrip("\x00"), pos + n


def _parse_pak_index(pak_path: Path):
    """Parse and SHA-1 verify UE5 Pak v11 footer, primary index, and full directory index."""
    sz = pak_path.stat().st_size
    with open(pak_path, "rb") as f:
        f.seek(sz - FOOTER_SIZE)
        footer = f.read(FOOTER_SIZE)
        mp = footer.rfind(struct.pack("<I", PAK_MAGIC))
        if mp < 0:
            raise ValueError(f"UE5 pak magic not found in {pak_path.name}")
        _ver, idx_off, idx_sz = struct.unpack_from("<IQQ", footer, mp + 4)
        idx_hash_expected = footer[mp + 24 : mp + 44]
        enc = bool(footer[mp - 1])
        f.seek(idx_off)
        idx_raw = f.read(idx_sz)

    idx = _aes_dec(idx_raw) if enc else idx_raw
    if hashlib.sha1(idx).digest() != idx_hash_expected:
        raise ValueError(f"Primary index SHA-1 mismatch in {pak_path.name}")

    pos = 0
    _mount, pos = _read_fstring(idx, pos)
    _num_entries, _path_hash_seed = struct.unpack_from("<iQ", idx, pos)
    pos += 12

    (has_phi,) = struct.unpack_from("<I", idx, pos)
    pos += 4
    phi_off = idx_off
    if has_phi:
        phi_off, phi_sz, phi_hash_expected = struct.unpack_from("<QQ20s", idx, pos)
        pos += 36

    (has_fdi,) = struct.unpack_from("<I", idx, pos)
    pos += 4
    if not has_fdi:
        raise ValueError(f"FullDirectoryIndex missing in {pak_path.name}.")
    fdi_off, fdi_sz, fdi_hash_expected = struct.unpack_from("<QQ20s", idx, pos)
    pos += 36

    (enc_entries_sz,) = struct.unpack_from("<i", idx, pos)
    pos += 4
    enc_entries = idx[pos : pos + enc_entries_sz]

    with open(pak_path, "rb") as f:
        if has_phi:
            f.seek(phi_off)
            phi_raw = f.read(phi_sz)
            phi_bytes = _aes_dec(phi_raw) if enc else phi_raw
            if hashlib.sha1(phi_bytes).digest() != phi_hash_expected:
                raise ValueError(f"PathHashIndex SHA-1 mismatch in {pak_path.name}")
        f.seek(fdi_off)
        fdi_raw = f.read(fdi_sz)
        fdi_bytes = _aes_dec(fdi_raw) if enc else fdi_raw
        if hashlib.sha1(fdi_bytes).digest() != fdi_hash_expected:
            raise ValueError(f"FullDirectoryIndex SHA-1 mismatch in {pak_path.name}")

    data_end = min(idx_off, phi_off, fdi_off)
    fp = 0
    (n_dirs,) = struct.unpack_from("<i", fdi_bytes, fp)
    fp += 4
    entries: List[Tuple[int, int, str]] = []
    seen_eoffs = set()
    for _ in range(n_dirs):
        dname, fp = _read_fstring(fdi_bytes, fp)
        (nf,) = struct.unpack_from("<i", fdi_bytes, fp)
        fp += 4
        for _ in range(nf):
            fname, fp = _read_fstring(fdi_bytes, fp)
            (eoff,) = struct.unpack_from("<i", fdi_bytes, fp)
            fp += 4
            if eoff < 0 or eoff in seen_eoffs:
                continue
            seen_eoffs.add(eoff)
            (flags,) = struct.unpack_from("<I", enc_entries, eoff)
            ep = eoff + 4
            is_off32 = bool(flags & (1 << 31))
            is_unc32 = bool(flags & (1 << 30))
            off = struct.unpack_from("<I" if is_off32 else "<Q", enc_entries, ep)[0]
            ep += 4 if is_off32 else 8
            unc = struct.unpack_from("<I" if is_unc32 else "<Q", enc_entries, ep)[0]
            entries.append((off, unc, dname + fname))

    entries.sort(key=lambda x: x[0])
    return {"data_end": data_end, "entries": entries}


def _movie_sparse_ranges(pak_path: Path) -> Tuple[List[Tuple[int, int]], int]:
    """Return merged 64 KB-aligned byte ranges for non-OP .mp4 entries in pak_path."""
    info = _parse_pak_index(pak_path)
    entries = info["entries"]
    data_end = info["data_end"]
    ranges: List[Tuple[int, int]] = []
    movie_count = 0

    for i, (off, _unc, path) in enumerate(entries):
        nxt = entries[i + 1][0] if i + 1 < len(entries) else data_end
        pl = path.lower()
        if not pl.endswith(".mp4"):
            continue
        if any(k in pl for k in ("opn", "animeop", "title", "opening", "spcialmovie", "charactertrailer")):
            continue
        movie_count += 1
        a = ((off + 65535) // 65536) * 65536
        b = (nxt // 65536) * 65536
        if b > a:
            ranges.append((a, b))

    return sparse.merge_ranges(ranges), movie_count


def _optional_files(game_dir: Path) -> List[Path]:
    """All parts of the containers with the largest texture sizes; they only work as a set."""
    return sorted(p for p in _paks_dir(game_dir).glob("pakchunk*optional-Windows.*") if p.is_file())


def _version(path: Path) -> str:
    """Tells builds of an archive apart: a pak's footer holds the hash of its index."""
    if path.suffix != ".pak":
        return hashlib.sha1(path.read_bytes()).hexdigest()
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - FOOTER_SIZE))
        return hashlib.sha1(f.read()).hexdigest()


def _base_table(game_dir: Path, optional: str) -> Path:
    """The container that an optional container's textures belong to."""
    return _paks_dir(game_dir) / (optional.split("optional-")[0] + "-Windows.utoc")


def _load_versions(game_dir: Path) -> Dict[str, str]:
    try:
        return json.loads((game_dir / BACKUP_DIR / _VERSIONS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_versions(game_dir: Path, known: Dict[str, str]) -> None:
    path = game_dir / BACKUP_DIR / _VERSIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(known), encoding="utf-8")


def _remember(game_dir: Path, archive: Path) -> None:
    known = _load_versions(game_dir)
    known[archive.name] = _version(archive)
    _save_versions(game_dir, known)


def _drop_stale_backups(game_dir: Path) -> int:
    """Remove backups from before a game update; putting them back would break the game."""
    pdir = _paks_dir(game_dir)
    bdir = game_dir / BACKUP_DIR / pdir.relative_to(game_dir)
    known = _load_versions(game_dir)
    stale = 0
    for name, version in list(known.items()):
        archive = pdir / name
        if archive.is_file() and _version(archive) == version:
            continue
        old = list(bdir.glob(f"{name}.ranges*"))
        if archive.suffix == ".utoc":
            old += bdir.glob(f"{name.split('-')[0]}optional-Windows.*")
        for p in old:
            p.unlink()
        del known[name]
        stale += 1
    # Steam has put these back itself.
    for p in list(bdir.glob("pakchunk*optional-Windows.*")):
        if (pdir / p.name).exists():
            p.unlink()
            stale += 1
    if stale:
        _save_versions(game_dir, known)
    return stale


class CotWModule(GameModule):
    id = "cotw"
    name = "FATAL FURY: City of the Wolves"
    app_id = "2492040"
    dir_hints = ("CotW",)
    launch_options_note = ""

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        pdir = _paks_dir(game_dir)

        punchable_total = 0
        movie_count_total = 0
        for name in MOVIE_PAKS:
            pak = pdir / name
            if not pak.is_file() or pak.stat().st_size < 10000:
                continue
            try:
                ranges, mcnt = _movie_sparse_ranges(pak)
                punch_sz = sparse.total(sparse.still_allocated(pak, ranges))
                if punch_sz > 0:
                    punchable_total += punch_sz
                    movie_count_total += mcnt
            except Exception:
                pass

        if punchable_total > 0:
            opts.append(
                SlimOption(
                    "movies",
                    "Sparse-Punch Story/Arcade/Command-List Movies",
                    f"NTFS sparse-punches {movie_count_total:,} .mp4 movies in pakchunk0/1/4 while keeping all .pak/.sig/IoStore containers and OP videos intact",
                    True,
                    punchable_total,
                    movie_count_total,
                )
            )

        optional = _optional_files(game_dir)
        if optional:
            opts.append(
                SlimOption(
                    "optional_textures",
                    "Remove the Largest Texture Size",
                    "Moves out the pakchunk*optional containers; textures use their next size and look softer up close",
                    False,
                    sum(file_size_on_disk(p) for p in optional),
                    len(optional),
                    aggressive=True,
                )
            )

        containers = iostore.open_all(pdir, layout_only=True)
        empty = sum(
            sparse.total(sparse.still_allocated(c.ucas, iostore.padding(c)))
            for c in containers if c.ucas not in optional
        )
        if empty:
            opts.append(
                SlimOption(
                    "padding",
                    "Free Empty Space Inside Game Archives (Lossless)",
                    "Frees all-zero padding between files in the .ucas containers; nothing is lost and no backup is needed",
                    True,
                    empty,
                    len(containers),
                )
            )

        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE5 IoStore + Pak v11. Keeps all .pak/.sig/.ucas mounted; zero launch options required.",
        )

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        pdir = _paks_dir(game_dir)
        bdir = game_dir / BACKUP_DIR
        orig_total = dir_size_bytes(game_dir)
        did = False
        _drop_stale_backups(game_dir)

        if "movies" in selected_ids:
            steps.begin(["movies"], progress_cb)
            paks = [pdir / n for n in MOVIE_PAKS if (pdir / n).is_file() and (pdir / n).stat().st_size >= 10000]
            for idx, pak in enumerate(paks):
                ranges, _mcnt = _movie_sparse_ranges(pak)
                if not sparse.still_allocated(pak, ranges):
                    continue
                if progress_cb:
                    progress_cb(idx + 1, len(paks), pak.name)
                bak_file = (bdir / pak.relative_to(game_dir)).with_suffix(".pak.ranges") if keep_backup else None
                sparse.punch(pak, ranges, bak_file)
                if keep_backup:
                    _remember(game_dir, pak)
                did = True

        if "optional_textures" in selected_ids:
            steps.begin(["optional_textures"], progress_cb)
            for n, p in enumerate(files := _optional_files(game_dir), 1):
                if progress_cb:
                    progress_cb(n, len(files), p.name)
                if keep_backup:
                    dst = bdir / p.relative_to(game_dir)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if (base := _base_table(game_dir, p.name)).is_file():
                        _remember(game_dir, base)
                    sparse.move_file(p, dst)
                else:
                    p.unlink()
                did = True

        if "padding" in selected_ids:
            steps.begin(["padding"], progress_cb)
            containers = iostore.open_all(pdir, layout_only=True)
            for n, c in enumerate(containers, 1):
                if progress_cb:
                    progress_cb(n, len(containers), c.ucas.name)
                todo = sparse.still_allocated(c.ucas, iostore.padding(c))
                did |= sparse.punch(c.ucas, iostore.only_zeros(c.ucas, todo), None) > 0

        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return (
            f"Fatal Fury: CotW slimmed: {orig_total / 1e9:.2f} GB -> "
            f"{new_total / 1e9:.2f} GB (saved {(orig_total - new_total) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No Fatal Fury: CotW backup found."
        stale = _drop_stale_backups(game_dir)
        (bdir / _VERSIONS).unlink(missing_ok=True)
        restored = sparse.restore_tree(game_dir)
        note = f" Skipped {stale} archives that a game update has replaced." if stale else ""
        return f"Restored {restored} Fatal Fury: CotW files.{note}"
