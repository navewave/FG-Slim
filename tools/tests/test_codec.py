"""Reading what Oodle packed, without Oodle. The samples hold made-up data."""

import random
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fg_slim.core.iostore import Container
from fg_slim.core.pak_io import OodleCodec, PakReader, PakWriter, is_rewritten_entry


def words() -> bytes:
    r = random.Random(3)
    known = [bytes(r.randrange(97, 123) for _ in range(r.randrange(2, 9))) for _ in range(12)]
    return b" ".join(r.choice(known) for _ in range(600))[:600]


def records() -> bytes:
    r = random.Random(8)
    fields, step, out = r.randrange(2, 9), r.randrange(8, 60), bytearray(1500)
    for i in range(0, 1500, step):
        for j in range(fields):
            if i + j * 4 < 1500:
                out[i + j * 4] = (i // step * (j + 1) + r.randrange(2)) & 255
    return bytes(out)


WORDS = {
    "Kraken": (
        "8c060000f88800f672706d756568756500005d206769766e79206a6e716d736c72206e73686b7661207461716d786176"
        "796366206f656c64626769766e792074707573706972686777707274707573206d777a6e6d787a73626a796169707473"
        "72727372727372716a79616970742072000035dbdbd7dcdbd4d8dcd0dbd8ccdcd0cbe2dcdcd4f1e2d4d0f4e0d4dcf4e5"
        "d0d8e2e0f0dce0c8e0f9ccf8d8d4dcf0d8d8f8fcf0d8dce8808035091514190c141e0818160c11200b221a1008162314"
        "2410271c0c261f251a16171f2b0b2b18210828272920102c0b13232a30222516000007150b07050905021f5129c80591"
        "43656b40ff2d74a8fcd38168cbe7"
    ),
    "Mermaid": (
        "8c0a00012388012172706d756568756500006b206769766e79206a6e716d736c726e73686b7661207461716d78617679"
        "6366206f656c64626769766e792074707573706972686777707274707573206d777a6e6d787a73626a79616970747372"
        "727372727372737265746172706d75656875652073626a7961697074207200003d878f87428747873b48874138404830"
        "87454028483087215248483871523830785038487859304052484878584b78a07a984030586840387858784840503300"
        "0a002f002800410011002b006f0009003d00320010001d0080000e00a1004e00190022003000b2002b00ba001a00e800"
        "5a001000d8007700c9004a003100350074003a00170171018d000900ec0032017b00e20084010e002600b300f4004100"
        "1702a300d700000000"
    ),
    "Leviathan": (
        "8c0c0000e08800de72706d7565687565808035091514190c141e0818160c11200b221a100816230c122410271c261f25"
        "1a1610171f18282b252108272920102c0b13232a30222516000017150b07050905030005090905090a07010206080400"
        "0200200164004381a18082fa8c952d53d0860841120030a1bffc40c7e33b29448a08fc3ba12ba203146c501077c09bd9"
        "4d97db6a16a21ea2004ad3257fc68eb28309a57de6de9b536b992000d40023909b28a4b6061267bf8a7ea040060085b2"
        "830441019de47b735ec8320a1411183784ad1f51282001559543656b40ff2df4ff5c976acbe7"
    ),
}
# Its bit readers look past the end of the block.
RECORDS = (
    "8c0600007f80007d0100000000000000100234003508dfe1000e08600d20618100bfa950256b2bd7afdfd86b1108c142"
    "c2c48e090000004140e76f8b9726ace97ca50f36dedbb593e083100204001c02ffa08f6d02807c635042882e61916feb"
    "8c07938e86c0c3a37fbfd7000001071000bc000f00e130414084ad346f7b031b5b4cdf1080"
)


class CodecTest(unittest.TestCase):
    def setUp(self):
        self.codec = OodleCodec()
        self.assertTrue(self.codec.available, "tools/unkraken.dll is missing")

    def test_reads_each_format(self):
        for name, packed in WORDS.items():
            with self.subTest(name):
                self.assertEqual(self.codec.decompress(bytes.fromhex(packed), 600), words())

    def test_reads_a_block_whose_readers_look_past_its_end(self):
        self.assertEqual(self.codec.decompress(bytes.fromhex(RECORDS), 1500), records())

    def test_refuses_damaged_blocks(self):
        packed = bytes.fromhex(WORDS["Kraken"])
        for bad in (b"", packed[:40], b"\xff" * len(packed)):
            with self.assertRaises(RuntimeError):
                self.codec.decompress(bad, 600)

    def test_a_pak_reads_back_what_was_written(self):
        files = {
            "Game/small.uasset": words() * 5,
            "Game/large.uexp": words() * 400,
            "Game/noise.ubulk": random.Random(1).randbytes(70000),
        }
        with tempfile.TemporaryDirectory() as d:
            pak = Path(d) / "a.pak"
            writer = PakWriter(pak)
            for path, data in files.items():
                writer.write_new_entry(path, data)
            writer.finalize()
            with PakReader(pak) as reader:
                found = {m.path: m for m in reader.iter_entries()}
                self.assertEqual({p: reader.read_entry_data(m) for p, m in found.items()}, files)
        self.assertEqual([found[p].comp_method for p in files], [2, 2, 0])
        self.assertTrue(is_rewritten_entry(found["Game/small.uasset"]))


class MethodTest(unittest.TestCase):
    def test_a_method_is_added_once(self):
        table = bytearray(144) + b"Oodle".ljust(32, b"\0") + b"names"
        struct.pack_into("<I", table, 36, 1)
        box = SimpleNamespace(methods=["None", "Oodle"], names_end=176, method_len=32)
        self.assertEqual(Container.with_method(box, table, "Oodle"), 1)
        self.assertEqual(len(table), 181)
        self.assertEqual([Container.with_method(box, table, "Zlib") for _ in range(2)], [2, 2])
        self.assertEqual(struct.unpack_from("<I", table, 36), (2,))
        self.assertEqual(bytes(table[176:]), b"Zlib".ljust(32, b"\0") + b"names")


if __name__ == "__main__":
    unittest.main()
