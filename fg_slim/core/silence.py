"""Songs that keep their format, length, timing and loop points, and make no sound.

Every function returns data of the same size, so a song can be replaced where it is. What is left
is so uniform that any compression, including Windows' own, reduces it to almost nothing.
"""

from __future__ import annotations

import os
import struct
import sys
import zlib
from pathlib import Path
from typing import NamedTuple, Optional

from fg_slim.core import compact, sparse
from fg_slim.core.steam import file_size_on_disk

PCM, ADPCM, VORBIS, PTADPCM = 0xFFFE, 2, 0xFFFF, 0x8311


class Wem(NamedTuple):
    codec: int
    channels: int
    data_at: int
    data_size: int
    packets_at: int  # Vorbis only: where the audio packets start, within the data
    frame: int  # bytes per block, all channels
    seconds: float


def parse_wem(head: bytes, size: int) -> Optional[Wem]:
    """A Wwise clip in one of the known formats, from its first bytes; None for anything else."""
    if head[:4] != b"RIFF" or head[8:16] != b"WAVEfmt " or len(head) < 64:
        return None
    fmt_size, codec, channels, _rate, per_second, frame, bits = struct.unpack_from("<IHHIIHH", head, 16)
    at = 20 + fmt_size
    while at + 8 <= len(head) and head[at : at + 4] != b"data":
        at += 8 + struct.unpack_from("<I", head, at + 4)[0]
    if at + 8 > len(head) or not channels or codec not in (PCM, ADPCM, VORBIS, PTADPCM):
        return None
    data_size = min(struct.unpack_from("<I", head, at + 4)[0], size - at - 8)
    if codec == PCM and bits != 16:
        return None
    if codec == PTADPCM and (frame % channels or frame // channels < 8):
        return None
    packets_at = struct.unpack_from("<I", head, 20 + 44)[0] if codec == VORBIS and fmt_size == 66 else 0
    if codec == VORBIS and not 0 < packets_at < data_size:
        return None
    return Wem(codec, channels, at + 8, data_size, packets_at, frame, data_size / max(1, per_second))


def wem(data: bytes) -> Optional[bytes]:
    song = parse_wem(data[:512], len(data))
    if song is None:
        return None
    pos, end = song.data_at + song.packets_at, song.data_at + song.data_size
    out = bytearray(data)
    if song.codec in (PCM, ADPCM):
        out[pos:end] = bytes(end - pos)
    elif song.codec == PTADPCM:
        # The game's own silence: no history, smallest step, and the code for "no change".
        quiet = b"\0" * 5 + b"\x88" * (song.frame // song.channels - 5)
        out[pos:end] = (quiet * ((end - pos) // len(quiet) + 1))[: end - pos]
    else:
        while pos + 2 <= end:
            (size,) = struct.unpack_from("<H", data, pos)
            if pos + 2 + size > end:
                return None  # not laid out as expected
            if size:
                # The lowest bit picks a short or long packet. The zeros after it say "no sound".
                out[pos + 2 : pos + 2 + size] = bytes([data[pos + 2] & 1]) + bytes(size - 1)
            pos += 2 + size
        if pos != end:
            return None
    return bytes(out)


_MIRROR = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def _ogg_crc(page: bytes) -> int:
    """Ogg's checksum is zlib's with every byte and the result mirrored, and no inversion."""
    crc = zlib.crc32(page.translate(_MIRROR), 0xFFFFFFFF) ^ 0xFFFFFFFF
    return int.from_bytes(crc.to_bytes(4, "little").translate(_MIRROR), "big")


def _vorbis_modes(setup: bytes) -> int:
    """How many modes a Vorbis setup header lists. They are the last thing in it, 41 bits each."""
    bits = int.from_bytes(setup, "little")
    end = bits.bit_length() - 1  # the framing bit is the last one set
    count = found = 0
    # Read backwards: mapping (8 bits), transform and window type (16 each, always 0), block flag.
    while end >= 41 * (count + 1) + 6:
        entry = bits >> (end - 41 * (count + 1)) & ((1 << 41) - 1)
        if entry >> 1 & 0xFFFFFFFF or entry >> 33 > 63:
            break
        count += 1
        if bits >> (end - 41 * count - 6) & 63 == count - 1:
            found = count
    return found


def ogg(data: bytes, start: int = 0) -> Optional[bytes]:
    """The Ogg Vorbis song that starts at `start`; whatever surrounds it is kept."""
    out = bytearray(data)
    pos, headers, modes, fresh = start, 0, 0, True
    packet = b""
    while data[pos : pos + 4] == b"OggS" and pos + 27 <= len(data):
        lacing = data[pos + 27 : pos + 27 + data[pos + 26]]
        at = body = pos + 27 + len(lacing)
        end = body + sum(lacing)
        if end > len(data):
            return None
        changed = False
        size = 0
        for i, n in enumerate(lacing):
            size += n
            whole = n < 255
            if not whole and i + 1 < len(lacing):
                continue
            if headers < 3:
                packet += data[at : at + size]
                if whole:
                    if packet[1:7] != b"vorbis" or packet[0] != (1, 3, 5)[headers]:
                        return None
                    if headers == 2 and not (modes := _vorbis_modes(packet)):
                        return None
                    headers += 1
                    packet = b""
            elif size:
                keep = b""
                if fresh:
                    # Packet type and mode, which sets the length. Zeros after that say "no
                    # sound" for every channel.
                    keep = bytes([data[at] & ((2 << (modes - 1).bit_length()) - 1)])
                out[at : at + size] = keep + bytes(size - len(keep))
                changed = True
            fresh = whole
            at += size
            size = 0
        if changed:
            out[pos + 22 : pos + 26] = bytes(4)
            struct.pack_into("<I", out, pos + 22, _ogg_crc(out[pos:end]))
        pos = end
    return bytes(out) if headers == 3 and not packet else None


def adx(data: bytes) -> Optional[bytes]:
    """Every CRI ADX clip in `data`; the headers with their loop points stay."""
    out, pos, found = bytearray(data), 0, False
    while (mark := data.find(b"(c)CRI", pos)) >= 0:
        pos = mark + 6
        # The mark ends the header, whose second word says where it is.
        for head in range(max(0, mark - 0x140), mark - 18):
            if data[head : head + 2] == b"\x80\0" and head + struct.unpack_from(">H", data, head + 2)[0] - 2 == mark:
                break
        else:
            return None
        kind, block, bits, channels, _rate, samples = struct.unpack_from(">BBBBII", data, head + 4)
        if kind not in (2, 3, 4) or bits != 4 or block != 18 or data[head + 19]:
            return None
        size = -(-samples // 32) * block * channels
        if pos + size > len(data):
            return None
        out[pos : pos + size] = bytes(size)
        pos += size
        found = True
    return bytes(out) if found else None


def wave_bank(data: bytes) -> Optional[bytes]:
    """An XACT wave bank whose clips are all 16-bit or MS-ADPCM, where zeros are silence."""
    if data[:4] != b"WBND":
        return None
    info, _, clips, _, _, _, _, _, wave, size = struct.unpack_from("<10I", data, 12)
    count, entry = struct.unpack_from("<I", data, info + 4)[0], struct.unpack_from("<I", data, info + 72)[0]
    if entry != 24 or wave + size > len(data):
        return None
    for i in range(count):
        fmt = struct.unpack_from("<I", data, clips + i * entry + 4)[0]
        if fmt & 3 != 2 and not (fmt & 3 == 0 and fmt >> 31):
            return None
    return data[:wave] + bytes(size) + data[wave + size :]


def zeros_supported() -> bool:
    """Whether songs that become zeros can be made small. On Linux the zeros are just freed."""
    return compact.supported() or sys.platform == "linux"


def is_done(path: Path) -> bool:
    """Whether a loose song takes up next to nothing, which only silent ones do."""
    if sys.platform == "win32":
        return compact.is_compressed(path)
    return file_size_on_disk(path) < path.stat().st_size // 2


def shrink_file(path: Path, new: Optional[bytes], backup: Optional[Path]) -> bool:
    """Put a silent version in place of a loose file, stored so that it takes up little space."""
    if new is None:
        return False
    tmp = path.with_name(path.name + ".fgtmp")
    try:
        tmp.write_bytes(new)
        if compact.supported():
            compact.compress(tmp)
        else:
            sparse.free_zeros(tmp)
        if backup is not None and not backup.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            sparse.move_file(path, backup)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return True
