import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fg_slim.core import scan_cache, steam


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
