import hashlib
import io
import json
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


SCRIPTS = {"main.py": "new", "fg_slim/__init__.py": "new"}
APP = {"FG-Slim.exe": "new", "main.py": "new", "python/python.exe": "new", "tools/texconv.exe": "new"}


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
        ):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.release()

    def open(self, url):
        if url not in self.web:
            raise urllib.error.HTTPError(url, 404, "", None, None)
        return io.BytesIO(self.web[url])

    def release(self, app="0.2.0", scripts="0.1.5", app_zip=None, scripts_zip=None, **more):
        app_zip = app_zip or packed("FG-Slim", APP)
        scripts_zip = scripts_zip or packed("scripts", SCRIPTS)
        entry = lambda v, file, data: {
            "version": v, "tag": f"v{app}", "file": file, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        body = json.dumps({
            "app": {**entry(app, "app.zip", app_zip), "notes": "Better"},
            "scripts": {**entry(scripts, "s.zip", scripts_zip), "needs_app": "0.1.0", **more},
        })
        signature = eddsa.new(self.key, "rfc8032").sign(updates.SIGNED_FOR + body.encode()).hex()
        self.listed = {"body": body, "signature": signature}
        self.web = {
            f"{updates.RELEASES}/latest/download/update.json": json.dumps(self.listed).encode(),
            f"{updates.RELEASES}/download/v{app}/app.zip": app_zip,
            f"{updates.RELEASES}/download/v{app}/s.zip": scripts_zip,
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


if __name__ == "__main__":
    unittest.main()
