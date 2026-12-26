"""BlazBlue: Cross Tag Battle (ArcSys MD5-hashed, XOR'd FPAC) module for FG-Slim.

Files in asset/ are XOR'd with a repeating 43-byte key, starting at a different place in the
key for each file. The game always applies the key, so files can't be stored plain.

The game reports "NotFindFile" when a file it asks for is missing, so nothing is deleted:
pictures become empty ones and voices become silent ones, in the same format.
Voices ship as raw 16-bit sound; the game's own music is MS-ADPCM, a quarter of that size.
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from fg_slim.core import adpcm, compact, gentle, silence, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.movie_ops import get_dummy_wmv_bytes
from fg_slim.core.steam import dir_size_bytes
from fg_slim.games.p4au import _rebuild

BBTAG_XOR_KEY = bytes.fromhex(
    "F55C842AAD6154E70AFC996BD5A4D3D8482669CB0742135E1023D26D36C7C166DFA1ADF144447EC98E2499"
)
_KEY_LEN = len(BBTAG_XOR_KEY)
_FPAC_SIGS = {
    bytes(b"FPAC"[j] ^ BBTAG_XOR_KEY[(i + j) % _KEY_LEN] for j in range(4)): i
    for i in range(_KEY_LEN)
}
ASF_WMV_MAGIC = bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c")


_HEAD = 1024
# Share of its size that Windows' file compression saves on this game's art and data.
COMPACT_SAVING = 0.35
_ART = (
    "eptag", "epbb_", "eprw_", "epun_", "epp4_",
    "00evcg", "01evcg", "art_main", "bg_", "vc_location",
)  # chapter titles and gallery buttons (story_*, glr_*) stay, to keep those menus usable
# Every clip of a silent voice file points at this many bytes of silence.
_SILENCE = 2048


def _xor(raw: bytes, start: int) -> bytes:
    """Decode or encode (it is the same operation) from the given place in the key."""
    n = len(raw)
    key = ((BBTAG_XOR_KEY[start:] + BBTAG_XOR_KEY[:start]) * (n // _KEY_LEN + 1))[:n]
    return (int.from_bytes(raw, "little") ^ int.from_bytes(key, "little")).to_bytes(n, "little")


def _name(pac: bytes, at: int = 32) -> str:
    return pac[at : at + 32].split(b"\x00", 1)[0].decode("ascii", errors="replace")


def _bank_parts(bank: bytes) -> Tuple[int, int, int, int]:
    """Clip count and where a sound bank's info, clip list and sound data start."""
    info, _, clips = struct.unpack_from("<3I", bank, 12)
    wave = struct.unpack_from("<I", bank, 12 + 32)[0]
    count, clip_size = struct.unpack_from("<I", bank, info + 4)[0], struct.unpack_from("<I", bank, info + 72)[0]
    if clip_size != 24 or not count:
        raise ValueError("unknown sound bank layout")
    return count, info, clips, wave


def _empty_picture(hip: bytes) -> bytes:
    """A fully transparent picture of the same size and pixel format."""
    width, height, kind, extra = struct.unpack_from("<4I", hip, 16)
    if kind & 0xFFFF != 0x110:  # runs: pixel, count
        raise ValueError(f"unknown picture kind {kind:#x}")
    if extra:  # the stored part can be smaller than the picture
        width, height = struct.unpack_from("<II", hip, 32)
    runs, rest = divmod(width * height, 255)
    out = b"\0\0\0\0\xff" * runs + (bytes([0, 0, 0, 0, rest]) if rest else b"")
    head = bytearray(hip[: 32 + extra])
    struct.pack_into("<I", head, 8, len(head) + len(out))
    return bytes(head) + out


