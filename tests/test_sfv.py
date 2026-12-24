"""Street Fighter V archives, textures and materials, on small made-up files."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fg_slim.core import bcscale, ue48_assets
from fg_slim.core.movie_ops import get_sfv_wmv_bytes
from fg_slim.core.ue4_pak import MAGIC, Pak
from fg_slim.games.sfv import SFV_AES_KEY, SFVModule

TAG = b"\xC1\x83\x2A\x9E"
CONTENT = "StreetFighterV/Content/"


def fstring(s):
    return struct.pack("<i", len(s) + 1) + s.encode() + b"\0"


def package(names, export, bulk=b""):
    """A cooked file with one export; `export` is given its position in the file."""
    names_raw = b"".join(map(fstring, names))
    size = len(export(0))

    def build(names_at, exports_at, start):
        head = TAG + struct.pack("<i", -5) + bytes(16) + struct.pack("<i", start) + fstring("None")
        head += struct.pack("<5i", 0, len(names), names_at, 1, exports_at) + bytes(24 + 16)
        head += struct.pack("<3i", 1, 1, len(names)) + bytes(10) + fstring("")
        head += struct.pack("<6iq", 0, 0, 0, 0, 0, 0, start + size)
        return head

    names_at = len(build(0, 0, 0))
    exports_at = names_at + len(names_raw)
    start = exports_at + 32
    head = build(names_at, exports_at, start) + names_raw
    return head + bytes(24) + struct.pack("<ii", size, start) + export(start) + bulk + TAG


def texture(sizes, fmt="PF_DXT1"):
    pixels = [bytes([i + 1]) * (n * n // 2) for i, n in enumerate(sizes)]

    def export(start):
        front = bytes(8)
        fields = struct.pack("<3i", sizes[0], sizes[0], 1) + fstring(fmt) + struct.pack("<ii", 0, len(sizes))
        mips, at = b"", 0
        for n, p in zip(sizes, pixels):
            mips += struct.pack("<4iq2i", 1, 1, len(p), len(p), at, n, n)
            at += len(p)
        skip = start + len(front) + 4 + len(fields) + len(mips)
        return front + struct.pack("<i", skip) + fields + mips + bytes(12)

    return package(["None", "Texture2D", fmt], export, b"".join(pixels))


def material(sets=(3, 2)):
    def shaders(level):
        name = ue48_assets.SM5 if level == 3 else ue48_assets.SM4
        return struct.pack("<3i", 1, 1, 0) + b"G" * 16 + struct.pack("<ii", 1, level) + name + bytes(150_000)

    body = bytes(8) + struct.pack("<i", len(sets)) + b"".join(map(shaders, sets))
    return package(["None", "Material"], lambda _start: body)


def write_pak(path, files):
    """An archive as the game ships them, made by adding files to an empty one."""
    import hashlib

    index = struct.pack("<i", 1) + b"\0" + struct.pack("<i", 0)
    path.write_bytes(index + struct.pack("<IIQQ", MAGIC, 3, 0, len(index)) + hashlib.sha1(index).digest())
    pak = Pak(path, SFV_AES_KEY)
    offset, body, entries = 0, b"", []
    for name, data in files.items():
        e, stored = pak._pack(name, data, True)
        e = pak._moved(e, offset)
        body += pak._record(e, 0) + stored
        entries.append(e)
        offset = len(body)
    mount = "../../../"
    index = struct.pack("<i", len(mount) + 1) + mount.encode() + b"\0" + struct.pack("<i", len(entries))
    index += b"".join(fstring(e.path) + pak._record(e, e.off) for e in entries)
    footer = struct.pack("<IIQQ", MAGIC, 3, len(body), len(index)) + hashlib.sha1(index).digest()
    path.write_bytes(body + index + footer)


class AssetTest(unittest.TestCase):
    def test_drops_the_largest_sizes(self):
        small = ue48_assets.limit_texture(texture([1024, 512, 256]), 512)
        t = ue48_assets.parse_texture(small)
        self.assertEqual([m.width for m in t.mips], [512, 256])
        self.assertEqual((t.stripped, t.mips[0].offset), (1, 0))
        self.assertEqual(small[t.package.bulk_start], 2)  # the second size's pixels come first
        self.assertIsNone(ue48_assets.limit_texture(small, 512))

    @unittest.skipUnless(bcscale.available(), "needs numpy")
    def test_resamples_a_texture_with_one_size(self):
        t = ue48_assets.parse_texture(ue48_assets.limit_texture(texture([1024]), 256))
        self.assertEqual((t.mips[0].width, t.mips[0].size, t.stripped), (256, 256 * 128, 2))

    def test_removes_directx_10_in_either_order(self):
        for sets in ((3, 2), (2, 3)):
            full = material(sets)
            self.assertTrue(ue48_assets.may_have_dx10(full[:65536]))
            self.assertEqual(ue48_assets.strip_dx10(full), material((3,)))
        self.assertFalse(ue48_assets.may_have_dx10(material((3,))[:65536]))

    def test_leaves_unknown_layouts_alone(self):
        with self.assertRaises(ValueError):
            ue48_assets.limit_texture(texture([1024, 512]) + b"more", 512)
        with self.assertRaises(ValueError):
            ue48_assets.parse_texture(b"nonsense")


class ModuleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.pak = self.dir / CONTENT / "Paks" / "pakchunk0-WindowsNoEditor.pak"
        self.movie = self.dir / CONTENT / "Movies" / "OpeningTrPC.wmv"
        for p in (self.pak, self.movie):
            p.parent.mkdir(parents=True)
        self.movie.write_bytes(bytes(50_000))
        skins = f"{CONTENT}Chara/RYU/SkelMesh/"
        self.files = {
            f"{skins}01/Texture/RYU_01_Color.uasset": texture([2048, 1024, 512]),
            f"{skins}02/Texture/RYU_02_Color.uasset": texture([2048, 1024, 512]),
            f"{skins}01/Material/RYU.uasset": material(),
            f"{CONTENT}Stage/KZK/Textures/Wall.uasset": texture([1024, 512]),
            f"{CONTENT}Stage/TRN/Textures/Wall.uasset": texture([1024, 512]),
            f"{CONTENT}GameMode/Gallery/Illust/One.uasset": b"art" * 100,
            f"{CONTENT}Sound/BGM/BGM_Ryu.uasset": b"music" * 100,
            f"{CONTENT}Sound/BGM/DA_BGM.uasset": b"list" * 100,
        }
        write_pak(self.pak, self.files)
        self.mod = SFVModule()

    def contents(self):
        pak = Pak(self.pak, SFV_AES_KEY)
        with open(self.pak, "rb") as f:
            return {e.path.rsplit("/Content/", 1)[1]: pak.read(f, e) for e in pak.entries}

    def test_offers_everything_that_is_there(self):
        offered = {o.id for o in self.mod.scan(self.dir).options}
        self.assertEqual(offered, {
            "movies", "gallery", "shaders", "mipdrop_stages", "mipdrop_chara", "mipdrop_chara_512",
            "music_off", "alt_costumes", "other_stages",
        })

    def test_recommended_keeps_costumes_stages_and_music(self):
        before = self.pak.read_bytes()
        picked = {o.id for o in self.mod.scan(self.dir).options if o.default}
        self.mod.apply(self.dir, picked)
        now = self.contents()
        gone = {n.rsplit("/Content/", 1)[1] for n in self.files} - now.keys()
        self.assertEqual(gone, {"GameMode/Gallery/Illust/One.uasset"})
        self.assertEqual(now["Chara/RYU/SkelMesh/01/Material/RYU.uasset"], material((3,)))
        self.assertEqual(ue48_assets.parse_texture(now["Stage/KZK/Textures/Wall.uasset"]).largest, 512)
        self.assertEqual(ue48_assets.parse_texture(now["Chara/RYU/SkelMesh/01/Texture/RYU_01_Color.uasset"]).largest, 2048)
        self.assertEqual(self.movie.read_bytes(), get_sfv_wmv_bytes())
        self.assertFalse(picked & {o.id for o in self.mod.scan(self.dir).options})

        # A later trim must not replace the backup of the original.
        self.mod.apply(self.dir, {"mipdrop_chara"})
        self.mod.restore(self.dir)
        self.assertEqual(self.pak.read_bytes(), before)
        self.assertEqual(self.movie.read_bytes(), bytes(50_000))

    def test_optional_removals(self):
        self.mod.apply(self.dir, {"alt_costumes", "other_stages", "music_off"}, keep_backup=False)
        now = self.contents()
        self.assertEqual(now.keys(), {
            "Chara/RYU/SkelMesh/01/Texture/RYU_01_Color.uasset",
            "Chara/RYU/SkelMesh/01/Material/RYU.uasset",
            "Stage/TRN/Textures/Wall.uasset",
            "GameMode/Gallery/Illust/One.uasset",
            "Sound/BGM/DA_BGM.uasset",
        })
        self.assertFalse(self.mod.has_backup(self.dir))


if __name__ == "__main__":
    unittest.main()
