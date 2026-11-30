"""Offline tests for .pak layout detection and GameBanana/VDF parsing."""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bluestar import launcher  # noqa: E402
from bluestar.api import gamebanana as gb  # noqa: E402
from bluestar import games  # noqa: E402
from bluestar.install.extract import extract_archive  # noqa: E402


class LayoutTests(unittest.TestCase):
    def plan(self, files, name="My Mod"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        z = root / "a.zip"
        with zipfile.ZipFile(z, "w") as zf:
            for n, d in files.items():
                zf.writestr(n, d)
        extract_archive(z, root / "w" / "x")
        return sorted(name for _, name in games.plan_paks(root / "w" / "x", name))

    def test_pak_set_in_wrapper(self):
        files = {f"wrap/~mods/Shadow_P.{e}": "x" for e in ("pak", "ucas", "utoc")}
        self.assertEqual(self.plan({**files, "wrap/readme.md": "r"}),
                         ["Shadow_P.pak", "Shadow_P.ucas", "Shadow_P.utoc"])

    def test_mod_ini_folder_kept_whole(self):
        self.assertEqual(self.plan({"Cool Skin/mod.ini": "[Main]\nName=Cool Skin", "Cool Skin/a/Skin_P.pak": "p"}),
                         ["Cool Skin"])

    def test_pak_only(self):
        self.assertEqual(self.plan({"Theme_P.pak": "p"}, "Theme"), ["Theme_P.pak"])

    def test_nothing_but_readme(self):
        self.assertEqual(self.plan({"readme.txt": "r"}), [])

    def test_nested_zip(self):
        import io
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("Boost_P.pak", "p")
        self.assertEqual(self.plan({"inner.zip": buf.getvalue()}, "Sounds"), ["Boost_P.pak"])


class ParseTests(unittest.TestCase):
    def test_vdf(self):
        text = '"libraryfolders"\n{\n "0"\n {\n  "path"  "C:\\\\Steam"\n  "apps" { "2486820" "123" }\n }\n' \
               ' "1" { "path" "D:\\\\Games\\\\Steam" } // comment\n}'
        d = launcher.parse_vdf(text)
        self.assertEqual(d["libraryfolders"]["1"]["path"], "D:\\Games\\Steam")
        self.assertEqual(d["libraryfolders"]["0"]["apps"]["2486820"], "123")

    def test_mod_ref(self):
        self.assertEqual(gb.parse_mod_ref("https://gamebanana.com/mods/123456"), ("Mod", 123456))
        self.assertEqual(gb.parse_mod_ref("gamebanana.com/sounds/42"), ("Sound", 42))
        self.assertEqual(gb.parse_mod_ref(" 99 "), ("Mod", 99))
        self.assertIsNone(gb.parse_mod_ref("hello"))

    def test_details_parse(self):
        d = gb.ModDetails.from_api({
            "_idRow": 5, "_sName": "Skin", "_aSubmitter": {"_sName": "bob"},
            "_sText": "<p>Hi<br>there &amp; you</p><ul><li>one</li></ul>",
            "_aPreviewMedia": {"_aImages": [{"_sBaseUrl": "https://img", "_sFile": "a.jpg", "_sFile530": "530-a.jpg"}]},
            "_aFiles": [{"_idRow": 1, "_sFile": "old.zip", "_tsDateAdded": 10},
                        {"_idRow": 2, "_sFile": "new.zip", "_tsDateAdded": 20, "_sMd5Checksum": "ABC"}],
            "_aGame": {"_idRow": 21640},
        }, "Mod")
        self.assertEqual(d.latest_file.filename, "new.zip")
        self.assertEqual(d.latest_file.md5, "abc")
        self.assertEqual(d.images, ["https://img/530-a.jpg"])
        self.assertIn("there & you", d.description)
        self.assertEqual(d.latest_file.download_url, "https://gamebanana.com/dl/2")

    def test_page_parse_filters_models(self):
        pg = gb._page_from({"_aMetadata": {"_bIsComplete": True, "_nRecordCount": 2}, "_aRecords": [
            {"_idRow": 1, "_sModelName": "Mod", "_sName": "A", "_aPreviewMedia": []},
            {"_idRow": 2, "_sModelName": "Thread", "_sName": "B"}]}, 1)
        self.assertEqual([m.name for m in pg.items], ["A"])
        self.assertTrue(pg.is_last)



class AppIconTests(unittest.TestCase):
    def test_icon_files(self):
        assets = Path(__file__).resolve().parents[1] / "bluestar" / "ui" / "assets"
        self.assertTrue((assets / "app_icon.png").is_file())
        ico = (assets / "app_icon.ico").read_bytes()
        self.assertEqual(ico[:4], b"\x00\x00\x01\x00", "a Windows .ico for the .exe")
        self.assertGreaterEqual(int.from_bytes(ico[4:6], "little"), 5, "several sizes, up to 256 px")


class BootTipTests(unittest.TestCase):
    def test_decks(self):
        import random

        from bluestar.ui import boot_tips as bt

        both = bt.deck("both", random.Random(1))
        self.assertEqual(len(both), len(bt.TAILS_TIPS) + len(bt.EGGMAN_TIPS))
        speakers = [s for s, _ in both[:6]]
        self.assertTrue(all(a != b for a, b in zip(speakers, speakers[1:])), "voices take turns")
        self.assertEqual({s for s, _ in bt.deck("tails")}, {bt.TAILS})
        self.assertEqual({s for s, _ in bt.deck("eggman")}, {bt.EGGMAN})
        self.assertEqual(bt.deck("off"), [])
        for _, line in both:
            self.assertLess(len(line), 140, line)
            self.assertNotIn("tf2", line.lower())

    def test_version(self):
        import bluestar

        self.assertEqual(bluestar.__version__, "1.0.0")


if __name__ == "__main__":
    unittest.main()
