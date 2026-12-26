"""Run with: python -m unittest discover tests"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fg_slim.core import history, scan_cache, sparse
from fg_slim.core.base import BACKUP_DIR, GameModule, PakBakMixin
from fg_slim.core.steam import InstalledApp


class Fake(GameModule):
    """Trims big.pak in place, and replaces the loose movie."""

    id, name, app_id = "fake", "Fake", "1"
    fail = False

    def scan(self, game_dir):
        raise NotImplementedError

    def apply(self, game_dir, selected_ids, keep_backup=True, progress_cb=None):
        bdir = game_dir / BACKUP_DIR
        if "pak" in selected_ids:
            sparse.overwrite(game_dir / "big.pak", [(0, 4)], lambda _i, _raw: (b"....", b""),
                             bdir / "big.pak.ranges" if keep_backup else None)
        if self.fail:
            raise RuntimeError("stopped")
        if "movie" in selected_ids and not (bdir / "movie.mp4").exists():
            (game_dir / "movie.mp4").replace(bdir / "movie.mp4")
            (game_dir / "movie.mp4").write_bytes(b"stub")
        return "done"

    def restore(self, game_dir):
        return f"Restored {sparse.restore_tree(game_dir)}"


class FakePak(PakBakMixin, Fake):
    def _pak_path(self, game_dir):
        return game_dir / "big.pak"

    def apply(self, game_dir, selected_ids, keep_backup=True, progress_cb=None):
        pak, bak = game_dir / "big.pak", game_dir / "big.pak.bak"
        data = pak.read_bytes()
        if keep_backup and not bak.exists():
            pak.replace(bak)
        pak.write_bytes(data[:6])
        return "done"

    def restore(self, game_dir):
        (game_dir / "big.pak.bak").replace(game_dir / "big.pak")
        return "Restored"


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "game"
        self.dir.mkdir()
        self.pak, self.movie = self.dir / "big.pak", self.dir / "movie.mp4"
        self.bak = self.dir / BACKUP_DIR
        self.build = "100"
        self.pak.write_bytes(b"ORIGINAL-1")
        self.movie.write_bytes(b"MOVIE-1")
        app = lambda: {"1": InstalledApp("1", "Fake", self.dir, 4, 0, self.build)}
        for target, name, value in (
            (scan_cache, "data_dir", lambda: Path(tmp.name) / "data"),
            (history, "scan_installed_apps", app),
        ):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.mod = Fake()

    def slim(self, *ids, mod=None, offered=("pak", "movie")):
        return history.slim(mod or self.mod, self.dir, set(ids), offered)

    def patch_pak(self, build="200"):
        """Steam writes a new file and swaps it in."""
        new = self.dir / "new"
        new.write_bytes(b"PATCHED--2")
        new.replace(self.pak)
        self.build = build

    def status(self):
        return history.status(self.mod, self.dir)

    def test_nothing_reported_without_an_update(self):
        self.assertFalse(self.status()["updated"])
        self.slim("pak", "movie")
        st = self.status()
        self.assertEqual((st["updated"], st["last_options"], st["outdated_backup_bytes"]), (False, ["movie", "pak"], 0))

    def test_undo_without_an_update_restores_everything(self):
        self.slim("pak", "movie")
        history.undo(self.mod, self.dir)
        self.assertEqual(self.pak.read_bytes(), b"ORIGINAL-1")
        self.assertEqual(self.movie.read_bytes(), b"MOVIE-1")
        self.assertEqual(self.status()["last_options"], [])

    def test_undo_after_an_update_leaves_the_patched_file_alone(self):
        self.slim("pak", "movie")
        self.patch_pak()
        st = self.status()
        self.assertTrue(st["updated"])
        self.assertEqual(st["outdated_backup_bytes"], (self.bak / "big.pak.ranges").stat().st_size)
        history.undo(self.mod, self.dir)
        self.assertEqual(self.pak.read_bytes(), b"PATCHED--2")
        self.assertEqual(self.movie.read_bytes(), b"MOVIE-1")  # untouched by the update

    def test_slim_again_makes_a_backup_of_the_new_version(self):
        self.slim("pak", "movie")
        self.patch_pak()
        self.slim("pak", offered=("pak",))
        st = self.status()
        self.assertFalse(st["updated"])
        self.assertEqual(st["last_options"], ["movie", "pak"])  # movie is still trimmed
        self.assertFalse((self.bak / "big.pak.ranges2").exists())
        history.undo(self.mod, self.dir)
        self.assertEqual(self.pak.read_bytes(), b"PATCHED--2")
        self.assertEqual(self.movie.read_bytes(), b"MOVIE-1")

    def test_a_failed_run_keeps_its_new_backup_and_the_reminder(self):
        self.slim("pak")
        self.patch_pak()
        self.mod.fail = True
        with self.assertRaises(RuntimeError):
            self.slim("pak")
        self.assertTrue(self.status()["updated"])
        self.assertEqual(self.status()["outdated_backup_bytes"], 0)
        self.mod.fail = False
        history.undo(self.mod, self.dir)
        self.assertEqual(self.pak.read_bytes(), b"PATCHED--2")

    def test_an_update_elsewhere_keeps_backups(self):
        self.slim("pak", "movie")
        self.build = "200"
        self.assertEqual(self.status()["outdated_backup_bytes"], 0)
        history.undo(self.mod, self.dir)
        self.assertEqual(self.pak.read_bytes(), b"ORIGINAL-1")

    def test_a_file_changed_without_an_update_keeps_its_backup(self):
        self.slim("pak")
        self.patch_pak(build="100")
        self.assertEqual(self.status()["outdated_backup_bytes"], 0)
        self.slim("movie")
        self.assertTrue((self.bak / "big.pak.ranges").exists())

    def test_undo_with_only_old_backups_changes_nothing(self):
        self.slim("pak")
        self.patch_pak()
        self.assertIn("already replaced", history.undo(self.mod, self.dir))
        self.assertEqual(self.pak.read_bytes(), b"PATCHED--2")
        self.assertFalse(self.mod.has_backup(self.dir))

    def test_older_trims_are_watched_from_the_first_look(self):
        self.mod.apply(self.dir, {"pak"})
        self.assertFalse(self.status()["updated"])
        self.patch_pak()
        self.assertTrue(self.status()["updated"])
        self.assertGreater(self.status()["outdated_backup_bytes"], 0)

    def test_empty_choice_only_clears_old_backups(self):
        self.slim("pak")
        self.patch_pak()
        self.assertEqual(self.slim(offered=()), history.NOTHING)
        self.assertEqual(self.pak.read_bytes(), b"PATCHED--2")
        st = self.status()
        self.assertEqual((st["updated"], st["last_options"], st["outdated_backup_bytes"]), (False, ["pak"], 0))

    def test_unknown_build_changes_nothing(self):
        self.slim("pak")
        self.patch_pak(build="")
        self.assertEqual(self.status()["outdated_backup_bytes"], 0)
        self.assertFalse(self.status()["updated"])

    def test_remembers_what_each_change_freed(self):
        run = lambda ids, sizes, was: history.slim(self.mod, self.dir, ids, sizes, True, None, was)
        run({"pak"}, {"pak": 5, "movie": 3}, 20)
        run({"movie"}, {"movie": 3}, 15)
        st = self.status()
        self.assertEqual((st["was_bytes"], st["removed"]), (20, {"movie": 3, "pak": 5}))
        self.assertGreater(st["trimmed_at"], 0)
        self.patch_pak()
        run({"pak"}, {"pak": 2}, 17)  # the update put back only a part
        st = self.status()
        self.assertEqual((st["was_bytes"], st["removed"]), (20, {"movie": 3, "pak": 5}))

    def test_an_older_record_never_claims_a_first_size(self):
        self.slim("pak")
        rec = scan_cache.read("trim_fake.json")
        del rec["was"], rec["removed"], rec["at"]
        scan_cache.save("trim_fake.json", rec)
        self.assertEqual(self.status()["was_bytes"], 0)
        history.slim(self.mod, self.dir, {"movie"}, {"movie": 3}, True, None, 12)
        self.assertEqual(self.status()["was_bytes"], 0)

    def test_pak_bak_games(self):
        mod = FakePak()
        self.slim("pak", mod=mod)
        self.patch_pak()
        self.slim("pak", mod=mod)
        history.undo(mod, self.dir)
        self.assertEqual(self.pak.read_bytes(), b"PATCHED--2")


if __name__ == "__main__":
    unittest.main()
