import unittest
from types import SimpleNamespace

from fg_slim.games.gbvsr import _borrowed, _classify, _framed_pictures, _shared_voices

ALL = {"story", "movies_cmd", "movies_story", "grand_bruise", "figure"}


class GrandBruiseTest(unittest.TestCase):
    def test_the_online_lobby_stays(self):
        for path in (
            "RED/Content/AvatarBattle/Maps/AvatarStage/Lobby_PL.umap",
            "RED/Content/AvatarBattle/Maps/AvatarStage/Mesh/Lobby_Asset/ac/BG_00_arcade.uasset",
            "RED/Content/AvatarBattle/Maps/CustomMatchLobby_PL.umap",
            "RED/Content/AvatarBattle/Avatar/Animations/Normal/LAVT_N330.uasset",
        ):
            self.assertEqual(_classify(path, ALL), "keep", path)
            self.assertEqual(_classify(path, {"lobbies"}), "omit", path)

    def test_party_game_stages_go(self):
        self.assertEqual(_classify("RED/Content/AvatarBattle/Maps/Battle/Skipping/Skipping_01_PL.umap", ALL), "omit")
        self.assertEqual(_classify("RED/Content/AvatarBattle/Maps/Battle/Skipping/Skipping_01_PL.umap", {"lobbies"}), "keep")


class FakeReader:
    def __init__(self, files):
        self.files = files

    def iter_entries(self):
        return [SimpleNamespace(path=p, offset=i, uncomp_size=len(d)) for i, (p, d) in enumerate(self.files.items())]

    def read_entry_data(self, m):
        return self.files[m.path]


class VoiceTest(unittest.TestCase):
    def test_announcers_stay(self):
        for lang in ("JPN", "ENG"):
            path = f"RED/Content/Audio/Narration/{lang}/Default/VS_01.uexp"
            self.assertEqual(_classify(path, {"voice_jpn", "voice_eng"}), "keep")
        self.assertEqual(_classify("RED/Content/Chara/AAG/Common/Audio/Voice/JPN/a.uexp", {"voice_jpn"}), "omit")

    def test_lines_the_other_language_needs_stay(self):
        navi = "RED/Content/Audio/PraiseNavi"
        reader = FakeReader({
            f"{navi}/ENG/PCR/Table.uasset": b"\0/Game/Audio/PraiseNavi/JPN/PCR/Line_Cue\0",
            f"{navi}/JPN/PCR/Table.uasset": b"",
            f"{navi}/JPN/PCR/Line_Cue.uasset": b"\0/Game/Audio/PraiseNavi/JPN/PCR/Line\0",
            f"{navi}/ENG/PCR/Line_Cue.uasset": b"",
            f"{navi}/JPN/PCR/Line.uasset": b"",
            f"{navi}/ENG/PCR/Line.uasset": b"",
            f"{navi}/JPN/PCR/Only.uasset": b"",
        })
        base = f"{navi}/JPN/PCR/".lower()
        self.assertEqual(_shared_voices(reader, "jpn"), {base + "line_cue", base + "line", base + "only"})


class StoryTest(unittest.TestCase):
    def test_characters_that_supers_call_in_stay(self):
        for path in ("BossChara/YGD/Costume01/Mesh/YGD_Body.uasset", "MobChara/SLS/Costume01/Mesh/SLS.uexp"):
            self.assertEqual(_classify("RED/Content/" + path, {"story", "grand_bruise", "figure"}), "keep")

    def test_files_that_fights_borrow_stay(self):
        reader = FakeReader({
            "RED/Content/Map/Battle/A/Mat/Cloud.uasset": b"\0/Game/Map/RPG/P/CloudMat\0",
            "RED/Content/Map/RPG/P/CloudMat.uasset": b"\0/Game/Map/RPG/P/Cloud\0",
            "RED/Content/Map/RPG/P/Cloud.uasset": b"",
            "RED/Content/Map/RPG/P/Tree.uasset": b"\0/Game/Map/RPG/P/Leaf\0",
            "RED/Content/Map/RPG/P/Leaf.uasset": b"",
        })
        base = "red/content/map/rpg/p/"
        self.assertEqual(_borrowed(reader, {"story"}), {base + "cloudmat", base + "cloud"})
        self.assertEqual(_borrowed(reader, {"music_off"}), set())


class MenuTest(unittest.TestCase):
    def test_stretched_frames_are_found(self):
        reader = FakeReader({
            "RED/Content/UI/A.uasset": b"ESlateBrushDrawType::Box\0/Game/UI/tex/Bar\0",
            "RED/Content/UI/B.uasset": b"/Game/UI/tex/Photo\0",
        })
        self.assertEqual(_framed_pictures(reader), {"red/content/ui/tex/bar"})


if __name__ == "__main__":
    unittest.main()
