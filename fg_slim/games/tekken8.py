"""TEKKEN 8 (UE5 IoStore + loose CRIWARE .usm movies) module for FG-Slim.

Supports:
  - Stubbing loose Story / YellowBook / StoryDLC / StoryChapterSelect / StoryTournament /
    BlackPen .usm movies (~28.15 GB).
  - Stubbing loose CharEpisode .usm ending movies (~12.40 GB, 67 files).
  - Stubbing loose Gallery digest & TAM (Arcade Quest) .usm movies (~3.03 GB).
  - Keeps StartUp/Mov_UI_SU_OPmovie.usm intact (required by Tekken 8's boot movie player).
  - Freeing empty padding inside the IoStore containers (~11.7 GB, lossless).
  - Freeing data in base containers that a _P patch container replaces (~4.8 GB, lossless).
  - Capping the size of fighter, stage and lobby textures (in place, no re-encoding).
  - Silencing the music (~3.1 GB) inside pakchunk0/500; the game's sound banks say which clips are music.
  - Full reversible backup & restore in _fg_slim_backup/ (zero extra space via rename).
"""

from __future__ import annotations

import bisect
import hashlib
import json
import re
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterator, List, NamedTuple, Set, Tuple

from fg_slim.core import gentle, iostore, iostore_textures, silence, sparse, steps
from fg_slim.core.base import BACKUP_DIR, GameModule, ProgressCb, ScanResult, SlimOption
from fg_slim.core.pak_io import OodleCodec, PakEntryMeta, PakReader
from fg_slim.core.steam import dir_size_bytes

STORY_DIRS = (
    "Story",
    "StoryDLC",
    "StoryChapterSelect",
    "StoryTournament",
    "YellowBook",
    "BlackPen",
)
EPISODE_DIRS = ("CharEpisode",)
GALLERY_DIRS = ("Gallery", "TAM")


# Option id -> largest texture side that is kept.
TEXTURE_CAPS = {"textures_1024": 1024, "textures_512": 512}
TEXTURE_DIRS = (
    "Polaris/Content/Character/",
    "Polaris/Content/Stage/",
    "Polaris/Content/Lobby/",
    "Polaris/Content/TrueArcadeMode/",
    "Polaris/Content/Demo/",
    "Polaris/Content/Environment/",
)
# Some large textures can't be trimmed, so a little always seems to be left.
WORTH_TRIMMING = 3_000_000_000
_TABLES = "iostore_tables.json"

MUSIC_PAKS = tuple(f"pakchunk{n}-Windows{p}.pak" for n in (0, 500) for p in ("", "_0_P"))
# Songs of the lobbies and Arcade Quest, which the game plays like sound effects.
_SONG_BANK = re.compile(r"/Play_(\w*BGM|(TK8_)?AQ_M\d)\w*\.bnk$", re.IGNORECASE)
_BLOCK = 65536
_FOOTER = 221


def _paks_dir(game_dir: Path) -> Path:
    return game_dir / "Polaris" / "Content" / "Paks"


def _sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _tail_id(pak: Path) -> str:
    """Identifies one version of a pak: its footer holds a hash of the index."""
    with open(pak, "rb") as f:
        f.seek(-_FOOTER, 2)
        return hashlib.sha1(f.read()).hexdigest()


def bank_clips(bank: bytes) -> Iterator[Tuple[bool, int]]:
    """(is it a music track, clip number) for every clip a Wwise sound bank plays."""
    pos = 0
    while pos + 8 <= len(bank):
        size, = struct.unpack_from("<I", bank, pos + 4)
        if bank[pos : pos + 4] == b"HIRC":
            count, = struct.unpack_from("<I", bank, pos + 8)
            at = pos + 12
            for _ in range(count):
                kind, length = struct.unpack_from("<BI", bank, at)
                body = at + 5
                if kind == 2:  # a sound: its own number, plugin, stream type, clip
                    yield False, struct.unpack_from("<I", bank, body + 9)[0]
                elif kind == 11:  # a music track: flags, then a list of the same
                    clips, = struct.unpack_from("<I", bank, body + 5)
                    if 9 + clips * 14 <= length:
                        for i in range(clips):
                            yield True, struct.unpack_from("<I", bank, body + 14 + i * 14)[0]
                at = body + length
        pos += 8 + size


