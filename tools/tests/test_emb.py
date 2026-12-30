import struct
import unittest

from fg_slim.core import bcscale, emb


def dds(size, kind=b"DXT5", mips=1):
    block = 8 if kind == b"DXT1" else 16
    head = bytearray(128)
    head[:4] = b"DDS "
    struct.pack_into("<6I", head, 4, 124, 0x1007, size, size, 0, 0)
    struct.pack_into("<I", head, 28, mips)
    head[84:88] = kind
    return bytes(head) + b"".join(bytes([i + 1]) * (max(1, (size >> i) // 4) ** 2 * block) for i in range(mips))


def container(files):
    head = bytearray(b"#EMB" + bytes(28))
    struct.pack_into("<I", head, 12, len(files))
    struct.pack_into("<I", head, 24, 32)
    out = head + bytes(8 * len(files))
    out += bytes(-len(out) % 64)
    for i, f in enumerate(files):
        out += bytes(-len(out) % 64)
        struct.pack_into("<II", out, 32 + 8 * i, len(out) - (32 + 8 * i), len(f))
        out += f
    return bytes(out)


class EmbTest(unittest.TestCase):
    def read(self, data):
        return [data[a : a + n] for a, n in emb._files(data)[1]]

    def test_drops_the_largest_size_and_keeps_small_pictures(self):
        big, small = dds(1024, b"DXT5", 3), dds(256, b"DXT1", 2)
        new = self.read(emb.halve(container([big, small, big])))
        self.assertEqual(new[1], small)
        self.assertEqual(new[0], new[2])
        self.assertEqual(struct.unpack_from("<II", new[0], 12), (512, 512))
        self.assertEqual(struct.unpack_from("<I", new[0], 28)[0], 2)
        self.assertEqual(new[0][128:], big[128 + 1024 * 1024 :])

    @unittest.skipUnless(bcscale.available(), "needs numpy")
    def test_reencodes_a_picture_stored_in_one_size(self):
        new = self.read(emb.halve(container([dds(1024)])))[0]
        self.assertEqual(len(new), 128 + 512 * 512)

    def test_never_halves_twice(self):
        once = emb.halve(container([dds(2048, b"DXT5", 2)]))
        self.assertIsNone(emb.halve(once))

    def test_other_files_are_left_alone(self):
        self.assertIsNone(emb.halve(b"something else" * 10))
        self.assertIsNone(emb.halve(container([dds(512)])))


if __name__ == "__main__":
    unittest.main()
