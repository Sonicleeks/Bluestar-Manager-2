"""CSS & Character Swapper: BLAKE3, the CSS container patching, the engine protocol, mods from an instance,
and the tile maths."""
import base64
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REAL_QT = ("PySide6" in sys.modules and sys.modules["PySide6"].__spec__ is not None) or \
    ("PySide6" not in sys.modules and importlib.util.find_spec("PySide6") is not None)
if not REAL_QT and "PySide6" not in sys.modules:
    import fake_qt

    fake_qt.install()

from bluestar import blake3  # noqa: E402
from bluestar.cw import cssmgr  # noqa: E402

HERE = Path(__file__).resolve().parent


def make_install(root: Path, hashes=("ab" * 32,)) -> cssmgr.Install:
    """A pretend Crossworld Skin & CSS Manager folder: 3 racers, a 3000-byte container in two chunks."""
    ucas = bytes(3000)
    utoc = bytes(100)
    data = {"ucas": base64.b64encode(ucas).decode(), "utoc": base64.b64encode(utoc).decode(),
            "pak": base64.b64encode(b"PAK").decode(),
            "roster": [{"key": "Sonic", "name": "Sonic", "kind": "main", "base": None, "locked": False},
                       {"key": "Amy", "name": "Amy", "kind": "main", "base": None, "locked": False},
                       {"key": "AmyRacerColor03", "name": "Amy AI 3", "kind": "ai", "base": "Amy", "color": "red"}],
            "offsets": {"Sonic": [10, 2000], "Amy": [20], "AmyRacerColor03": [30]},
            "chunks": [{"start": 0, "len": 1500, "hashAt": 0}, {"start": 1500, "len": 1500, "hashAt": 40}],
            "popup": {}, "icons": {"Sonic": "data:image/png;base64,AAAA"}, "csse": "x"}
    app = root / "resources" / "app"
    (app / "css").mkdir(parents=True)
    (app / "css" / "index.html").write_text("<script>\nconst DATA = " + json.dumps(data) + ";\n</script>")
    (app / "main.js").write_text("const CSSE_TABLE_HASHES = [\n  " + ", ".join(f"'{h}'" for h in hashes) + ",\n];")
    (root / "resources" / "backend").mkdir()
    (root / "resources" / "backend" / "SkinCSSEngine.exe").write_text("x")
    inst = cssmgr.install_at(root)
    inst.engine = HERE / "fake_css_engine.py"
    return inst


class Blake3Tests(unittest.TestCase):
    def test_known_vectors(self):
        self.assertEqual(blake3.hexdigest(b""), "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262")
        self.assertEqual(blake3.hexdigest(b"abc"), "6437b3ac38465133ffb63b75273a8db548c558465d79db03fd359c6cd5bd9d85")
        # several chunks (tree mode) give 32 bytes and differ from their prefix
        a = blake3.digest(bytes(i % 251 for i in range(5121)))
        self.assertEqual(len(a), 32)
        self.assertNotEqual(a, blake3.digest(bytes(i % 251 for i in range(5120))))


class CssDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.inst = make_install(self.tmp / "CSS Manager")

    def test_install_and_data(self):
        got = cssmgr.find_install(str(self.tmp / "CSS Manager"))
        self.assertTrue(got.css_html and got.main_js)
        data = cssmgr.load_css_data(self.inst)
        self.assertEqual(data.keys, ["Sonic", "Amy", "AmyRacerColor03"])
        self.assertEqual(data.hashes, ["ab" * 32])
        self.assertEqual(data.default_hidden(), ["AmyRacerColor03"])

    def test_build_patches_slots_and_hashes(self):
        data = cssmgr.load_css_data(self.inst)
        out = cssmgr.build_css(data, ["Amy", "Sonic"])          # AI 3 not listed: goes after
        ucas = out["ucas"]
        self.assertEqual(int.from_bytes(ucas[20:24], "little"), 1)
        self.assertEqual(int.from_bytes(ucas[10:14], "little"), 2)
        self.assertEqual(int.from_bytes(ucas[2000:2004], "little"), 2)
        self.assertEqual(int.from_bytes(ucas[30:34], "little"), 3)
        self.assertEqual(out["utoc"][0:20], blake3.digest(ucas[0:1500])[:20])
        self.assertEqual(out["utoc"][40:60], blake3.digest(ucas[1500:3000])[:20])
        self.assertEqual(out["pak"], b"PAK")
        pinned = cssmgr.build_css(data, ["Sonic", "Amy", "AmyRacerColor03"], pin_eva=True)
        self.assertEqual(int.from_bytes(pinned["ucas"][10:14], "little"), 1)
        mod = cssmgr.write_css_mod(self.tmp / "out", out, cssmgr.mod_ini_text(["Amy", "Sonic"], {}, (), {}))
        self.assertTrue((mod / "zzz_CSS_Order_P.utoc").exists())
        self.assertIn('Name = "Custom CSS"', (mod / "mod.ini").read_text())

    def test_arrangements_and_text(self):
        by = {"Sonic": {"kind": "main"}, "Amy": {"kind": "main"}, "AmyRacerColor03": {"kind": "ai", "base": "Amy"},
              "SonicRacerColor01": {"kind": "ai", "base": "Sonic"}}
        order = ["AmyRacerColor03", "Sonic", "Amy", "SonicRacerColor01"]
        self.assertEqual(cssmgr.ai_after_character(order, by), ["Sonic", "SonicRacerColor01", "Amy", "AmyRacerColor03"])
        self.assertEqual(cssmgr.ai_to_end(order, by), ["Sonic", "Amy", "AmyRacerColor03", "SonicRacerColor01"])
        self.assertEqual(cssmgr.color3_to_end(order)[-1], "AmyRacerColor03")
        names = {"Sonic": "Sonic", "Amy": "Amy Rose"}
        new, bad = cssmgr.order_from_text("amy rose ; first\nSonic\n\nnope", ["Sonic", "Amy", "X"], names)
        self.assertEqual((new, bad), (["Amy", "Sonic", "X"], ["nope"]))
        self.assertIn("; Amy Rose", cssmgr.order_to_text(["Amy"], names))

    def test_engine_protocol(self):
        self.assertEqual(cssmgr.parse_messages('junk\n@@{"type":"done"}\n@@{bad\n'), [{"type": "done"}])
        eng = cssmgr.Engine(self.inst.engine)
        msgs = eng.run(["gui-classify", "a.utoc", "b.utoc"])
        self.assertEqual([m["file"] for m in msgs if m["type"] == "classify"], ["a.utoc", "b.utoc"])
        self.assertIn("True CSSE", cssmgr.error_of(eng.run(["gui-inspect", "a.utoc"], tables="")))
        self.assertEqual(cssmgr.first(eng.run(["gui-inspect", "a.utoc"], tables="t.utoc"), "inspect")["data"]["ok"],
                         True)
        bad = cssmgr.Engine(self.tmp / "missing.exe").run(["gui-classify"])
        self.assertEqual(bad[0]["type"], "error")

    def test_labels_and_tables(self):
        self.assertEqual(cssmgr.slot_label("/Game/01_Union/Asset/Character/Skin02/AmySkin/Mesh/SK_x"),
                         "Amy (AI Skin 2)")
        self.assertEqual(cssmgr.slot_label("/Game/01_Union/Asset/Character/Skin/EggpawnSkin/Mesh/SK_x"),
                         "Egg Pawn (AI Skin)")
        self.assertEqual(cssmgr.slot_label("/Game/01_Union/Asset/Character/Shadow/Mesh/SK_x"), "Shadow (Regular)")
        mods = [cssmgr.ModInfo("1", "True CSSE", [], [Path("csse.utoc")], True, 2),
                cssmgr.ModInfo("2", "Separate, Ai Skins!", [], [Path("sep.utoc")], True, 1),
                cssmgr.ModInfo("3", "Skin", [], [Path("skin.utoc")], True, 0, slots=["/Asset/Character/Amy/Mesh/x"]),
                cssmgr.ModInfo("4", "Skin 2", [], [Path("s2.utoc")], True, 3, slots=["/Asset/Character/Amy/Mesh/x"])]
        self.assertEqual(cssmgr.tables_for(mods), ("separate", "sep.utoc"))
        self.assertEqual(cssmgr.table_extras(mods), ["--extra", "sep.utoc", "--extra", "csse.utoc"])
        self.assertEqual([m.name for m in cssmgr.skin_mods(mods)], ["Skin", "Skin 2"])
        self.assertEqual(cssmgr.conflicts(mods), {"Amy (Regular)": ["Skin", "Skin 2"]})
        self.assertEqual(cssmgr.tables_for(mods[2:]), ("", ""))


class PortraitTests(unittest.TestCase):
    def test_which_picture(self):
        ps = cssmgr.portrait_source
        self.assertEqual(ps("auto", True, True), "icon")
        self.assertEqual(ps("auto", False, True), "preview")
        self.assertEqual(ps("auto", False, False), "game")
        self.assertEqual(ps("icon", False, True), "game")
        self.assertEqual(ps("preview", True, True), "preview")
        self.assertEqual(ps("preview", True, False), "icon")
        self.assertEqual(ps("game", True, True), "game")
        mods = [cssmgr.ModInfo("1", "True CSSE", [], [Path("c.utoc")], True, 0),
                cssmgr.ModInfo("2", "Off skin", [], [Path("o.utoc")], False, 1),
                cssmgr.ModInfo("3", "Custom CSS", [], [Path("x.utoc")], True, 2),
                cssmgr.ModInfo("4", "Skin B", [], [Path("b.utoc")], True, 4),
                cssmgr.ModInfo("5", "Skin A", [], [Path("a.utoc")], True, 3)]
        self.assertEqual([m.name for m in cssmgr.portrait_mods(mods)], ["Skin A", "Skin B"])


class TileMathTests(unittest.TestCase):
    def test_grid_maths(self):
        from PySide6.QtCore import QPointF

        from bluestar.ui.pages import css

        x, v = 0.0, 0.0
        for _ in range(240):
            x, v = css.spring_step(x, v, 100.0, 1 / 120)
        self.assertAlmostEqual(x, 100.0, delta=0.5)
        self.assertAlmostEqual(css.glide_step(0, 10, 10), 10, places=3)
        if REAL_QT:
            self.assertEqual(css.insertion_index(QPointF(5, 5), QPointF(0, 0), 10, 10, 4, 8), 0)
            self.assertEqual(css.insertion_index(QPointF(8, 5), QPointF(0, 0), 10, 10, 4, 8), 1)
            self.assertEqual(css.insertion_index(QPointF(35, 15), QPointF(0, 0), 10, 10, 4, 8), 7)
        self.assertEqual(css.place_relative(["a", "b", "c"], "a", "c", True), ["b", "c", "a"])
        self.assertEqual(css.place_relative(["a", "b", "c"], "c", "a", False), ["c", "a", "b"])


if __name__ == "__main__":
    unittest.main()
