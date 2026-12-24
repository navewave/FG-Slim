import struct
import unittest

from fg_slim.core import silence


def wem(codec, data, frame=4, extra=b""):
    fmt = struct.pack("<HHIIHHH", codec, 2, 48000, 192000, frame, 4 if codec == silence.PTADPCM else 16, len(extra)) + extra
    body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


class SilenceTest(unittest.TestCase):
    def test_pcm_is_zeroed_and_the_header_stays(self):
        song = wem(silence.PCM, b"\x12\x34" * 2000)
        out = silence.wem(song)
        self.assertEqual(len(out), len(song))
        self.assertEqual(out[:-4000], song[:-4000])
        self.assertFalse(any(out[-4000:]))

    def test_vorbis_packets_keep_their_lengths(self):
        packets = b"".join(struct.pack("<H", n) + b"\xff" * n for n in (30, 1, 200))
        extra = bytearray(48)
        struct.pack_into("<I", extra, 44 - 18, 10)  # audio starts 10 bytes into the data
        song = wem(silence.VORBIS, b"s" * 10 + packets, extra=bytes(extra))
        out = silence.wem(song)[-len(packets) - 10 :]
        self.assertEqual(out[:10], b"s" * 10)
        self.assertEqual(out[10:], b"".join(struct.pack("<H", n) + b"\x01" + bytes(n - 1) for n in (30, 1, 200)))

    def test_ogg_checksum(self):
        self.assertEqual(silence._ogg_crc(b"123456789"), 0x89A1897F)

    def test_unknown_sound_is_left_alone(self):
        self.assertIsNone(silence.wem(b"RIFF" + bytes(100)))
        self.assertIsNone(silence.ogg(b"not a song"))
        self.assertIsNone(silence.adx(b"not a song"))
        self.assertIsNone(silence.wave_bank(b"not a song" * 10))


if __name__ == "__main__":
    unittest.main()