def _songs(game_dir: Path) -> Dict[Path, List[PakEntryMeta]]:
    """The songs in each pak that still make a sound."""
    clips: List[Tuple[Path, PakEntryMeta]] = []
    music: Set[int] = set()
    other: Set[int] = set()
    for name in MUSIC_PAKS:
        pak = _paks_dir(game_dir) / name
        if not pak.is_file():
            continue
        with PakReader(pak) as reader:
            for m in reader.iter_entries():
                if m.path.endswith(".wem"):
                    clips.append((pak, m))
                elif m.path.endswith(".bnk"):
                    named = bool(_SONG_BANK.search("/" + m.path))
                    for track, clip in bank_clips(reader.read_entry_data(m)):
                        (music if track or named else other).add(clip)
    music -= other
    out: Dict[Path, List[PakEntryMeta]] = {}
    for pak, m in clips:
        number = m.path.rsplit("/", 1)[-1][:-4]
        if number.isdigit() and int(number) in music and not m.flags & 1:
            out.setdefault(pak, []).append(m)
    for pak, songs in list(out.items()):
        with PakReader(pak) as reader:
            out[pak] = [m for m in songs if _makes_sound(reader, m)]
    return {pak: songs for pak, songs in out.items() if songs}


def _makes_sound(reader: PakReader, m: PakEntryMeta) -> bool:
    if m.comp_method and m.uncomp_size > 2 * _BLOCK:
        return m.comp_size > m.uncomp_size // 4  # silence packs far smaller than this
    data = reader.read_entry_data(m)
    return silence.wem(data) not in (None, data)


class _Piece(NamedTuple):
    start: int
    end: int
    data: bytes


