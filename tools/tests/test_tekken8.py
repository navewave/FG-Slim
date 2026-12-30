import struct
import unittest
from types import SimpleNamespace

from fg_slim.games import tekken8


def item(kind, body):
    return struct.pack("<BI", kind, len(body)) + body


def source(clip):
    return struct.pack("<IBIIB", 0x40001, 2, clip, 0, 0)


class BankTest(unittest.TestCase):
    def test_tells_music_tracks_from_sounds(self):
        sound = item(2, struct.pack("<I", 1) + source(100) + b"rest")
        track = item(11, struct.pack("<IBI", 2, 0, 2) + source(200) + source(201) + b"rest")
        other = item(4, bytes(12))
        hirc = struct.pack("<I", 3) + sound + track + other
        bank = b"BKHD" + struct.pack("<I", 4) + bytes(4) + b"HIRC" + struct.pack("<I", len(hirc)) + hirc
        self.assertEqual(list(tekken8.bank_clips(bank)), [(False, 100), (True, 200), (True, 201)])

    def test_lobby_songs_go_by_the_name_of_their_bank(self):
        for name in ("Play_BGM_AQ_Customize", "Play_SE_Lobby01_AmbienceBgm", "Play_TK8_AQ_M01_SQEP_010"):
            self.assertTrue(tekken8._SONG_BANK.search(f"/{name}.bnk"), name)
        for name in ("Play_SE_AQ_OP_Cheer02", "Play_SE_Dynamic_Crowd", "Stop_BGM_AQ_Map"):
            self.assertFalse(tekken8._SONG_BANK.search(f"/{name}.bnk"), name)

    def test_uncompressed_and_short_songs_count_as_sound(self):
        def song(packet):
            fmt = struct.pack("<HHIIHH", 0xFFFF, 2, 48000, 16000, 0, 0) + bytes(28) + struct.pack("<I", 4) + bytes(18)
            data = bytes(4) + struct.pack("<H", len(packet)) + packet
            body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data
            return b"RIFF" + struct.pack("<I", len(body)) + body

        for method in (0, 1):
            for packet, loud in ((b"\x01" + b"\x55" * 40, True), (b"\x01" + bytes(40), False)):
                data = song(packet)
                reader = SimpleNamespace(read_entry_data=lambda _m, d=data: d)
                meta = SimpleNamespace(comp_method=method, uncomp_size=len(data), comp_size=len(data))
                self.assertEqual(tekken8._makes_sound(reader, meta), loud, (method, loud))


if __name__ == "__main__":
    unittest.main()
