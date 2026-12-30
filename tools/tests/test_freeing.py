import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fg_slim.core import silence, sparse, steam

MB = 1024 * 1024


class FreeingTest(unittest.TestCase):
    """Freeing parts of files works the same on Windows and Linux."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name) / "game"
        self.game.mkdir()
        self.pak = self.game / "big.pak"
        self.data = os.urandom(4 * MB)
        self.pak.write_bytes(self.data)
        self.backup = self.game / sparse.BACKUP_DIR / "big.pak.ranges"

    def test_freed_parts_take_no_space_and_come_back(self):
        parts = [(MB, 2 * MB), (3 * MB, 3 * MB + 65536)]
        self.assertEqual(sparse.still_allocated(self.pak, parts), parts)
        self.assertEqual(sparse.punch(self.pak, parts, self.backup), MB + 65536)
        self.assertEqual(sparse.still_allocated(self.pak, parts), [])
        self.assertEqual(sparse.punch(self.pak, parts, self.backup), 0)
        self.assertEqual(self.pak.stat().st_size, 4 * MB)
        self.assertLessEqual(steam.file_size_on_disk(self.pak), 3 * MB - 65536 + 8192)
        with open(self.pak, "rb") as f:
            f.seek(MB - 10)
            self.assertEqual(f.read(20), self.data[MB - 10 : MB] + bytes(10))
        sparse.restore_tree(self.game)
        self.assertEqual(self.pak.read_bytes(), self.data)

    def test_a_smaller_part_in_place(self):
        parts = [(100, MB + 7), (2 * MB, 3 * MB)]
        made = sparse.overwrite(
            self.pak, parts, lambda i, old: (b"head", b"tail") if i == 0 else None, self.backup
        )
        now = self.pak.read_bytes()
        self.assertEqual(made, 1)
        self.assertEqual(now[:104], self.data[:100] + b"head")
        self.assertEqual(now[104 : MB + 3], bytes(MB + 3 - 104))
        self.assertEqual(now[MB + 3 :], b"tail" + self.data[MB + 7 :])
        sparse.restore_tree(self.game)
        self.assertEqual(self.pak.read_bytes(), self.data)

    def test_only_zeros_are_freed(self):
        song = self.data[:5000] + bytes(2 * MB) + self.data[:MB] + bytes(100_000)
        self.pak.write_bytes(song)
        sparse.free_zeros(self.pak)
        self.assertEqual(self.pak.read_bytes(), song)
        self.assertLess(steam.file_size_on_disk(self.pak), MB + 300_000)
        self.pak.write_bytes(song)
        sparse.free_zeros(self.pak, [(5000 + MB, 5000 + 2 * MB)])
        self.assertEqual(self.pak.read_bytes(), song)
        self.assertGreater(steam.file_size_on_disk(self.pak), 2 * MB - 100_000)

    def test_silent_songs_are_recognized(self):
        self.assertFalse(silence.is_done(self.pak))
        kept = self.game / sparse.BACKUP_DIR / "big.pak"
        self.assertTrue(silence.shrink_file(self.pak, self.data[:4096] + bytes(4 * MB - 4096), kept))
        self.assertTrue(silence.is_done(self.pak))
        self.assertLess(steam.file_size_on_disk(self.pak), MB)
        self.assertEqual(kept.read_bytes(), self.data)


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class LinuxSteamTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        for target in ("fg_slim.core.steam.Path.home",):
            p = mock.patch(target, lambda: self.home)
            p.start()
            self.addCleanup(p.stop)
        self.steam = self.home / ".local/share/Steam"
        self.card = self.home / "card"
        for lib in (self.steam, self.card):
            (lib / "steamapps/common").mkdir(parents=True)
        (self.home / ".steam").mkdir()
        (self.home / ".steam/steam").symlink_to(self.steam)
        (self.home / ".steam/root").symlink_to(self.steam)
        (self.steam / "steamapps/libraryfolders.vdf").write_text(
            f'"0" {{ "path" "{self.home}/.steam/steam" }} "1" {{ "path" "{self.card}" }}'
        )
        p = mock.patch("fg_slim.core.scan_cache.data_dir", lambda: self.home / "data")
        p.start()
        self.addCleanup(p.stop)

    def test_every_library_counts_once(self):
        self.assertEqual(steam.get_steam_libraries(), [self.steam / "steamapps", self.card / "steamapps"])

    def test_an_open_game_is_left_alone(self):
        game = self.card / "steamapps/common/Game"
        game.mkdir()
        (game / "a.pak").write_bytes(b"x")
        steam.require_closed(game)
        code = "import sys; f = open(sys.argv[1]); print(1, flush=True); input()"
        running = subprocess.Popen([sys.executable, "-c", code, str(game / "a.pak")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        running.stdout.readline()
        with self.assertRaisesRegex(RuntimeError, "open"):
            steam.require_closed(game)
        running.communicate(b"\n")
        steam.require_closed(game)

    def test_launch_options_need_steam_closed(self):
        config = self.steam / "userdata/1/config/localconfig.vdf"
        config.parent.mkdir(parents=True)
        config.write_text('"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n"apps"\n{\n}\n}\n}\n}\n}\n')
        with mock.patch("fg_slim.core.steam._is_steam_running", return_value=True), \
                mock.patch.dict(os.environ, {"SteamGameId": "1"}), self.assertRaisesRegex(RuntimeError, "Desktop"):
            steam.apply_steam_launch_options([("5", "-x")])
        with mock.patch("fg_slim.core.steam._is_steam_running", return_value=False):
            steam.apply_steam_launch_options([("5", "-x"), ("6", "-y")])
        self.assertTrue(steam.has_steam_launch_option("5", "-x"))
        self.assertTrue(steam.has_steam_launch_option("6", "-y"))
        self.assertFalse(steam.has_steam_launch_option("6", "-x"))

    def test_steam_only_restarts_the_first_time(self):
        config = self.steam / "userdata/1/config/localconfig.vdf"
        config.parent.mkdir(parents=True)
        config.write_text('"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n"apps"\n{\n"5"\n'
                          '{\n"LaunchOptions" "-x"\n}\n}\n}\n}\n}\n}\n')
        # There already, but not by FG-Slim, so Steam may just not have saved a change yet.
        self.assertTrue(steam.has_steam_launch_option("5", "-x"))
        self.assertFalse(steam.launch_option_after_trim("5", "-x"))
        self.assertFalse(steam.has_steam_launch_option("5", "-x"))
        with mock.patch("fg_slim.core.steam._is_steam_running", return_value=False):
            steam.apply_steam_launch_options([("5", "-x")])
        self.assertTrue(steam.has_steam_launch_option("5", "-x"))
        self.assertTrue(steam.launch_option_after_trim("5", "-x"))
        # Taken out by hand later.
        config.write_text(config.read_text().replace("-x", ""))
        self.assertFalse(steam.launch_option_after_trim("5", "-x"))

    def test_steam_stays_open_while_a_game_runs(self):
        config = self.steam / "userdata/1/config/localconfig.vdf"
        config.parent.mkdir(parents=True)
        config.write_text('"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n}\n}\n}\n}\n')
        with mock.patch("fg_slim.core.steam._is_steam_running", return_value=True), \
                mock.patch("fg_slim.core.steam._opened_from_steam", return_value=False), \
                mock.patch("fg_slim.core.steam._game_running", return_value=True), \
                mock.patch("fg_slim.core.steam._start_steam") as start, \
                self.assertRaisesRegex(RuntimeError, "running"):
            steam.apply_steam_launch_options([("5", "-x")])
        start.assert_not_called()

    def test_steam_restarts_even_if_the_option_seems_set(self):
        """Steam may not have written down yet that the player removed it."""
        config = self.steam / "userdata/1/config/localconfig.vdf"
        config.parent.mkdir(parents=True)
        config.write_text('"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n}\n}\n}\n}\n')
        without = config.read_text()
        with mock.patch("fg_slim.core.steam._is_steam_running", return_value=False):
            steam.apply_steam_launch_options([("5", "-x")])
        self.assertTrue(steam.has_steam_launch_option("5", "-x"))
        calls = []

        def start(*args):
            calls.append(args)
            if args:
                config.write_text(without)  # it does when it closes

        with mock.patch("fg_slim.core.steam._is_steam_running", side_effect=lambda: not calls), \
                mock.patch("fg_slim.core.steam._opened_from_steam", return_value=False), \
                mock.patch("fg_slim.core.steam._game_running", return_value=False), \
                mock.patch("fg_slim.core.steam._steam_command", return_value=["steam"]), \
                mock.patch("fg_slim.core.steam._start_steam", side_effect=start):
            steam.apply_steam_launch_options([("5", "-x")])
        self.assertEqual(calls, [("-shutdown",), ()])
        self.assertTrue(steam.has_steam_launch_option("5", "-x"))

    def test_waits_for_other_games_but_not_for_itself(self):
        with mock.patch("fg_slim.core.steam._above", return_value={"7", "8"}), \
                mock.patch("fg_slim.core.steam._program", side_effect=["FG-Slim", ""]), \
                mock.patch("fg_slim.core.steam._reapers", side_effect=[{"7", "9"}, {"7"}]) as reapers, \
                mock.patch("fg_slim.core.steam.time.sleep"), \
                mock.patch("fg_slim.core.steam.apply_steam_launch_options") as apply:
            steam.finish_launch_options([("5", "-x")], 8, gaming=True)
        self.assertEqual(reapers.call_count, 2)
        apply.assert_called_once_with([("5", "-x")], restart_steam=False, on_its_own=True)

    def test_a_program_that_ended_is_not_running(self):
        ended = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(ended.wait)
        self.assertTrue(steam._program(str(ended.pid)))
        ended.stdin.close()
        os.waitid(os.P_PID, ended.pid, os.WEXITED | os.WNOWAIT)  # it stays listed until `wait`
        self.assertTrue(Path(f"/proc/{ended.pid}").exists())
        self.assertEqual(steam._program(str(ended.pid)), "")

    def test_goes_on_without_steam(self):
        with mock.patch.dict(os.environ, {"SteamGameId": "1", "LD_PRELOAD": "x", "DISPLAY": ":1"}), \
                mock.patch("fg_slim.core.steam.subprocess.run") as run:
            steam.finish_after_closing(["gbvsr", "kofxv"], 42)
        self.assertEqual(run.call_args_list[0].args[0][:3], ["systemctl", "--user", "stop"])  # an earlier one
        line = run.call_args.args[0]
        self.assertIn("--setenv=DISPLAY=:1", line)
        self.assertNotIn("LD_PRELOAD", " ".join(line))
        self.assertEqual(line[-6:], ["--game", "gbvsr", "--also", "kofxv", "--finish-launch-options", "42"])
        with mock.patch("fg_slim.core.steam.subprocess.run", side_effect=FileNotFoundError), \
                self.assertRaisesRegex(RuntimeError, "app menu"):
            steam.finish_after_closing(["gbvsr", "kofxv"], 42)


if __name__ == "__main__":
    unittest.main()
