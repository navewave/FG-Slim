import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fg_slim.core import gentle, steps, ue4_pak


class StepsTest(unittest.TestCase):
    def setUp(self):
        steps.reset()

    def test_moving_on_marks_the_last_one_done(self):
        seen = []
        say = lambda *a: seen.append(steps.state())
        steps.begin(["movies"], say)
        steps.begin(["music_off", "compact"], say)
        self.assertEqual(seen[0], {"now": ["movies"], "part": None, "done": []})
        self.assertEqual(seen[1], {"now": ["compact", "music_off"], "part": None, "done": ["movies"]})
        steps.finish(say)
        self.assertEqual(seen[2], {"now": [], "part": None, "done": ["compact", "movies", "music_off"]})

    def test_a_list_of_files_is_split_by_change(self):
        at = steps.along(["a", "a", "b", "b", "b", "b"])
        self.assertEqual(steps.state(), {"now": ["a"], "part": 0.0, "done": []})
        at(1)
        self.assertEqual(steps.state()["part"], 0.5)
        at(3)
        self.assertEqual(steps.state(), {"now": ["b"], "part": 0.25, "done": ["a"]})
        at(6)
        self.assertEqual(steps.state()["part"], 1.0)

    def test_work_counts_instead_of_files_when_it_is_known(self):
        steps.begin(["textures"])
        steps.worked(0.2, 0.1)
        self.assertEqual(steps.state(), {"now": ["textures"], "part": 0.2, "done": [], "whole": 0.1})
        steps.within(lambda *a: None, 0.5, 1.0)(9, 10, "")
        self.assertAlmostEqual(steps.state()["part"], 0.6)
        steps.begin(["music_off"])
        self.assertEqual((steps.state()["part"], steps.state()["whole"]), (None, 0.1))

    def test_one_huge_file_holds_up_the_rest(self):
        def entry(path, mb):
            return ue4_pak.Entry(path, 0, mb * 10**6, mb * 10**6, 0, b"", (), 0, 0)

        order = [entry("a", 1), entry("huge", 140), entry("b", 1)]
        first = {e.path: ([e], None) for e in order}
        when = ue4_pak._schedule(order, first, ())
        self.assertAlmostEqual(when[1], 10, delta=0.5)
        self.assertLess(when[2] - when[1], 0.1)
        self.assertLess(ue4_pak._schedule(order, first, {"huge"})[-1], 3)

    def test_several_files_fill_one_bar(self):
        with tempfile.TemporaryDirectory() as d:
            small, big = Path(d) / "small", Path(d) / "big"
            small.write_bytes(b"x" * 10)
            big.write_bytes(b"x" * 30)
            parts = []
            steps.begin(["a"])
            say = lambda *_: parts.append(steps.state()["part"])
            for _, report in steps.by_size(say, [small, big]):
                report(0, 2, "")
                report(1, 2, "")
            self.assertEqual(parts, [0.0, 0.125, 0.25, 0.625])

    def test_nothing_to_do(self):
        steps.along([])(0)
        self.assertEqual(steps.state()["now"], [])


class GentleTest(unittest.TestCase):
    def test_never_more_than_half_the_processor(self):
        for cores, most, want in ((1, 64, 1), (4, 64, 2), (12, 64, 6), (12, 4, 4), (32, 8, 8)):
            with mock.patch("os.cpu_count", lambda: cores):
                self.assertEqual(gentle.workers(most), want)

    def test_processes_next_to_each_other_share(self):
        self.addCleanup(gentle.share_with, 1)
        gentle.share_with(3)
        with mock.patch("os.cpu_count", lambda: 12):
            self.assertEqual(gentle.workers(), 2)

    def test_no_pool_picks_its_own_size(self):
        """Every pool has to go through gentle.workers()."""
        root = Path(gentle.__file__).parent.parent
        for p in root.rglob("*.py"):
            if p.name == "gentle.py":
                continue
            text = p.read_text(encoding="utf-8")
            self.assertNotIn("cpu_count", text, p.name)
            for part in text.split("PoolExecutor(")[1:]:
                self.assertRegex(part[:60], r"gentle\.workers\(|^workers", p.name)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_programs_started_from_here_step_back_too(self):
        ask = "import ctypes;k=ctypes.WinDLL('kernel32');k.GetCurrentProcess.restype=ctypes.c_void_p;" \
              "print(k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess())))"
        code = f"from fg_slim.core import gentle;import subprocess,sys;gentle.step_back();" \
               f"print(subprocess.check_output([sys.executable,'-c',{json.dumps(ask)}],text=True))"
        root = str(Path(gentle.__file__).parent.parent.parent)
        out = subprocess.check_output([sys.executable, "-c", code], text=True, cwd=root)
        self.assertEqual(int(out), 0x4000)


if __name__ == "__main__":
    unittest.main()
