import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

from fg_slim.core import update_key, updates


def packed(below, files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(f"{below}/{name}", text)
    return out.getvalue()


def tarred(below, files, link=""):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, text in files.items():
            info = tarfile.TarInfo(f"{below}/{name}")
            info.size, info.mode = len(text), 0o755 if name == "FG-Slim" else 0o644
            t.addfile(info, io.BytesIO(text.encode()))
        if link:
            info = tarfile.TarInfo(f"{below}/x")
            info.type, info.linkname = tarfile.SYMTYPE, link
            t.addfile(info)
    return out.getvalue()


SCRIPTS = {"main.py": "new", "fg_slim/__init__.py": "new"}
APP = {"FG-Slim.exe": "new", "main.py": "new", "python/python.exe": "new", "tools/texconv.exe": "new"}
APP_LINUX = {"FG-Slim": "new", "main.py": "new", "python/bin/python3": "new"}


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = ECC.generate(curve="Ed25519")
        self.web = {}
        public = self.key.public_key().export_key(format="raw").hex()
        for target, value in (
            ("fg_slim.core.scan_cache.data_dir", lambda: self.root / "data"),
            ("fg_slim.core.update_key.PUBLIC", public),
            ("fg_slim.core.updates._open", self.open),
            # The tests about Linux set these themselves.
            ("fg_slim.core.updates.OURS", "app"),
            ("fg_slim.core.updates.PROGRAM", ("FG-Slim.exe", "python/python.exe")),
        ):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.release()

    def open(self, url):
        if url not in self.web:
            raise urllib.error.HTTPError(url, 404, "", None, None)
        return io.BytesIO(self.web[url])

    def release(self, app="0.2.0", scripts="0.1.5", app_zip=None, scripts_zip=None, linux=None, **more):
        app_zip = app_zip or packed("FG-Slim", APP)
        scripts_zip = scripts_zip or packed("scripts", SCRIPTS)
        entry = lambda v, file, data: {
            "version": v, "tag": f"v{app}", "file": file, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        extra = {"app_linux": {**entry(app, "app.tar.gz", linux), "notes": ""}} if linux else {}
        body = json.dumps({
            **extra,
            "app": {**entry(app, "app.zip", app_zip), "notes": "Better"},
            "scripts": {**entry(scripts, "s.zip", scripts_zip), "needs_app": "0.1.0", **more},
        })
        signature = eddsa.new(self.key, "rfc8032").sign(updates.SIGNED_FOR + body.encode()).hex()
        self.listed = {"body": body, "signature": signature}
        self.web = {
            f"{updates.RELEASES}/latest/download/update.json": json.dumps(self.listed).encode(),
            f"{updates.RELEASES}/download/v{app}/app.zip": app_zip,
            f"{updates.RELEASES}/download/v{app}/s.zip": scripts_zip,
            f"{updates.RELEASES}/download/v{app}/app.tar.gz": linux,
        }

    def pack(self, version="0.1.5"):
        return updates.packs_dir() / version

    def test_compares_numbers_not_text(self):
        self.assertGreater(updates.number("0.10.0"), updates.number("v0.9.1"))
        self.assertEqual(updates.number("1.0"), updates.number("1.0.0"))

    def test_scripts_arrive_without_touching_anything_else(self):
        found = updates.check("0.1.0", "0.1.0", True)
        self.assertEqual((found["app"]["version"], found["scripts"]), ("0.2.0", True))
        self.assertEqual((self.pack() / "main.py").read_text(), "new")
        self.assertEqual((self.pack() / "needs_app").read_text(), "0.1.0")
        self.assertEqual([p.name for p in updates.packs_dir().iterdir()], ["0.1.5"])
        # Already there, so it isn't fetched again.
        with mock.patch("fg_slim.core.updates._download", side_effect=AssertionError):
            self.assertTrue(updates.check("0.1.0", "0.1.0", True)["scripts"])
            self.assertFalse(updates.check("0.1.0", "0.1.5", True)["scripts"])
            (self.pack() / "bad").touch()
            self.assertFalse(updates.check("0.1.0", "0.1.0", True)["scripts"])

    def test_only_looks_when_asked_to(self):
        self.assertFalse(updates.check("0.2.0", "0.1.0", False)["scripts"])
        self.assertIsNone(updates.check("0.2.0", "0.1.0", False)["app"])
        self.assertFalse(updates.packs_dir().exists())

    def test_scripts_for_a_newer_app_wait(self):
        self.release(needs_app="0.2.0")
        self.assertFalse(updates.check("0.1.0", "0.1.0", True)["scripts"])

    def test_old_packs_go(self):
        self.pack("0.1.1").mkdir(parents=True)
        self.pack("0.1.2").mkdir()
        updates.check("0.1.0", "0.1.2", True)
        self.assertEqual(sorted(p.name for p in updates.packs_dir().iterdir()), ["0.1.2", "0.1.5"])

    def test_refuses_lists_that_are_not_ours(self):
        url = f"{updates.RELEASES}/latest/download/update.json"
        changed = {**self.listed, "body": self.listed["body"].replace("0.2.0", "0.3.0")}
        other = ECC.generate(curve="Ed25519")
        forged = eddsa.new(other, "rfc8032").sign(updates.SIGNED_FOR + self.listed["body"].encode()).hex()
        for bad in (changed, {**self.listed, "signature": forged}, {**self.listed, "signature": ""}, {}, []):
            self.web[url] = json.dumps(bad).encode()
            with self.assertRaisesRegex(RuntimeError, "verified"):
                updates.fetch_list()
        with mock.patch.object(update_key, "PUBLIC", ""), self.assertRaisesRegex(RuntimeError, "set up"):
            updates.fetch_list()

    def test_refuses_downloads_that_do_not_match(self):
        url = f"{updates.RELEASES}/download/v0.2.0/"
        for data in (b"short", self.web[url + "s.zip"][:-1] + b"x", self.web[url + "s.zip"] + b"x"):
            self.web[url + "s.zip"] = data
            with self.assertRaisesRegex(RuntimeError, "damaged"):
                updates.check("0.1.0", "0.1.0", True)
            self.assertEqual(list(updates.packs_dir().iterdir()), [])

    def test_refuses_files_outside_the_folder(self):
        for name in ("../x", "a/../../x", "C:/x", "a\\..\\..\\x"):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                info = zipfile.ZipInfo("scripts/x")
                info.filename = f"scripts/{name}"
                z.writestr(info, "x")
            self.release(scripts_zip=out.getvalue())
            with self.assertRaisesRegex(RuntimeError, "belong"):
                updates.check("0.1.0", "0.1.0", True)

    def test_a_new_app_is_only_unpacked(self):
        here = self.root / "app"
        here.mkdir()
        (here / "FG-Slim.exe").write_text("old")
        seen = []
        self.assertEqual(updates.get_app("0.1.0", here, lambda *at: seen.append(at)), "0.2.0")
        self.assertEqual((here / "FG-Slim.exe").read_text(), "old")
        self.assertEqual((here / ".update/new/python/python.exe").read_text(), "new")
        self.assertEqual(seen[-1][0], seen[-1][1])
        self.release(app_zip=packed("FG-Slim", {"main.py": "x"}))
        with self.assertRaisesRegex(RuntimeError, "complete"):
            updates.get_app("0.1.0", here, None)
        self.assertFalse((here / ".update").exists())

    @mock.patch("fg_slim.core.updates.OURS", "app_linux")
    @mock.patch("fg_slim.core.updates.PROGRAM", ("FG-Slim", "python/bin/python3"))
    def test_linux_gets_its_own_app(self):
        here = self.root / "app"
        here.mkdir()
        # A release without one is not an update.
        self.assertIsNone(updates.check("0.1.0", "0.1.0", False)["app"])
        with self.assertRaisesRegex(RuntimeError, "newest"):
            updates.get_app("0.1.0", here, None)
        self.release(linux=tarred("FG-Slim", APP_LINUX))
        self.assertEqual(updates.check("0.1.0", "0.1.0", False)["app"]["version"], "0.2.0")
        self.assertEqual(updates.get_app("0.1.0", here, None), "0.2.0")
        self.assertEqual((here / ".update/new/python/bin/python3").read_text(), "new")
        if os.name == "posix":
            self.assertTrue(os.access(here / ".update/new/FG-Slim", os.X_OK))
            self.assertFalse(os.access(here / ".update/new/main.py", os.X_OK))
        for bad in (tarred("FG-Slim", APP_LINUX, link="/etc/passwd"), tarred("FG-Slim", {"../x": "x"})):
            self.release(linux=bad)
            with self.assertRaisesRegex(RuntimeError, "belong"):
                updates.get_app("0.1.0", here, None)
            self.assertEqual([p.name for p in here.iterdir()], [])


if __name__ == "__main__":
    unittest.main()
