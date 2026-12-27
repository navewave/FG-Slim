import errno
"""Safety copies kept in a place the player picked, on made-up games."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fg_slim.core import copies, scan_cache, sparse
from fg_slim.core.base import BACKUP_DIR, GameModule, PakBakMixin


class Loose(GameModule):
    id, name, app_id = "loose", "Loose", "1"

    def scan(self, game_dir):
        raise NotImplementedError

    def apply(self, game_dir, selected_ids, keep_backup=True, progress_cb=None):
        dst = game_dir / BACKUP_DIR / "data" / "movie.mp4"
        dst.parent.mkdir(parents=True, exist_ok=True)
        sparse.move_file(game_dir / "data" / "movie.mp4", dst)
        (game_dir / "data" / "movie.mp4").write_bytes(b"stub")
        return "done"

    def restore(self, game_dir):
        return f"Restored {sparse.restore_tree(game_dir)}"


class Pak(PakBakMixin, Loose):
    id = "pak"

    def _pak_path(self, game_dir):
        return game_dir / "data" / "big.pak"

    def apply(self, game_dir, selected_ids, keep_backup=True, progress_cb=None):
        pak, bak = self._pak_path(game_dir), self._bak_path(game_dir)
        bak.parent.mkdir(parents=True, exist_ok=True)
        sparse.move_file(pak, bak)
        pak.write_bytes(b"small")
        return "done"

    def restore(self, game_dir):
        sparse.move_file(self._bak_path(game_dir), self._pak_path(game_dir))
        return "Restored"


class CopiesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.game, self.place = root / "game", root / "place"
        (self.game / "data").mkdir(parents=True)
        self.place.mkdir()
        self.movie, self.pak = self.game / "data" / "movie.mp4", self.game / "data" / "big.pak"
        self.movie.write_bytes(b"MOVIE")
        self.pak.write_bytes(b"ORIGINAL")
        p = mock.patch.object(scan_cache, "data_dir", lambda: root / "settings")
        p.start()
        self.addCleanup(p.stop)
        self.store = self.place / copies.STORE

    def other_drive(self):
        """Makes moves in and out of the copy folder fail like they do between drives."""
        real = os.replace

        def replace(a, b):
            if (BACKUP_DIR in Path(a).parts) != (BACKUP_DIR in Path(b).parts):
                raise OSError(errno.EXDEV, "different drive", str(a), 17)
            real(a, b)

        p = mock.patch.object(sparse.os, "replace", replace)
        p.start()
        self.addCleanup(p.stop)

    def round_trip(self, mod, live, original):
        copies.prepare(mod, self.game)
        mod.apply(self.game, set())
        kept = self.store / mod.id / "data" / live.name
        self.assertEqual(kept.read_bytes(), original)
        self.assertEqual(sum(p.stat().st_size for p in mod.backup_files(self.game)), len(original))
        self.assertNotEqual(live.read_bytes(), original)
        mod.restore(self.game)
        copies.remove_empty(self.game)
        self.assertEqual(live.read_bytes(), original)
        self.assertFalse(os.path.lexists(self.game / BACKUP_DIR))
        self.assertEqual(list(self.place.iterdir()), [])

    def test_default_stays_inside_the_game(self):
        copies.prepare(Loose(), self.game)
        Loose().apply(self.game, set())
        self.assertFalse(copies.is_linked(self.game))
        self.assertEqual((self.game / BACKUP_DIR / "data" / "movie.mp4").read_bytes(), b"MOVIE")

    def test_round_trip(self):
        copies.set_folder(self.place)
        self.round_trip(Loose(), self.movie, b"MOVIE")
        self.round_trip(Pak(), self.pak, b"ORIGINAL")

    def test_restoring_reports_every_byte(self):
        self.pak.write_bytes(b"x" * 9_000_000)
        for other in (False, True):
            if other:
                self.other_drive()
            copies.set_folder(self.place)
            copies.prepare(Loose(), self.game)
            Loose().apply(self.game, set())
            steps = []
            with sparse.watched(len(b"MOVIE"), lambda *s: steps.append(s)):
                Loose().restore(self.game)
            copies.remove_empty(self.game)
            self.assertEqual(steps[-1][:2], (5, 5))
            self.assertIn("movie.mp4", steps[-1][2])
            self.assertEqual(self.movie.read_bytes(), b"MOVIE")

    def test_round_trip_on_another_drive(self):
        self.other_drive()
        copies.set_folder(self.place)
        self.round_trip(Loose(), self.movie, b"MOVIE")
        self.round_trip(Pak(), self.pak, b"ORIGINAL")

    def test_a_failed_copy_leaves_the_original(self):
        self.other_drive()
        copies.set_folder(self.place)
        copies.prepare(Loose(), self.game)
        with mock.patch.object(sparse.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                Loose().apply(self.game, set())
        self.assertEqual(self.movie.read_bytes(), b"MOVIE")

    def test_deleting_a_copy_only_touches_that_game(self):
        copies.set_folder(self.place)
        (self.store / "other").mkdir(parents=True)
        (self.store / "other" / "keep").write_bytes(b"x")
        copies.prepare(Loose(), self.game)
        Loose().apply(self.game, set())
        Loose().delete_backup(self.game)
        self.assertEqual(self.movie.read_bytes(), b"stub")
        self.assertFalse(os.path.lexists(self.game / BACKUP_DIR))
        self.assertEqual([p.name for p in self.store.iterdir()], ["other"])
        self.assertTrue((self.store / "other" / "keep").is_file())

    def test_existing_copies_stay_where_they_are(self):
        Loose().apply(self.game, set())
        copies.set_folder(self.place)
        copies.prepare(Loose(), self.game)
        self.assertFalse(copies.is_linked(self.game))
        self.assertEqual((self.game / BACKUP_DIR / "data" / "movie.mp4").read_bytes(), b"MOVIE")

    def test_changing_the_place_keeps_a_linked_copy_working(self):
        copies.set_folder(self.place)
        copies.prepare(Loose(), self.game)
        Loose().apply(self.game, set())
        copies.set_folder(None)
        self.assertIsNone(copies.folder())
        copies.prepare(Loose(), self.game)
        Loose().restore(self.game)
        self.assertEqual(self.movie.read_bytes(), b"MOVIE")

    def test_another_games_files_are_never_mixed_in(self):
        copies.set_folder(self.place)
        (self.store / "loose").mkdir(parents=True)
        (self.store / "loose" / "old").write_bytes(b"old")
        copies.prepare(Loose(), self.game)
        Loose().apply(self.game, set())
        self.assertTrue((self.store / "loose-2" / "data" / "movie.mp4").is_file())

    def test_a_missing_drive_stops_everything(self):
        copies.set_folder(self.place)
        copies.prepare(Loose(), self.game)
        Loose().apply(self.game, set())
        shutil.move(self.place, self.place.with_name("unplugged"))
        with self.assertRaisesRegex(RuntimeError, "Connect that drive"):
            copies.prepare(Loose(), self.game)
        with self.assertRaisesRegex(RuntimeError, "Connect that drive"):
            copies.require_reachable(self.game)
        copies.remove_empty(self.game)
        self.assertTrue(os.path.lexists(self.game / BACKUP_DIR))

    def test_unusable_places_are_refused(self):
        steam = self.place / "steamapps"
        steam.mkdir()
        for bad in (self.place / "missing", steam):
            with self.assertRaises(RuntimeError):
                copies.set_folder(bad)
        self.assertIsNone(copies.folder())


if __name__ == "__main__":
    unittest.main()
