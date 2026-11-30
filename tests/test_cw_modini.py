"""Blue Star compatible mod.ini / desc.ini handling, selective deploy, text merging, .locres and .pak."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_crossworlds import CrossWorldsBase, ue_mod  # noqa: E402
from bluestar.cw import locres, modini, pak, text  # noqa: E402

INI = """; comment
# another comment
[Main]
Name = "Car Pack"
Author = Someone
Version = 2.0
Description = Different cars.

[Config:Character]
Type=SelectOne
Description=Choose your character style:
Options=Vanilla,Classic,Modern

[Config:Extra Effects]
Type = SelectMultiple
Description = Select additional visual effects:
Options = Neon Underglow, Sparkling Exhaust

[Files]
Models/Classic = Character.Classic
Models/Modern = Character.Modern
Text/ClassicName.json = Character.Classic
Text/ModernName.json = Character.Modern
FX/Neon = Extra Effects.Neon Underglow
FX/Sparks = Extra Effects.Sparkling Exhaust
"""


def make_locres_bytes(version=locres.OPTIMIZED_CITYHASH) -> bytes:
    loc = locres.Locres(version=version, namespaces=[
        locres.Namespace("DB_CharacterName", [locres.Entry("chara12001", 111, "Sonic", 5),
                                              locres.Entry("chara12002", 222, "Tails", 6),
                                              locres.Entry("chara12003", 333, "Sonic", 7)], name_hash=9),
        locres.Namespace("UI", [locres.Entry("Start", 444, "Start Race ✓", 8)], name_hash=10)])
    loc.dirty = True
    return loc.to_bytes()


class ModIniParsing(unittest.TestCase):
    def test_reads_like_blue_star(self):
        mi = modini.from_text(INI)
        self.assertEqual((mi.name, mi.author, mi.version), ("Car Pack", "Someone", "2.0"))
        self.assertEqual([g.name for g in mi.groups], ["Character", "Extra Effects"])
        self.assertEqual(mi.groups[0].options, ["Vanilla", "Classic", "Modern"])
        self.assertTrue(mi.groups[1].multiple)
        self.assertEqual(mi.files["FX/Neon"], "Extra Effects.Neon Underglow")
        # defaults: first option of every group (Blue Star does this for SelectMultiple too)
        self.assertEqual(mi.normalize({}), {"Character": "Vanilla", "Extra Effects": "Neon Underglow"})

    def test_which_files_are_on(self):
        mi = modini.from_text(INI)
        sel = {"Character": "Classic", "Extra Effects": "Neon Underglow,Sparkling Exhaust"}
        on = mi.file_enabled
        self.assertTrue(on("Models/Classic.pak", sel))
        self.assertTrue(on("Models/Classic.utoc", sel))
        self.assertTrue(on("Models/classic.ucas", sel))           # case-insensitive like Windows
        self.assertFalse(on("Models/Modern.pak", sel))
        self.assertTrue(on("Text/ClassicName.json", sel))
        self.assertFalse(on("Text/ModernName.json", sel))
        self.assertTrue(on("FX/Neon.pak", sel) and on("FX/Sparks.pak", sel))
        self.assertTrue(on("Models/Classic_P.pak", sel))           # not "Classic." -> not listed -> always on
        self.assertTrue(on("Other/Always.pak", sel))               # not in [Files]
        self.assertTrue(on("Models/Modern.ini", sel))              # .ini/.txt/.md are never switched
        self.assertFalse(on("Models/Classic.pak", {"Character": "Vanilla"}))
        self.assertFalse(on("FX/Sparks.pak", {"Extra Effects": ""}))

    def test_no_main_section_and_odd_types(self):
        mi = modini.from_text("[Config:X]\nType=Weird\nOptions=a,,b,\n", folder_name="Folder")
        self.assertEqual(mi.name, "Folder")
        self.assertFalse(mi.has_ini)
        self.assertEqual(mi.groups[0].type, modini.SELECT_ONE)
        self.assertEqual(mi.groups[0].options, ["a", "b"])

    def test_round_trip_to_ini(self):
        mi = modini.from_text(INI)
        again = modini.from_text(mi.to_ini())
        self.assertEqual((again.name, again.files, [g.options for g in again.groups]),
                         (mi.name, mi.files, [g.options for g in mi.groups]))

    def test_desc_ini_conversion(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "Course Pack"
            for grp, opt, nm in (("Course 01 - Ocean View", "0 TSR", "TSR version"),
                                 ("Course 01 - Ocean View", "1 SASRT", "")):
                f = root / grp / opt
                f.mkdir(parents=True)
                (f / "desc.ini").write_text(f"[Description]\nName={nm}\n" if nm else "[Description]\n")
                (f / "Course_P.pak").write_text("x")
            mi = modini.load(root)
            self.assertEqual(mi.groups[0].name, "Course 01 - Ocean View")
            self.assertEqual(mi.groups[0].options, ["TSR version", "1 SASRT"])
            self.assertEqual(mi.files["Course 01 - Ocean View/0 TSR/Course_P.pak"],
                             "Course 01 - Ocean View.TSR version")
            on = modini.enabled_files(mi, {})
            self.assertIn("Course 01 - Ocean View/0 TSR/Course_P.pak", on)
            self.assertNotIn("Course 01 - Ocean View/1 SASRT/Course_P.pak", on)


class LocresAndPak(unittest.TestCase):
    def test_locres_round_trip_all_versions(self):
        for v in (locres.LEGACY, locres.COMPACT, locres.OPTIMIZED_CRC32, locres.OPTIMIZED_CITYHASH):
            b = make_locres_bytes(v)
            loc = locres.Locres.from_bytes(b)
            self.assertEqual(loc.version, v)
            self.assertEqual(loc.get("UI", "Start"), "Start Race ✓")
            self.assertEqual(loc.to_bytes(), b)                     # untouched -> identical
            self.assertTrue(loc.set("DB_CharacterName", "chara12001", "Classic Sonic"))
            self.assertFalse(loc.set("DB_CharacterName", "nope", "x"))
            again = locres.Locres.from_bytes(loc.to_bytes())
            self.assertEqual(again.get("DB_CharacterName", "chara12001"), "Classic Sonic")
            self.assertEqual(again.get("DB_CharacterName", "chara12003"), "Sonic")
            if v >= locres.OPTIMIZED_CRC32:
                self.assertEqual(again.ns("UI").name_hash, 10)
                self.assertEqual(again.ns("UI").entries[0].key_hash, 8)
            self.assertEqual(again.ns("UI").entries[0].source_hash, 444)

    def test_export_json_layouts(self):
        loc = locres.Locres.from_bytes(make_locres_bytes())
        rows = locres.rows_from_export_json(loc.to_export_json("en"))
        self.assertIn(("UI", "Start", "Start Race ✓"), rows)
        rows2 = locres.rows_from_export_json({"en": {"strings": {"UI": [{"Key": "Start", "Value": "Go"}]}}})
        self.assertEqual(rows2, [("UI", "Start", "Go")])

    def test_pak_round_trip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            files = {"UNION/Content/Localization/Game/en/Game.locres": b"abc" * 100,
                     "UNION/Content/Localization/Game/ja/Game.locres": "日本".encode()}
            p = pak.write_pak(files, Path(d) / "x.pak")
            mount, got = pak.read_pak(p)
            self.assertEqual(mount, "../../../")
            self.assertEqual(got, files)


class ModIniInstall(CrossWorldsBase):
    def setUp(self):
        super().setUp()
        tree = {"Car Pack/mod.ini": INI, "Car Pack/Thumb.png": "png",
                **ue_mod("Classic", "Car Pack/Models"), **ue_mod("Modern", "Car Pack/Models"),
                **ue_mod("Neon", "Car Pack/FX"), **ue_mod("Sparks", "Car Pack/FX"),
                **ue_mod("Always_P", "Car Pack"),
                "Car Pack/Text/ClassicName.json": json.dumps(
                    [{"Language": "en", "Namespace": "DB_CharacterName", "Key": "chara12001",
                      "Value": "Classic Character"}]),
                "Car Pack/Text/ModernName.json": json.dumps(
                    {"en": {"strings": {"DB_CharacterName": [{"Key": "chara12001", "Value": "Modern"}]}}}),
                "Car Pack/mod.json": json.dumps({"Language": "en", "Namespace": "UI", "Key": "Start",
                                                 "Value": "GO!"})}
        self.gb.add(5, "Car Pack", [(51, 100, tree)])
        self.gb.add(6, "Logic", [(61, 100, {"LogicThing/mod.ini": "[Main]\nName=Logic\nType=LogicMod\n",
                                            **ue_mod("LogicThing", "LogicThing")})])
        base = self.root / "basetext"
        (base / "en").mkdir(parents=True)
        (base / "en" / "Game.locres").write_bytes(make_locres_bytes())
        self.state.settings.text_base_dir = str(base)
        self.inst = self.im.list()[0].id
        self.im.apply(self.inst)

    def deployed(self):
        d = self.mods / "Car Pack"
        return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())

    def text_pak(self):
        p = self.mods / text.PAK_FOLDER / text.PAK_NAME
        if not p.is_file():
            return None
        _, files = pak.read_pak(p)
        return locres.Locres.from_bytes(files["UNION/Content/Localization/Game/en/Game.locres"])

    def test_default_then_switch_options(self):
        item = self.install(self.inst, 5)
        names, ini = self.im.mod_inis(item)[0]
        self.assertEqual(ini.name, "Car Pack")
        files = self.deployed()
        # defaults: Character=Vanilla (no model files), Effects=Neon Underglow
        self.assertIn("Always_P.pak", files)
        self.assertIn("FX/Neon.pak", files)
        self.assertNotIn("FX/Sparks.pak", files)
        self.assertFalse(any(f.startswith("Models/") for f in files))
        self.assertEqual(self.text_pak().get("UI", "Start"), "GO!")                  # mod.json always on
        self.assertEqual(self.text_pak().get("DB_CharacterName", "chara12001"), "Sonic")

        item = self.im.set_mod_config(item.id, names, {"Character": "Modern",
                                                       "Extra Effects": ["Neon Underglow", "Sparkling Exhaust"]})
        files = self.deployed()
        self.assertTrue({"Models/Modern.pak", "Models/Modern.ucas", "Models/Modern.utoc"} <= set(files))
        self.assertNotIn("Models/Classic.pak", files)
        self.assertIn("FX/Sparks.pak", files)
        self.assertEqual(self.text_pak().get("DB_CharacterName", "chara12001"), "Modern")

        self.im.set_mod_config(item.id, names, {"Character": "Classic", "Extra Effects": ""})
        self.assertEqual(self.text_pak().get("DB_CharacterName", "chara12001"), "Classic Character")
        self.assertNotIn("FX/Neon.pak", self.deployed())
        # the choice survives a re-apply and turning the mod off removes its text
        self.im.apply(self.inst)
        self.assertIn("Models/Classic.pak", self.deployed())
        self.im.set_enabled(item.id, False)
        self.im.apply(self.inst)
        self.assertIsNone(self.text_pak())
        self.assertFalse((self.mods / "Car Pack").exists())

    def test_logic_mod_goes_to_logicmods(self):
        self.install(self.inst, 6)
        logic = self.mods.parent / "LogicMods" / "LogicThing"
        self.assertTrue((logic / "LogicThing.pak").is_file())
        self.assertFalse((self.mods / "LogicThing").exists())
        self.im.unapply()
        self.assertFalse(logic.exists())

    def test_missing_base_text_is_reported(self):
        self.state.settings.text_base_dir = str(self.root / "nowhere")
        self.install(self.inst, 5)
        problems = self.im.apply(self.inst)
        self.assertTrue(any("base text" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