def _silent_bank(bank: bytes) -> bytes:
    """The same sound bank with every clip pointing at one short silence."""
    count, _, clips, wave = _bank_parts(bank)
    out = bytearray(bank[:wave])
    for i in range(count):
        at = clips + i * 24
        flags, fmt = struct.unpack_from("<II", bank, at)
        if fmt & 3 == 0 and fmt >> 31:  # raw 16-bit
            length = _SILENCE
            samples = length // (2 * (fmt >> 2 & 7))
        elif fmt & 3 == 0:  # raw 8-bit, where silence is 128 and not 0: play nothing at all
            length = 2 * (fmt >> 2 & 7)
            samples = 2
        elif fmt & 3 == 2 and fmt >> 23 & 0xFF == 112:  # MS-ADPCM, 134 bytes per 256 samples
            length = 134 * (fmt >> 2 & 7)
            samples = 256
        else:
            raise ValueError("unknown sound format")
        struct.pack_into("<6I", out, at, samples << 4 | flags & 15, fmt, 0, length, 0, 0)
    struct.pack_into("<I", out, 12 + 36, _SILENCE)
    return bytes(out) + bytes(_SILENCE)


def _small_bank(bank: bytes) -> bytes:
    """The same sound bank with its raw clips stored as MS-ADPCM, like the game's own music."""
    count, _, clips, wave = _bank_parts(bank)
    out, data = bytearray(bank[:wave]), bytearray()
    done: Dict[Tuple[int, int, int], Tuple[int, int]] = {}
    for i in range(count):
        at = clips + i * 24
        head, fmt, off, length, loop_at, loop_len = struct.unpack_from("<6I", bank, at)
        raw = bank[wave + off : wave + off + length]
        channels = fmt >> 2 & 7
        # Loops would have to start and end on a block, so looping clips stay as they are.
        convert = fmt & 3 == 0 and fmt >> 31 and channels in (1, 2) and length and not loop_len
        if len(raw) != length:
            raise ValueError("sound data cut short")
        key = (off, length, fmt)
        if key not in done:
            new = adpcm.encode(raw, channels) if convert else raw
            done[key] = (len(data), len(new))
            data += new + bytes(-len(new) % 4)
        new_off, new_len = done[key]
        if convert:
            head = new_len // (adpcm.BLOCK_BYTES * channels) * adpcm.SAMPLES << 4 | head & 15
            fmt = fmt & 0x7FFFFC | 112 << 23 | 2
        struct.pack_into("<6I", out, at, head, fmt, new_off, new_len, loop_at, loop_len)
    struct.pack_into("<I", out, 12 + 36, len(data))
    return bytes(out + data)


def _silent_song(path: Path) -> Optional[bytes]:
    """A music file at its full length, but silent."""
    raw = path.read_bytes()
    start = _FPAC_SIGS.get(raw[:4])
    try:
        pac = _rebuild(_xor(raw, start), lambda d: silence.wave_bank(d) if d[:4] == b"WBND" else d)
    except (TypeError, ValueError, struct.error):
        return None  # not laid out as expected
    return _xor(pac, start) if len(pac) == len(raw) else None


def _shrunk(data: bytes, option: str) -> bytes:
    """One file inside a pack, and the packs inside that, made smaller."""
    if data[:4] == b"FPAC":
        return _rebuild(data, lambda d: _shrunk(d, option))
    if option == "story_gallery_art":
        return _empty_picture(data) if data[:4] == b"HIP\0" else data
    if data[:4] == b"WBND":
        return _small_bank(data) if option == "compress_voices" else _silent_bank(data)
    return data


def _stand_in(path: Path, option: str) -> bytes:
    """The smaller version of a file, or b"" if it isn't laid out as expected."""
    raw = path.read_bytes()
    start = _FPAC_SIGS.get(raw[:4])
    if start is None:
        return b""
    try:
        new = _shrunk(_xor(raw, start), option)
    except (ValueError, struct.error):
        return b""
    return _xor(new, start) if len(new) < len(raw) else b""