def _silence_songs(pak: Path, songs: List[PakEntryMeta], game_dir: Path, keep_backup: bool,
                   progress_cb: ProgressCb = None) -> int:
    """Silence songs where they are. Nothing else in the pak moves; returns how many changed."""
    from fg_slim.games.kofxv import _parse_pak0_index

    info = _parse_pak0_index(pak, skip_deleted=True)
    if info["enc"]:
        raise ValueError(f"{pak.name} has an unexpected layout.")
    table = info["enc_entries"]
    by_offset = {e["orig_off"]: e for e in info["entries"]}
    oodle = OodleCodec()
    pieces: List[_Piece] = []
    footer = info["footer"]
    # Five names of 32 bytes; an unused one takes Zlib when that isn't there yet.
    names = [bytes(footer[i : i + 32]).rstrip(b"\0").decode() for i in range(len(footer) - 160, len(footer), 32)]
    slot = names.index(oodle.method) if oodle.method in names else names.index("")

    def quiet(m: PakEntryMeta, old: bytes):
        new = silence.wem(old)
        if not new or not m.comp_method:
            return new and [new]
        return [oodle.compress(new[i : i + _BLOCK]) for i in range(0, len(new), _BLOCK)]

    def place_stored(m: PakEntryMeta, new: bytes, header: bytes) -> None:
        """An uncompressed song: same size, so only the hash in front of it changes."""
        if len(new) != m.uncomp_size or struct.unpack_from("<QQI", header, 8) != (len(new), len(new), 0):
            raise ValueError(f"{m.path} can't be replaced in place.")
        header = header[:28] + hashlib.sha1(new).digest() + header[48:]
        pieces.append(_Piece(m.offset, m.offset + len(header) + len(new), header + new))

    def place(m: PakEntryMeta, parts: List[bytes], header: bytes) -> None:
        e = by_offset[m.offset]
        if (
            len(parts) != len(m.blocks) or (e["flags"] >> 6) & 0xFFFF != len(parts)
            or e["flags"] & 0x3F != (_BLOCK >> 11 if len(parts) > 1 else 0) or (e["orig_csz"], e["orig_unc"]) != (m.comp_size, m.uncomp_size)
            or struct.unpack_from("<QQ", header, 8) != (m.comp_size, m.uncomp_size)
        ):
            raise ValueError(f"{m.path} can't be replaced in place.")
        body, sizes = b"".join(parts), [len(p) for p in parts]
        blocks, at = b"", len(header)
        for n in sizes:
            blocks += struct.pack("<QQ", at, at + n)
            at += n
        header = (
            header[:8] + struct.pack("<Q", len(body)) + header[16:24] + struct.pack("<I", slot + 1)
            + hashlib.sha1(body).digest() + header[48:52] + blocks + header[-5:]
        )
        end = m.offset + len(header) + m.comp_size
        if m.offset + len(header) + len(body) > end:
            raise ValueError(f"{m.path} would not get smaller.")
        pieces.append(_Piece(m.offset, end, header + body))
        struct.pack_into("<I", table, e["eoff"], e["flags"] & ~(0x3F << 23) | slot + 1 << 23)
        wide = "<I" if e["is_sz32"] else "<Q"
        struct.pack_into(wide, table, e["sz_pos"], len(body))
        if len(sizes) > 1:  # a single block has no list of its own
            struct.pack_into(f"<{len(sizes)}I", table, e["sz_pos"] + struct.calcsize(wide), *sizes)

    with PakReader(pak) as reader, open(pak, "rb") as f, ThreadPoolExecutor(gentle.workers(4)) as pool:
        for i in range(0, len(songs), 16):
            batch = songs[i : i + 16]
            if progress_cb:
                progress_cb(i, len(songs), pak.name)
            for m, parts in zip(batch, pool.map(quiet, batch, [reader.read_entry_data(m) for m in batch])):
                if not parts:
                    continue
                f.seek(m.offset)
                if m.comp_method:
                    place(m, parts, f.read(52 + len(m.blocks) * 16 + 5))
                else:
                    place_stored(m, parts[0], f.read(53))
    if not pieces:
        return 0

    index = info["idx_bytes"]
    index[info["enc_entries_pos"] : info["enc_entries_pos"] + len(table)] = table
    at = len(footer) - 160 + slot * 32
    footer[at : at + 32] = oodle.method.encode().ljust(32, b"\0")
    struct.pack_into("<20s", footer, info["magic_pos"] + 24, hashlib.sha1(index).digest())
    size = pak.stat().st_size
    pieces.append(_Piece(info["idx_off"], info["idx_off"] + len(index), bytes(index)))
    pieces.append(_Piece(size - _FOOTER, size, bytes(footer)))
    pieces.sort()

    backup = None
    if keep_backup:
        backup = game_dir / BACKUP_DIR / pak.relative_to(game_dir)
        backup = backup.with_name(f"{pak.name}.ranges")
        _remember(game_dir, pak.name, _tail_id(pak))
        _remember(game_dir, pak.name, hashlib.sha1(footer).hexdigest())
    sparse.overwrite(pak, [p[:2] for p in pieces], lambda i, _old: (pieces[i].data, b""), backup)
    return len(pieces) - 2


