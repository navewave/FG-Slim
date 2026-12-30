import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fg_slim.core import log, steps


class LogTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patch = mock.patch.object(log, "data_dir", lambda: self.dir)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(steps.reset)

    def text(self) -> str:
        return (self.dir / "log.txt").read_text(encoding="utf-8")

    def test_steps_and_errors_are_kept_without_the_home_folder(self) -> None:
        run = log.Run("Trim a game")
        seen = []
        report = run.watch(lambda *a: seen.append(a))
        steps.begin(["music_off"], report)
        report(1, 2, "x")
        try:
            raise OSError(2, "No such file", str(Path.home() / "game"))
        except OSError as exc:
            run.end(str(exc), exc)
        text = self.text()
        self.assertEqual(len(seen), 2)
        self.assertEqual(text.count("music_off"), 1)
        self.assertIn("FAILED", text)
        self.assertIn("Traceback", text)
        self.assertNotIn("asleep", text)
        self.assertNotIn(str(Path.home()), text.split("Traceback")[0])

    def test_it_stays_small(self) -> None:
        for i in range(60):
            log.write(f"{i} " + "x" * 10_000)
        self.assertLess(len(self.text()), log._MOST + 20_000)
        self.assertIn("59 x", self.text())

    def test_no_log_is_no_problem(self) -> None:
        (self.dir / "log.txt").mkdir()
        log.write("a")


if __name__ == "__main__":
    unittest.main()