def _shrink_file(job: Tuple[Path, Path, str, bool]) -> Path:
    path, backup, option, keep_backup = job
    if option == "music_off":
        silence.shrink_file(path, _silent_song(path), backup if keep_backup else None)
        return path
    new = get_dummy_wmv_bytes() if option == "movies" else _stand_in(path, option)
    if new:
        tmp = path.with_name(path.name + ".fgtmp")
        try:
            tmp.write_bytes(new)
            if keep_backup and not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(path, backup)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def _bank_state(f, pac: bytes, start: int) -> str:
    """"raw", "small" or "silent", from the first clip of a voice file; "" if it has no bank."""
    header, _, count, _, name_len = struct.unpack_from("<5I", pac, 4)
    entry = (header - 32) // max(1, count)
    if count != 2 or not _name(pac, 32 + entry).lower().endswith(".xwb"):
        return ""
    at = header + struct.unpack_from("<I", pac, 32 + entry + name_len + 4)[0]
    f.seek(at)
    bank = _xor(f.read(256), (start + at) % _KEY_LEN)
    if bank[:4] != b"WBND":
        return ""
    _, _, clips, _ = _bank_parts(bank)
    if struct.unpack_from("<I", bank, 12 + 36)[0] == _SILENCE:
        return "silent"
    return "small" if struct.unpack_from("<I", bank, clips + 4)[0] & 3 == 2 else "raw"


def _is_empty_art(pac: bytes) -> bool:
    """Whether the first picture in a pack is one of our empty ones."""
    at = struct.unpack_from("<I", pac, 4)[0]
    if pac[at : at + 4] == b"FPAC":
        at += struct.unpack_from("<I", pac, at + 4)[0]
    kind, extra = struct.unpack_from("<2I", pac, at + 24)
    return pac[at : at + 4] == b"HIP\0" and pac[at + 32 + extra :][:10] == b"\0\0\0\0\xff" * 2 and (
        struct.unpack_from("<I", pac, at + 8)[0] < 200_000
    )


def _folder(file_name: str, pack: str) -> str:
    """Which language's voices a file holds, if any: its name is the MD5 of its original path."""
    pack = pack[:-4] + ".pac" if pack.lower().endswith((".xsb", ".xwb")) else pack
    for folder, option in (("voice", "jp_voices"), ("voice_eng", "en_voices")):
        for sub in ("", "subvoice/", "result/"):
            if hashlib.md5(f"data/sound/{folder}/{sub}{pack}".encode()).hexdigest() == file_name:
                return option
    return ""


def _find_groups(game_dir: Path) -> Dict[str, List[Path]]:
    """Files per option. Voices that can still be made smaller are also under compress_voices."""
    groups: Dict[str, List[Path]] = {}
    asset_dir = game_dir / "asset"
    if not asset_dir.is_dir():
        return groups

    def add(option: str, path: Path) -> None:
        groups.setdefault(option, []).append(path)

    for p in sorted(asset_dir.iterdir()):
        try:
            if not p.is_file() or p.stat().st_size <= 4096:
                continue
            with open(p, "rb") as f:
                raw = f.read(_HEAD)
                if raw[:16] == ASF_WMV_MAGIC:
                    if p.stat().st_size > 16384:
                        add("movies", p)
                    continue
                start = _FPAC_SIGS.get(raw[:4])
                if start is None:
                    continue
                pac = _xor(raw, start)
                name = _name(pac)
                low = name.lower()
                if low.endswith((".xsb", ".xwb")):
                    state = _bank_state(f, pac, start)
                    option = _folder(p.name, name) or ("story_voices" if "scene" in low else "")
                    if option and state in ("raw", "small"):
                        add(option, p)
                    # Only songs start with a number, and a silent song is always compressed.
                    if not option and re.match(r"\d+_", low) and not compact.is_compressed(p):
                        add("music_off", p)
                    # Other sound files are effects (kept exact).
                    if (option or low.startswith("v")) and state == "raw":
                        add("compress_voices", p)
                    continue
        except (OSError, ValueError, struct.error):
            continue
        inner = _name(pac, struct.unpack_from("<I", pac, 4)[0] + 32) if low.startswith("fhd_") else ""
        if inner.lower().startswith(_ART) and p.stat().st_size > 100_000 and not _is_empty_art(pac):
            add("story_gallery_art", p)
        else:
            add("compact", p)
    return groups


