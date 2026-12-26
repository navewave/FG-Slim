"""The King of Fighters XV (UE4.26 Pak v11, AES-encrypted) module for FG-Slim.

Supports:
  - Stubbing all 112 .mp4 movies inside pakchunk0-WindowsNoEditor.pak (25.33 GB -> ~0.2 MB)
    via a self-contained flag-preserving Pak v11 repacker using KOF XV's public AES key.
  - Removing pakchunk0optional-WindowsNoEditor.{pak,sig} (0.34 GB) and
    pakchunk1optional-WindowsNoEditor.{pak,sig} (12.39 GB) optional high-res texture mips (.uptnl).
  - Silencing the DJ Station music (1.35 GB) and gallery audio (0.09 GB) in place inside
    pakchunk1; the packs stay valid, only the recordings are blanked.
  - Full reversible backup & restore in _fg_slim_backup/.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Set, Tuple

from Crypto.Cipher import AES

from fg_slim.core import gentle, silence, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_mp4_bytes
from fg_slim.core.steam import dir_size_bytes, new_archive

KOFXV_AES_KEY = bytes.fromhex(
    "22BB765FC95A096C0668A534CD8B3370EF3D47208F4E5361A81D2684228FF685"
)
PAK_MAGIC = 0x5A6F12E1
FOOTER_SIZE = 221
COPY_CHUNK = 4 * 1024 * 1024

OPTIONAL_PAKS = (
    "pakchunk0optional-WindowsNoEditor.pak",
    "pakchunk0optional-WindowsNoEditor.sig",
    "pakchunk1optional-WindowsNoEditor.pak",
    "pakchunk1optional-WindowsNoEditor.sig",
)


# Option id -> (audio pack inside pakchunk1, label, description)
AUDIO_PACKS = {
    "djs_music": (
        "WwiseAudio/Windows/orange_djs_bgm.pck",
        "Silence DJ Station Music",
        "Blanks the 304 DJ Station songs; they play as silence, also when picked for a match",
    ),
    "gallery_audio": (
        "WwiseAudio/Windows/launch_gallery.pck",
        "Silence Gallery Audio",
        "Blanks the recordings that are only used in the gallery",
    ),
}
AUDIO_PAK = "pakchunk1-WindowsNoEditor.pak"
# Packs that hold songs between other sounds: (packed size as a share of the full size, share of
# the packed size that is music).
MUSIC_PACKS = {
    "pakchunk0-WindowsNoEditor.pak": {"KOFXV/Content/WwiseAudio/Windows/orange_launch.pck": (0.71, 0.60)},
    AUDIO_PAK: {
        f"WwiseAudio/Windows/{name}.pck": shares
        for name, shares in {
            "day1": (0.67, 0.27),
            "orange_d13": (0.80, 0.33),
            "orange_d15": (0.87, 0.18),
            "orange_d16": (0.89, 0.60),
            "orange_d17": (0.92, 0.74),
            "orange_d18": (0.90, 0.79),
            "orange_d20": (0.84, 0.23),
            "orange_d21": (0.90, 0.40),
            "orange_dlc1": (0.91, 0.73),
            "orange_dlc2": (0.90, 0.43),
            "orange_dlc3": (0.86, 0.53),
            "orange_dlc4": (0.90, 0.67),
            "orange_season3": (0.87, 0.50),
        }.items()
    },
}
_BLOCK = 65536
_TRIMMED = "trimmed_paks.json"


def _aes_dec(data: bytes) -> bytes:
    pad = (16 - len(data) % 16) % 16
    return AES.new(KOFXV_AES_KEY, AES.MODE_ECB).decrypt(data + b"\x00" * pad)[: len(data)]


def _aes_enc(data: bytes) -> bytes:
    pad = (16 - len(data) % 16) % 16
    return AES.new(KOFXV_AES_KEY, AES.MODE_ECB).encrypt(data + b"\x00" * pad)


def _read_fstring(buf: bytes, pos: int) -> Tuple[str, int]:
    (n,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if n == 0:
        return "", pos
    if n < 0:
        n = -n
        return buf[pos : pos + n * 2].decode("utf-16le").rstrip("\x00"), pos + n * 2
    return buf[pos : pos + n].decode("utf-8", errors="replace").rstrip("\x00"), pos + n


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "KOFXV" / "Content" / "Paks"


def _parse_pak0_index(pak_path: Path, skip_deleted: bool = False):
    """Parse footer, primary index, path hash index, full directory index, and entries."""
    sz = pak_path.stat().st_size
    with open(pak_path, "rb") as f:
        f.seek(sz - FOOTER_SIZE)
        footer = f.read(FOOTER_SIZE)
        mp = footer.rfind(struct.pack("<I", PAK_MAGIC))
        if mp < 0:
            raise ValueError(f"UE4 pak magic not found in {pak_path.name}")
        ver, idx_off, idx_sz = struct.unpack_from("<IQQ", footer, mp + 4)
        enc = bool(footer[mp - 1])
        f.seek(idx_off)
        idx_raw = f.read(idx_sz)

    idx = _aes_dec(idx_raw) if enc else idx_raw
    pos = 0
    mount, pos = _read_fstring(idx, pos)
    num_entries, path_hash_seed = struct.unpack_from("<iQ", idx, pos)
    pos += 12

    has_phi, = struct.unpack_from("<I", idx, pos)
    pos += 4
    phi_meta_pos = pos
    phi_off = phi_sz = 0
    if has_phi:
        phi_off, phi_sz = struct.unpack_from("<QQ", idx, pos)
        pos += 36

    has_fdi, = struct.unpack_from("<I", idx, pos)
    pos += 4
    if not has_fdi:
        raise ValueError("FullDirectoryIndex missing in pakchunk0.")
    fdi_meta_pos = pos
    fdi_off, fdi_sz = struct.unpack_from("<QQ", idx, pos)
    pos += 36

    enc_entries_sz, = struct.unpack_from("<i", idx, pos)
    pos += 4
    enc_entries_pos = pos
    enc_entries = bytearray(idx[pos : pos + enc_entries_sz])

    with open(pak_path, "rb") as f:
        phi_bytes = b""
        if has_phi:
            f.seek(phi_off)
            phi_raw = f.read(phi_sz)
            phi_bytes = _aes_dec(phi_raw) if enc else phi_raw
        f.seek(fdi_off)
        fdi_raw = f.read(fdi_sz)
        fdi_bytes = _aes_dec(fdi_raw) if enc else fdi_raw

    # Walk FullDirectoryIndex to collect all encoded entry offsets and paths
    fp = 0
    (n_dirs,) = struct.unpack_from("<i", fdi_bytes, fp)
    fp += 4
    entries_by_eoff: Dict[int, dict] = {}
    for _ in range(n_dirs):
        dname, fp = _read_fstring(fdi_bytes, fp)
        (nf,) = struct.unpack_from("<i", fdi_bytes, fp)
        fp += 4
        for _ in range(nf):
            fname, fp = _read_fstring(fdi_bytes, fp)
            (eoff,) = struct.unpack_from("<i", fdi_bytes, fp)
            fp += 4
            if skip_deleted and eoff == -(1 << 31):
                continue  # a patch notes here that an older file is gone
            if eoff in entries_by_eoff:
                continue
            flags, = struct.unpack_from("<I", enc_entries, eoff)
            ep = eoff + 4
            comp_idx = (flags >> 23) & 0x3F
            is_enc = bool(flags & (1 << 22))
            is_off32 = bool(flags & (1 << 31))
            is_unc32 = bool(flags & (1 << 30))
            is_sz32 = bool(flags & (1 << 29))
            off_pos = ep
            orig_off = struct.unpack_from("<I" if is_off32 else "<Q", enc_entries, ep)[0]
            ep += 4 if is_off32 else 8
            unc_pos = ep
            orig_unc = struct.unpack_from("<I" if is_unc32 else "<Q", enc_entries, ep)[0]
            ep += 4 if is_unc32 else 8
            sz_pos = ep if comp_idx else -1
            orig_csz = (
                struct.unpack_from("<I" if is_sz32 else "<Q", enc_entries, ep)[0]
                if comp_idx
                else orig_unc
            )
            entries_by_eoff[eoff] = {
                "eoff": eoff,
                "path": dname + fname,
                "flags": flags,
                "comp_idx": comp_idx,
                "is_enc": is_enc,
                "is_off32": is_off32,
                "is_unc32": is_unc32,
                "is_sz32": is_sz32,
                "off_pos": off_pos,
                "unc_pos": unc_pos,
                "sz_pos": sz_pos,
                "orig_off": orig_off,
                "orig_unc": orig_unc,
                "orig_csz": orig_csz,
            }

    return {
        "footer": bytearray(footer),
        "magic_pos": mp,
        "ver": ver,
        "enc": enc,
        "idx_off": idx_off,
        "idx_bytes": bytearray(idx),
        "has_phi": bool(has_phi),
        "phi_meta_pos": phi_meta_pos,
        "phi_bytes": phi_bytes,
        "fdi_meta_pos": fdi_meta_pos,
        "fdi_bytes": fdi_bytes,
        "enc_entries_pos": enc_entries_pos,
        "enc_entries": enc_entries,
        "entries": list(entries_by_eoff.values()),
    }


def _repack_pak0_stub_movies(
    pak_path: Path,
    game_dir: Path,
    keep_backup: bool,
    progress_cb: ProgressCb = None,
) -> int:
    """Repack pakchunk0-WindowsNoEditor.pak, replacing all .mp4 entries with stub.mp4."""
    info = _parse_pak0_index(pak_path)
    entries = sorted(info["entries"], key=lambda e: e["orig_off"])
    data_end = info["idx_off"]
    # Also respect phi_off/fdi_off if earlier than idx_off
    if info["has_phi"]:
        phi_off_orig = struct.unpack_from("<Q", info["idx_bytes"], info["phi_meta_pos"])[0]
        if phi_off_orig < data_end:
            data_end = phi_off_orig
    fdi_off_orig = struct.unpack_from("<Q", info["idx_bytes"], info["fdi_meta_pos"])[0]
    if fdi_off_orig < data_end:
        data_end = fdi_off_orig

    stub_mp4 = get_dummy_mp4_bytes()
    stub_enc = _aes_enc(stub_mp4)
    stub_hash = hashlib.sha1(stub_enc[: len(stub_mp4)]).digest()
    # Inline UE4.26 FPakEntry header for encrypted uncompressed entry (53 bytes)
    stub_hdr = (
        struct.pack("<QQQI20sBI", 0, len(stub_mp4), len(stub_mp4), 0, stub_hash, 0x01, 0)
    )
    stub_block = stub_hdr + stub_enc

    enc_entries = info["enc_entries"]
    tmp_path = pak_path.with_suffix(".pak.tmp")
    total_entries = len(entries)
    saved_bytes = 0

    with new_archive(tmp_path, pak_path) as dst, open(pak_path, "rb") as src:
        for i, e in enumerate(entries):
            orig_off = e["orig_off"]
            next_off = entries[i + 1]["orig_off"] if i + 1 < total_entries else data_end
            span = next_off - orig_off
            new_off = dst.tell()

            is_movie = (
                e["path"].lower().endswith(".mp4")
                and e["comp_idx"] == 0
                and e["orig_unc"] > len(stub_mp4) + 1024
            )
            if is_movie:
                dst.write(stub_block)
                saved_bytes += span - len(stub_block)
                struct.pack_into(
                    "<I" if e["is_unc32"] else "<Q",
                    enc_entries,
                    e["unc_pos"],
                    len(stub_mp4),
                )
            else:
                src.seek(orig_off)
                rem = span
                while rem > 0:
                    chunk = src.read(min(rem, COPY_CHUNK))
                    if not chunk:
                        break
                    dst.write(chunk)
                    rem -= len(chunk)

            struct.pack_into(
                "<I" if e["is_off32"] else "<Q",
                enc_entries,
                e["off_pos"],
                new_off,
            )
            if progress_cb and (i % 1000 == 0 or i == total_entries - 1):
                progress_cb(i + 1, total_entries, "pakchunk0-WindowsNoEditor.pak")

        # Write EncodedPakEntries back into Primary Index
        epos = info["enc_entries_pos"]
        idx_bytes = info["idx_bytes"]
        idx_bytes[epos : epos + len(enc_entries)] = enc_entries

        # Write PathHashIndex (re-encrypted; UE4 hashes the decrypted index bytes)
        if info["has_phi"]:
            phi_hash = hashlib.sha1(info["phi_bytes"]).digest()
            phi_enc = _aes_enc(info["phi_bytes"]) if info["enc"] else info["phi_bytes"]
            new_phi_off = dst.tell()
            dst.write(phi_enc)
            struct.pack_into(
                "<QQ20s", idx_bytes, info["phi_meta_pos"], new_phi_off, len(phi_enc), phi_hash
            )

        # Write FullDirectoryIndex (re-encrypted; UE4 hashes the decrypted index bytes)
        fdi_hash = hashlib.sha1(info["fdi_bytes"]).digest()
        fdi_enc = _aes_enc(info["fdi_bytes"]) if info["enc"] else info["fdi_bytes"]
        new_fdi_off = dst.tell()
        dst.write(fdi_enc)
        struct.pack_into(
            "<QQ20s", idx_bytes, info["fdi_meta_pos"], new_fdi_off, len(fdi_enc), fdi_hash
        )

        # Write Primary Index (re-encrypted; UE4 hashes the decrypted index bytes)
        idx_raw_final = bytes(idx_bytes)
        idx_hash = hashlib.sha1(idx_raw_final).digest()
        idx_enc = _aes_enc(idx_raw_final) if info["enc"] else idx_raw_final
        new_idx_off = dst.tell()
        dst.write(idx_enc)

        # Update Footer
        footer = info["footer"]
        mp = info["magic_pos"]
        struct.pack_into(
            "<IQQ20s", footer, mp + 4, info["ver"], new_idx_off, len(idx_enc), idx_hash
        )
        dst.write(footer)

    # Backup original pakchunk0 + .sig and swap in repacked pak
    bdir = game_dir / BACKUP_DIR
    sig_path = pak_path.with_suffix(".sig")
    if keep_backup:
        for src_p in (pak_path, sig_path):
            if src_p.is_file():
                dst_p = bdir / src_p.relative_to(game_dir)
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                if not dst_p.exists():
                    sparse.move_file(src_p, dst_p)
                else:
                    src_p.unlink()
    else:
        pak_path.unlink()
        if sig_path.is_file():
            sig_path.unlink()

    os.replace(tmp_path, pak_path)
    known = _load_trimmed(game_dir)
    if keep_backup and pak_path.name in known:
        # Parts saved before belong to the archive just moved to the backup folder.
        known[pak_path.name].append(_tail_id(pak_path))
        (bdir / _TRIMMED).write_text(json.dumps(known), encoding="utf-8")
    return saved_bytes


def _blank_bank(d: bytearray, start: int, size: int) -> None:
    """Blank the recordings inside a sound bank, keeping everything that describes them."""
    p = start
    while p + 8 <= start + size:
        tag, n = struct.unpack_from("<4sI", d, p)
        if p + 8 + n > start + size:
            raise ValueError("Unexpected sound bank layout.")
        if tag == b"DATA":
            d[p + 8 : p + 8 + n] = bytes(n)
        p += 8 + n


def blank_audio_pack(data: bytes) -> bytes:
    """The same Wwise file package with its recordings zeroed; size and layout are unchanged."""
    d = bytearray(data)
    tag, header, version, langs, banks, streams, _external = struct.unpack_from("<4s6I", d, 0)
    if tag != b"AKPK" or version != 1:
        raise ValueError("Unexpected audio pack layout.")
    at = 28 + langs
    for table, is_bank in ((at, True), (at + banks, False)):
        count, = struct.unpack_from("<I", d, table)
        for i in range(count):
            _id, unit, size, block, _lang = struct.unpack_from("<5I", d, table + 4 + i * 20)
            start = unit * block
            if start < header + 8 or start + size > len(d):
                raise ValueError("Unexpected audio pack layout.")
            if is_bank:
                _blank_bank(d, start, size)
            else:
                d[start : start + size] = bytes(size)
    return bytes(d)


def silence_songs(data: bytes) -> bytes:
    """The same Wwise file package with every long stereo recording silent. Voices and effects
    are mono or short."""
    d = bytearray(data)
    tag, header, version, langs, banks, _streams, _external = struct.unpack_from("<4s6I", d, 0)
    if tag != b"AKPK" or version != 1:
        raise ValueError("Unexpected audio pack layout.")
    table = 28 + langs + banks
    (count,) = struct.unpack_from("<I", d, table)
    for i in range(count):
        _id, unit, size, block, _lang = struct.unpack_from("<5I", d, table + 4 + i * 20)
        start = unit * block
        if start < header + 8 or start + size > len(d):
            raise ValueError("Unexpected audio pack layout.")
        head = silence.parse_wem(bytes(d[start : start + 512]), size)
        if head and head.channels > 1 and head.seconds >= 45:
            new = silence.wem(bytes(d[start : start + size]))
            if new:
                d[start : start + size] = new
    return bytes(d)


def _music_packs(pak: Path) -> Dict[str, int]:
    """The packs of this archive that still have their songs, with what silencing them frees."""
    packs = MUSIC_PACKS.get(pak.name, {})
    out: Dict[str, int] = {}
    if pak.is_file():
        for e in _parse_pak0_index(pak)["entries"]:
            if e["path"] in packs and e["comp_idx"]:
                usual, music = packs[e["path"]]
                if e["orig_csz"] / max(1, e["orig_unc"]) > usual * (1 - music / 2):
                    out[e["path"]] = int(e["orig_csz"] * music)
    return out


def _read_entry(pak_path: Path, path: str) -> bytes:
    from fg_slim.core.pak_io import PakReader

    with PakReader(pak_path, key=KOFXV_AES_KEY) as r:
        return r.read_entry_data(r.entries[path])


def _tail_id(pak_path: Path) -> str:
    """Identifies one version of a pak: its footer holds a hash of the whole index."""
    with open(pak_path, "rb") as f:
        f.seek(-FOOTER_SIZE, os.SEEK_END)
        return hashlib.sha1(f.read()).hexdigest()


def _replace_in_place(pak_path: Path, make: Dict[str, Callable[[bytes], bytes]],
                      game_dir: Path, keep_backup: bool) -> None:
    """Swap packed files for ones of equal size that pack smaller, and free the difference.

    Nothing else in the archive moves, so only the changed parts need a backup.
    """
    info = _parse_pak0_index(pak_path)
    by_path = {e["path"]: e for e in info["entries"]}
    table = info["enc_entries"]
    pieces: List[Tuple[Tuple[int, int], bytes]] = []
    for path, change in make.items():
        e = by_path[path]
        old = _read_entry(pak_path, path)
        new = change(old)
        count = (e["flags"] >> 6) & 0xFFFF
        if len(new) != len(old) or not e["is_enc"] or not e["comp_idx"] or (
            count != (len(new) + _BLOCK - 1) // _BLOCK
        ):
            raise ValueError(f"{path} can't be replaced in place.")
        head = 52 + count * 16 + 5
        body, blocks, sizes = bytearray(), bytearray(), []
        with ThreadPoolExecutor(gentle.workers()) as pool:
            for packed in pool.map(lambda at: zlib.compress(new[at : at + _BLOCK], 9), range(0, len(new), _BLOCK)):
                start = head + len(body)
                blocks += struct.pack("<QQ", start, start + len(packed))
                sizes.append(len(packed))
                body += _aes_enc(packed)
        with open(pak_path, "rb") as f:
            f.seek(e["orig_off"])
            header = f.read(head)
        if struct.unpack_from("<QQ", header, 8) != (e["orig_csz"], e["orig_unc"]):
            raise ValueError(f"{path} does not match the index.")
        header = (
            header[:8] + struct.pack("<Q", len(body)) + header[16:28]
            + hashlib.sha1(body).digest() + header[48:52] + bytes(blocks) + header[-5:]
        )
        span = (e["orig_off"], e["orig_off"] + head + e["orig_csz"])
        if len(header) + len(body) > span[1] - span[0]:
            raise ValueError(f"{path} would not get smaller.")
        pieces.append((span, header + bytes(body)))
        wide = "<I" if e["is_sz32"] else "<Q"
        struct.pack_into(wide, table, e["sz_pos"], len(body))
        struct.pack_into(f"<{count}I", table, e["sz_pos"] + struct.calcsize(wide), *sizes)

    index = info["idx_bytes"]
    index[info["enc_entries_pos"] : info["enc_entries_pos"] + len(table)] = table
    raw = _aes_enc(bytes(index)) if info["enc"] else bytes(index)
    footer = info["footer"]
    struct.pack_into("<20s", footer, info["magic_pos"] + 24, hashlib.sha1(index).digest())
    size = pak_path.stat().st_size
    pieces.append(((info["idx_off"], info["idx_off"] + len(raw)), raw))
    pieces.append(((size - FOOTER_SIZE, size), bytes(footer)))
    pieces.sort()

    bdir = game_dir / BACKUP_DIR
    backup = None
    # If the whole original is kept already, undo doesn't need these parts of the rewritten one.
    if keep_backup and not (bdir / pak_path.relative_to(game_dir)).is_file():
        backup = bdir / pak_path.relative_to(game_dir)
        backup = backup.with_name(backup.name + ".ranges")
        backup.parent.mkdir(parents=True, exist_ok=True)
        known = _load_trimmed(game_dir)
        known.setdefault(pak_path.name, []).append(_tail_id(pak_path))
        known[pak_path.name].append(hashlib.sha1(footer).hexdigest())
        (bdir / _TRIMMED).write_text(json.dumps(known), encoding="utf-8")
    sparse.overwrite(
        pak_path, [span for span, _ in pieces], lambda i, _old: (pieces[i][1], b""), backup
    )
    # The signature no longer matches; the game accepts a missing one with -fileopenlog.
    sig = pak_path.with_suffix(".sig")
    if sig.is_file():
        if backup:
            sparse.move_file(sig, backup.with_name(sig.name))
        else:
            sig.unlink()


def _load_trimmed(game_dir: Path) -> Dict[str, List[str]]:
    try:
        return json.loads((game_dir / BACKUP_DIR / _TRIMMED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _drop_stale_backups(game_dir: Path) -> int:
    """Remove partial backups of paks that a game update has replaced since."""
    known = _load_trimmed(game_dir)
    bdir = game_dir / BACKUP_DIR / _paks_dir(game_dir).relative_to(game_dir)
    stale = 0
    for name, seen in list(known.items()):
        pak = _paks_dir(game_dir) / name
        if pak.is_file() and _tail_id(pak) in seen:
            continue
        for p in [*bdir.glob(f"{name}.ranges*"), (bdir / name).with_suffix(".sig")]:
            p.unlink(missing_ok=True)
        del known[name]
        stale += 1
    if stale:
        (game_dir / BACKUP_DIR / _TRIMMED).write_text(json.dumps(known), encoding="utf-8")
    return stale


class KOFXVModule(GameModule):
    id = "kofxv"
    name = "The King of Fighters XV"
    app_id = "1498570"
    dir_hints = ("THE KING OF FIGHTERS XV",)
    launch_options_note = "-fileopenlog"

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        pdir = _paks_dir(game_dir)
        pak0 = pdir / "pakchunk0-WindowsNoEditor.pak"
        if pak0.is_file():
            try:
                info = _parse_pak0_index(pak0)
                stub_len = len(get_dummy_mp4_bytes())
                movies = [
                    e for e in info["entries"]
                    if e["path"].lower().endswith(".mp4") and e["orig_unc"] > stub_len + 1024
                ]
                if movies:
                    sz = sum(e["orig_unc"] for e in movies)
                    opts.append(
                        SlimOption(
                            "movies",
                            "Stub Story/Ending/OP MP4 Movies",
                            "Repack pakchunk0 replacing all .mp4 movies with 2 KB black stub",
                            True,
                            sz,
                            len(movies),
                        )
                    )
            except Exception:
                pass

        opt_files = [pdir / n for n in OPTIONAL_PAKS if (pdir / n).is_file()]
        if opt_files:
            sz = sum(p.stat().st_size for p in opt_files)
            opts.append(
                SlimOption(
                    "optional_textures",
                    "Remove Optional High-Res Texture Mips",
                    "Remove pakchunk0optional & pakchunk1optional (.uptnl highest-mip textures)",
                    True,
                    sz,
                    len([p for p in opt_files if p.suffix == ".pak"]),
                )
            )

        pak1 = pdir / AUDIO_PAK
        if pak1.is_file():
            by_path = {e["path"]: e for e in _parse_pak0_index(pak1)["entries"]}
            for option, (path, label, desc) in AUDIO_PACKS.items():
                e = by_path.get(path)
                if e and e["orig_csz"] > e["orig_unc"] // 20:  # a blanked one is far smaller
                    opts.append(SlimOption(option, label, desc, False, e["orig_csz"], 1))

        songs = [size for name in MUSIC_PACKS for size in _music_packs(pdir / name).values()]
        if songs:
            opts.append(
                SlimOption("music_off", "Remove Music", "Every stage, fighter and menu song plays as silence", False, sum(songs), len(songs))
            )

        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE4.26 Pak v11 (public AES key). No anti-cheat detected.",
        )

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        pdir = _paks_dir(game_dir)
        bdir = game_dir / BACKUP_DIR
        orig_total = dir_size_bytes(game_dir)
        did = False
        _drop_stale_backups(game_dir)

        audio = {
            AUDIO_PACKS[o.id][0]: blank_audio_pack
            for o in self.scan(game_dir).options if o.id in AUDIO_PACKS and o.id in selected_ids
        }
        for name in MUSIC_PACKS:
            make = dict(audio) if name == AUDIO_PAK else {}
            if "music_off" in selected_ids:
                make.update(dict.fromkeys(_music_packs(pdir / name), silence_songs))
            if make:
                steps.begin(selected_ids & {"music_off", *AUDIO_PACKS}, progress_cb)
                _replace_in_place(pdir / name, make, game_dir, keep_backup)
                did = True

        if "optional_textures" in selected_ids:
            steps.begin(["optional_textures"], progress_cb)
            for name in OPTIONAL_PAKS:
                p = pdir / name
                if p.is_file():
                    did = True
                    if keep_backup:
                        dst = bdir / p.relative_to(game_dir)
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        if not dst.exists():
                            sparse.move_file(p, dst)
                        else:
                            p.unlink()
                    else:
                        p.unlink()

        if "movies" in selected_ids:
            pak0 = pdir / "pakchunk0-WindowsNoEditor.pak"
            if pak0.is_file():
                steps.begin(["movies"], progress_cb)
                _repack_pak0_stub_movies(pak0, game_dir, keep_backup, progress_cb)
                did = True

        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return f"KOF XV slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No KOF XV backup found."
        stale = _drop_stale_backups(game_dir)
        (bdir / _TRIMMED).unlink(missing_ok=True)
        restored = sparse.restore_tree(game_dir)
        note = f" Skipped {stale} archives that a game update has replaced." if stale else ""
        return f"Restored {restored} KOF XV files.{note}"
