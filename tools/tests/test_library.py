import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fg_slim.core import scan_cache, steam


class LaunchOptionTest(unittest.TestCase):
    FLAG = "-fileopenlog"

    def patched(self, inside):
        text = '"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n' + inside + "}\n}\n}\n}\n"
        return steam._parse_apps_section_and_patch_vdf(text, "5", self.FLAG)

    def test_only_the_whole_option_counts(self):
        for inside in ("", '"apps"\n{\n}\n', '"apps"\n{\n"5"\n{\n"LaunchOptions"\t\t"-filelog"\n}\n}\n'):
            text, changed = self.patched(inside)
            self.assertTrue(changed, inside)
            self.assertIn(self.FLAG, text)
            self.assertEqual(text.count("{"), text.count("}"))
            self.assertEqual(steam._parse_apps_section_and_patch_vdf(text, "5", self.FLAG), (text, False))

    def test_a_file_without_a_place_for_it_is_not_done(self):
        text = '"Other"\n{\n}\n'
        self.assertEqual(steam._parse_apps_section_and_patch_vdf(text, "5", self.FLAG), (text, None))

    def test_an_option_before_the_game_doesnt_count(self):
        head = '"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n"apps"\n{\n"5"\n{\n"LaunchOptions"\t\t"'
        tail = '"\n}\n}\n}\n}\n}\n}\n'
        for old, new in ((f"{self.FLAG} %command%", f"{self.FLAG} %command% {self.FLAG}"), (f"A=1 %command% {self.FLAG}", None)):
            text, changed = steam._parse_apps_section_and_patch_vdf(head + old + tail, "5", self.FLAG)
            self.assertEqual((text, changed), (head + (new or old) + tail, new is not None))


class LibraryFolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.lib = self.root / "Steam" / "steamapps"
        (self.lib / "common" / "Game").mkdir(parents=True)
        for target, value in (
            ("fg_slim.core.scan_cache.data_dir", lambda: self.root / "data"),
            ("fg_slim.core.steam.get_steam_libraries", steam.added_libraries),
        ):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_any_folder_of_a_library_will_do(self):
        for picked in (self.lib.parent, self.lib, self.lib / "common", self.lib / "common" / "Game"):
            steam.add_library(picked)
            self.assertEqual(steam.added_libraries(), [self.lib])
            steam.remove_library(self.lib)
            self.assertEqual(steam.added_libraries(), [])

    def test_other_settings_stay(self):
        scan_cache.save("settings.json", {"copy_folder": "X:\\Copies", "keep_copy": True})
        steam.add_library(self.lib)
        saved = scan_cache.read("settings.json")
        self.assertEqual((saved["copy_folder"], saved["keep_copy"]), ("X:\\Copies", True))

    def test_refuses_other_folders_and_repeats(self):
        with self.assertRaises(RuntimeError):
            steam.add_library(self.root)
        steam.add_library(self.lib)
        with self.assertRaises(RuntimeError):
            steam.add_library(self.lib.parent)


if __name__ == "__main__":
    unittest.main()