def _load_tables(game_dir: Path) -> Dict[str, List[str]]:
    try:
        return json.loads((game_dir / BACKUP_DIR / _TABLES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember_table(game_dir: Path, utoc: Path) -> None:
    """Note which version of a container the backup belongs to."""
    _remember(game_dir, utoc.stem, _sha1(utoc))


def _remember(game_dir: Path, name: str, version: str) -> None:
    known = _load_tables(game_dir)
    seen = known.setdefault(name, [])
    if version not in seen:
        seen.append(version)
    path = game_dir / BACKUP_DIR / _TABLES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(known), encoding="utf-8")


def _drop_stale_backups(game_dir: Path) -> int:
    """Remove container backups from before a game update; restoring them would break the game."""
    pdir = _paks_dir(game_dir)
    bdir = game_dir / BACKUP_DIR / pdir.relative_to(game_dir)
    stale = 0
    known = _load_tables(game_dir)
    for name, seen in list(known.items()):
        if name.endswith(".pak"):
            if (pdir / name).is_file() and _tail_id(pdir / name) in seen:
                continue
            for p in bdir.glob(f"{name}.ranges*"):
                p.unlink(missing_ok=True)
            del known[name]
            stale += 1
            continue
        utoc = pdir / f"{name}.utoc"
        if utoc.is_file() and _sha1(utoc) in seen:
            continue
        for p in [bdir / utoc.name, *bdir.glob(f"{name}.ucas.ranges*")]:
            p.unlink(missing_ok=True)
        del known[name]
        stale += 1
    if stale:
        (game_dir / BACKUP_DIR / _TABLES).write_text(json.dumps(known), encoding="utf-8")
    return stale


def _wants_texture(name: str) -> bool:
    return name.startswith(TEXTURE_DIRS)


def _texture_saving(containers: List[iostore.Container], dead: Dict[Path, Set[int]],
                    cap: int) -> tuple[int, int]:
    """Roughly what a size cap would free, judged by file sizes alone (reading them is slow)."""
    keep = cap * cap * 4 // 3  # a square texture at 1 byte per pixel, with its smaller sizes
    saved = 0.0
    count = 0
    for c in containers:
        # The table still lists separate picture data that an earlier run freed.
        used = sparse.allocated_ranges(c.ucas)
        starts = [s for s, _ in used]

        def on_disk(b: int) -> bool:
            middle = c.blocks[b][0] + c.blocks[b][1] // 2
            i = bisect.bisect_right(starts, middle) - 1
            return i >= 0 and middle < used[i][1]

        for job in iostore_textures.find(
            c, c.names(), _wants_texture, dead.get(c.ucas, set()), set()
        ):
            chunks = [job.chunk] + ([job.bulk] if job.bulk is not None else [])
            blocks = [c.blocks[b] for i in chunks for b in c.chunk_blocks(i) if on_disk(b)]
            size = sum(b[2] for b in blocks)
            if size > keep * 1.1:
                packed = sum(b[1] for b in blocks)
                saved += packed * (1 - keep / size)
                count += 1
    return int(saved), count


def _usm_dir(game_dir: Path) -> Path:
    return game_dir / "Polaris" / "Content" / "Movies" / "usm"


def _collect_usms(base: Path, subdirs: tuple[str, ...]) -> List[Path]:
    files: List[Path] = []
    for sub in subdirs:
        d = base / sub
        if d.is_dir():
            files.extend(
                p for p in d.rglob("*.usm") if p.is_file() and p.stat().st_size > 0
            )
    return files


def _stub_files(files: List[Path], game_dir: Path, keep_backup: bool) -> None:
    bdir = game_dir / BACKUP_DIR
    for p in files:
        if p.stat().st_size == 0:
            continue
        if keep_backup:
            dst = bdir / p.relative_to(game_dir)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                sparse.move_file(p, dst)
            else:
                p.unlink()
        else:
            p.unlink()
        p.write_bytes(b"")


class Tekken8Module(GameModule):
    id = "tekken8"
    name = "TEKKEN 8"
    app_id = "1778820"
    dir_hints = ("TEKKEN 8",)
    launch_options_note = ""
    uses_oodle = True

    def scan(self, game_dir: Path) -> ScanResult:
        opts: List[SlimOption] = []
        base = _usm_dir(game_dir)

        story = _collect_usms(base, STORY_DIRS)
        if story:
            opts.append(
                SlimOption(
                    "movies_story",
                    "Stub Story & YellowBook USM Movies",
                    "Replaces Story, StoryDLC, StoryChapterSelect, StoryTournament, YellowBook & BlackPen .usm files with 0-byte stubs",
                    True,
                    sum(p.stat().st_size for p in story),
                    len(story),
                )
            )

        episodes = _collect_usms(base, EPISODE_DIRS)
        if episodes:
            opts.append(
                SlimOption(
                    "movies_episodes",
                    "Stub Character Episode Ending Movies",
                    "Replaces Polaris/Content/Movies/usm/CharEpisode/*.usm with 0-byte stubs",
                    True,
                    sum(p.stat().st_size for p in episodes),
                    len(episodes),
                )
            )

        gallery = _collect_usms(base, GALLERY_DIRS)
        if gallery:
            opts.append(
                SlimOption(
                    "movies_gallery",
                    "Stub Gallery Digest & Arcade Quest Movies",
                    "Replaces Gallery (TK1-TK7 digests) & TAM (Arcade Quest) .usm files with 0-byte stubs",
                    True,
                    sum(p.stat().st_size for p in gallery),
                    len(gallery),
                )
            )

        containers = iostore.open_all(_paks_dir(game_dir))
        dead = iostore.replaced_chunks(containers)
        empty = old = 0
        for c in containers:
            empty += sparse.total(sparse.still_allocated(c.ucas, iostore.padding(c)))
            old += sparse.total(
                sparse.still_allocated(c.ucas, iostore.replaced(c, dead.get(c.ucas, set())))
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
        if old:
            opts.append(
                SlimOption(
                    "replaced",
                    "Free Data Replaced by Game Updates",
                    "Frees old copies in the base containers that the _P patch containers override",
                    True,
                    old,
                    sum(len(d) for d in dead.values()),
                )
            )

        for option, cap in TEXTURE_CAPS.items():
            saved, count = _texture_saving(containers, dead, cap)
            if saved > WORTH_TRIMMING and iostore_textures.available():
                opts.append(
                    SlimOption(
                        option,
                        f"Limit Fighter & Stage Textures to {cap} px",
                        "Removes the largest sizes of fighter, costume, stage and lobby textures; "
                        "they look softer up close. The size is an estimate",
                        False,
                        saved,
                        count,
                    )
                )

        songs = [m for found in _songs(game_dir).values() for m in found]
        if songs and iostore_textures.available():
            opts.append(
                SlimOption(
                    "music_off",
                    "Remove Music",
                    "Every song plays as silence, jukebox songs too; voices and effects stay",
                    False,
                    sum(m.comp_size for m in songs if m.comp_method),
                    len(songs),
                )
            )

        return ScanResult(
            dir_size_bytes(game_dir),
            opts,
            notes="UE5 IoStore + loose CRIWARE .usm movies. No kernel anti-cheat detected.",
        )

    def scan_inputs(self, game_dir: Path) -> List[Path]:
        return [game_dir / "Polaris" / "Content"]

    def _apply_containers(
        self, game_dir: Path, selected: Set[str], keep_backup: bool, progress_cb: ProgressCb
    ) -> bool:
        pdir = _paks_dir(game_dir)
        bdir = game_dir / BACKUP_DIR / pdir.relative_to(game_dir)
        containers = iostore.open_all(pdir)
        dead = iostore.replaced_chunks(containers)
        caps = [cap for o, cap in TEXTURE_CAPS.items() if o in selected]

        owners: Dict[bytes, int] = {}
        for c in containers:
            gone = dead.get(c.ucas, set())
            for i, x in enumerate(c.ids):
                if i not in gone:
                    owners[x] = owners.get(x, 0) + 1
        shared = {x for x, n in owners.items() if n > 1}

        did = False
        reports = steps.by_size(progress_cb, [c.ucas for c in containers])
        for c, (_, report) in zip(containers, reports):
            def say(at: int, of: int, msg: str = "", name: str = c.ucas.name, report: ProgressCb = report) -> None:
                if report:
                    # Finding the textures is a round of its own, but a far shorter one.
                    done = at / max(of, 1)
                    done = done * 0.1 if msg.startswith("Looking") else 0.1 + done * 0.9 if msg else 0.0
                    # A share and not a count, so the app doesn't show it as a number of files.
                    steps.worked(done)
                    report(0, 0, name)

            gone = dead.get(c.ucas, set())
            backup = bdir / f"{c.ucas.name}.ranges" if keep_backup else None
            say(0, 1)
            if "padding" in selected:
                todo = sparse.still_allocated(c.ucas, iostore.padding(c))
                did |= sparse.punch(c.ucas, iostore.only_zeros(c.ucas, todo), None) > 0
            if "replaced" in selected and gone:
                todo = sparse.still_allocated(c.ucas, iostore.replaced(c, gone))
                if todo:
                    if backup:
                        _remember_table(game_dir, c.utoc)
                    did |= sparse.punch(c.ucas, todo, backup) > 0
            if caps and "Oodle" in c.methods:
                jobs = iostore_textures.find(c, c.names(), _wants_texture, gone, shared)
                if not jobs:
                    continue
                if backup:
                    _remember_table(game_dir, c.utoc)
                    kept = bdir / c.utoc.name
                    if not kept.exists():
                        kept.parent.mkdir(parents=True, exist_ok=True)
                        kept.write_bytes(c.utoc.read_bytes())
                changed, _ = iostore_textures.shrink(
                    c, jobs, 99, min(caps), backup, say
                )
                if backup:
                    _remember_table(game_dir, c.utoc)
                did |= changed > 0
        return did

    def apply(
        self,
        game_dir: Path,
        selected_ids: Set[str],
        keep_backup: bool = True,
        progress_cb: ProgressCb = None,
    ) -> str:
        base = _usm_dir(game_dir)
        orig_total = dir_size_bytes(game_dir)
        did = False
        _drop_stale_backups(game_dir)

        todo = []
        if "movies_story" in selected_ids:
            todo.append(("movies_story", _collect_usms(base, STORY_DIRS)))
        if "movies_episodes" in selected_ids:
            todo.append(("movies_episodes", _collect_usms(base, EPISODE_DIRS)))
        if "movies_gallery" in selected_ids:
            todo.append(("movies_gallery", _collect_usms(base, GALLERY_DIRS)))

        for option, files in todo:
            if not files:
                continue
            steps.begin([option], progress_cb)
            _stub_files(files, game_dir, keep_backup)
            did = True

        if selected_ids & {"padding", "replaced", *TEXTURE_CAPS}:
            steps.begin(selected_ids & {"padding", "replaced", *TEXTURE_CAPS}, progress_cb)
            did |= self._apply_containers(game_dir, selected_ids, keep_backup, progress_cb)

        if "music_off" in selected_ids:
            steps.begin(["music_off"], progress_cb)
            for pak, songs in _songs(game_dir).items():
                did |= _silence_songs(pak, songs, game_dir, keep_backup, progress_cb) > 0

        if not did:
            return "Nothing selected."
        new_total = dir_size_bytes(game_dir)
        return (
            f"Tekken 8 slimmed: {orig_total / 1e9:.2f} GB -> "
            f"{new_total / 1e9:.2f} GB (saved {(orig_total - new_total) / 1e9:.2f} GB)"
        )

    def restore(self, game_dir: Path) -> str:
        bdir = game_dir / BACKUP_DIR
        if not bdir.is_dir():
            return "No Tekken 8 backup found."
        stale = _drop_stale_backups(game_dir)
        (bdir / _TABLES).unlink(missing_ok=True)
        restored = sparse.restore_tree(game_dir)
        note = f" Skipped {stale} archives that a game update has replaced." if stale else ""
        return f"Restored {restored} Tekken 8 files.{note}"