class BBTAGModule(GameModule):
    id = "bbtag"
    name = "BlazBlue: Cross Tag Battle"
    app_id = "702890"
    dir_hints = ("BBTAG",)

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [game_dir]

    def scan(self, game_dir: Path) -> ScanResult:
        groups = _find_groups(game_dir)
        meta = [
            ("story_voices", "Silence Story Voices & Sounds", "Replace scene* / se_scene* story audio with silent banks", True, True),
            ("story_gallery_art", "Blank Story & Gallery Art", "Replace story, episode and gallery pictures with empty ones", True, True),
            ("movies", "Stub Opening WMV Movie", "Replace ASF/WMV movie(s) in asset/ with 4 KB black stub", True, True),
            ("compress_voices", "Compress Battle Voices", "Store the raw 16-bit voices as MS-ADPCM, the format of the game's own music", True, True),
            ("jp_voices", "Silence Japanese Battle Voices (Optional)", "Replace data/sound/voice/ battle, subvoice & win-quote packs with silent banks", False, True),
            ("en_voices", "Silence English Battle Voices (Optional)", "Replace data/sound/voice_eng/ battle, subvoice & win-quote packs with silent banks", False, False),
        ]
        if compact.supported():
            meta.append(("music_off", "Remove Music", "Every song in data/sound/bgm plays as silence", False, True))
        opts: List[SlimOption] = []
        for oid, label, desc, default, aggressive in meta:
            files = groups.get(oid, [])
            if oid == "compress_voices":
                story = set(groups.get("story_voices", []))
                files = [p for p in files if p not in story] if adpcm.available() else []
            if files:
                size = sum(p.stat().st_size for p in files)
                if oid == "compress_voices":
                    size = int(size * 0.73)
                opts.append(SlimOption(oid, label, desc, default, size, len(files), aggressive=aggressive))
        opts += compact.option(groups.get("compact", []), lambda _: COMPACT_SAVING)
        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="Decrypted via 43-byte ArcSys XOR key + MD5 voice-path matching.",
        )

    def apply(self, game_dir: Path, selected_ids: Set[str], keep_backup: bool = True, progress_cb: ProgressCb = None) -> str:
        groups = _find_groups(game_dir)
        work: Dict[Path, str] = {}
        # Later options don't touch what an earlier one already replaces.
        for oid in ("movies", "story_gallery_art", "story_voices", "jp_voices", "en_voices", "compress_voices", "music_off"):
            if oid in selected_ids and (oid != "compress_voices" or adpcm.available()) and (
                oid != "music_off" or compact.supported()
            ):
                for p in groups.get(oid, []):
                    work.setdefault(p, oid)
        packable = [p for p in groups.get("compact", []) if "compact" in selected_ids and not compact.is_compressed(p)]
        if not work and not packable:
            return "Nothing selected."

        bdir = game_dir / BACKUP_DIR
        orig_total = dir_size_bytes(game_dir)
        jobs = [(p, bdir / p.relative_to(game_dir), oid, keep_backup) for p, oid in work.items()]
        if jobs:
            at = steps.along([j[2] for j in jobs])
            with ProcessPoolExecutor(gentle.workers(12)) as pool:
                for i, p in enumerate(pool.map(_shrink_file, jobs, chunksize=4), 1):
                    at(i)
                    if progress_cb and (i % 10 == 0 or i == len(jobs)):
                        progress_cb(i, len(jobs), p.name)
        if packable:
            steps.begin(["compact"], progress_cb)
            compact.compress_files(packable, progress_cb)

        new_total = dir_size_bytes(game_dir)
        return f"BBTAG slimmed: {orig_total/1e9:.2f} GB -> {new_total/1e9:.2f} GB (saved {(orig_total-new_total)/1e9:.2f} GB)"

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No BBTAG backup found."
        restored = 0
        for p in sorted(bdir.rglob("*")):
            if p.is_file():
                dst = game_dir / p.relative_to(bdir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                sparse.move_file(p, dst)
                restored += 1
        return f"Restored {restored} BBTAG files."
