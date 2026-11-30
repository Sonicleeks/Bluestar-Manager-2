"""The .uasset port (package header read/write) and the CrossWorlds Animation Swapper."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from uasset_fixture import make_abp, write_abp  # noqa: E402

from bluestar.uasset import animswap as aw  # noqa: E402
from bluestar.uasset import retoc  # noqa: E402
from bluestar.uasset.crc import name_hash, str_crc32, strihash_deprecated  # noqa: E402
from bluestar.uasset.package import UAsset, UAssetError  # noqa: E402

EGGPAWN = "/Game/01_Union/Asset/Character/Eggpawn/Mesh/SK_Eggpawn_Skeleton"


class CrcTests(unittest.TestCase):
    def test_known_values(self):
        # plain CRC-32 over 4-byte characters, and the case-insensitive deprecated hash
        self.assertEqual(str_crc32(""), 0)
        self.assertEqual(strihash_deprecated("None"), strihash_deprecated("NONE"))
        self.assertNotEqual(name_hash("None"), name_hash("none"))           # case-preserving half differs
        self.assertEqual(name_hash("None") & 0xFFFF, name_hash("none") & 0xFFFF)
        self.assertEqual(name_hash("x", case_preserving=False) >> 16, 0)


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.header, self.uexp = make_abp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_reads_unversioned_ue5_and_round_trips(self):
        a = UAsset.from_bytes(self.header, self.uexp)
        self.assertTrue(a.unversioned)
        self.assertIn("UE5.4", a.layout.engines)
        self.assertEqual(a.asset_name, "ABP_Extnd12_Character12001_Driver")
        self.assertEqual(len(a.imports), 6)
        self.assertEqual(a.name_of(a.exports[1].object_name), "Default__ABP_Extnd12_Character12001_Driver_C")
        self.assertEqual(a.to_bytes(), (self.header, self.uexp))   # untouched = byte identical

    def test_rename_shifts_offsets_and_keeps_export_data(self):
        a = UAsset.from_bytes(self.header, self.uexp)
        before = [a.export_data(i) for i in range(len(a.exports))]
        a.set_name(0, a.names[0] + "_with_a_much_longer_name")
        a.folder_name = "/Game/Somewhere/Else/Entirely/Longer/ABP_X"
        new_idx = a.add_name("Brand_New")
        h, u = a.to_bytes()
        b = UAsset.from_bytes(h, u)
        self.assertEqual(b.names, a.names)
        self.assertEqual(b.names[new_idx], "Brand_New")
        self.assertEqual(b.folder_name, "/Game/Somewhere/Else/Entirely/Longer/ABP_X")
        self.assertEqual([b.export_data(i) for i in range(len(b.exports))], before)
        self.assertEqual(u, self.uexp)       # .uexp itself doesn't change
        self.assertEqual(b.summary["TotalHeaderSize"], len(h))

    def test_replace_export_data(self):
        a = UAsset.from_bytes(self.header, self.uexp)
        second = a.export_data(1)
        a.exports[0].data = b"\x01\x02\x03"
        b = UAsset.from_bytes(*a.to_bytes())
        self.assertEqual(b.export_data(0), b"\x01\x02\x03")
        self.assertEqual(b.export_data(1), second)

    def test_save_load_and_json(self):
        p = self.tmp / "ABP_Test.uasset"
        p.write_bytes(self.header)
        p.with_suffix(".uexp").write_bytes(self.uexp)
        a = UAsset.load(p)
        a.set_name(a.names.index("None"), "None")  # no-op
        js = json.dumps(a.to_json())
        b = UAsset.from_json(js)
        self.assertEqual(b.to_bytes(), (self.header, self.uexp))
        obj = json.loads(js)
        obj["names"][0] = "/Game/Edited/In/Json"
        obj["imports"][1]["object_name"] = "SK_Other_Skeleton"
        c = UAsset.from_json(obj)
        out = c.save(self.tmp / "out" / "ABP_Test.uasset")
        d = UAsset.load(out)
        self.assertEqual(d.names[0], "/Game/Edited/In/Json")
        self.assertEqual(d.name_of(d.imports[1].object_name), "SK_Other_Skeleton")
        with self.assertRaises(UAssetError):
            UAsset.from_json({"NameMap": []})   # UAssetGUI's format

    def test_rejects_non_packages(self):
        with self.assertRaises(UAssetError):
            UAsset.from_bytes(b"not a package at all, definitely not" * 3)


class AnimSwapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = self.tmp / "src"
        self.driver = write_abp(self.src)
        self.menu = write_abp(self.src, asset="ABP_MenuDriver_Extnd12",
                              package="/Game/02_Union/Blueprint/Character/Animation/Menu/ABP_MenuDriver_Extnd12")
        self.scene = write_abp(self.src, asset="ABP_Extnd12_SceneDriver",
                               package="/Game/02_Union/Blueprint/Character/Animation/Scene/ABP_Extnd12_SceneDriver")

    def test_kinds_and_names(self):
        self.assertEqual(aw.detect_kind("ABP_Sonic_Driver"), ("driver", "Sonic"))
        self.assertEqual(aw.detect_kind("ABP_MenuDriver_AiEgp"), ("menu", "AiEgp"))
        self.assertEqual(aw.detect_kind("ABP_AiEgp_SceneDriver.uasset"), ("scene", "AiEgp"))
        self.assertEqual(aw.detect_kind("ABP_MetalSonic"), ("driver", "MetalSonic"))
        with self.assertRaises(aw.SwapError):
            aw.detect_kind("SK_Sonic_Skeleton")
        # Metal Sonic's driver has no _Driver suffix; his Menu/Scene ABPs do follow the pattern
        self.assertEqual(aw.asset_name_for("driver", "AiMet"), "ABP_AiMet")
        self.assertEqual(aw.asset_name_for("scene", "AiMet"), "ABP_AiMet_SceneDriver")
        self.assertEqual(aw.asset_name_for("driver", "AiEgp"), "ABP_AiEgp_Driver")

    def test_swap_follows_the_guide(self):
        a = UAsset.load(self.driver)
        anims_before = [n for n in a.names if "AS_" in n]
        changes = aw.swap(a, "AiEgp", EGGPAWN)
        names = a.names
        self.assertEqual(a.folder_name, "/Game/01_Union/Blueprint/Character/Animation/ABP_AiEgp_Driver")
        self.assertIn("/Game/01_Union/Blueprint/Character/Animation/ABP_AiEgp_Driver", names)
        self.assertIn("Default__ABP_AiEgp_Driver_C", names)
        self.assertIn("ABP_AiEgp_Driver_C", names)
        self.assertIn(EGGPAWN, names)
        self.assertEqual([n for n in names if "AS_" in n], anims_before)   # animation names untouched
        self.assertTrue(any(c.where == "PackageName" for c in changes))
        self.assertEqual(aw.skeleton_path(a), EGGPAWN)

    def test_swap_keep_model(self):
        a = UAsset.load(self.driver)
        model = aw.model_refs(a)
        skel = aw.skeleton_path(a)
        self.assertTrue(model and all("/Mesh/" in m for m in model))
        ch = aw.swap(a, "AiEgp", EGGPAWN, keep_model=True)
        self.assertEqual(a.asset_name, "ABP_AiEgp_Driver")          # the ABP still goes to the new character
        self.assertEqual(aw.skeleton_path(a), skel)                 # but the model's skeleton is kept
        self.assertEqual(aw.model_refs(a), model)
        self.assertNotIn(EGGPAWN, a.names)
        self.assertTrue(any("kept" in c.where for c in ch))
        b = UAsset.from_bytes(*a.to_bytes())
        self.assertEqual(aw.skeleton_path(b), skel)
        self.assertTrue(aw.is_model_name("/Game/01_Union/Asset/Character/Sonic/Mesh/SK_Sonic"))
        self.assertTrue(aw.is_model_name("SK_Sonic_Skeleton"))
        self.assertFalse(aw.is_model_name("AS_Sonic_Idle"))
        self.assertFalse(aw.is_model_name("ABP_Sonic_Driver_C"))

    def test_build_all_three_for_several_targets(self):
        res = aw.build([self.driver, self.menu, self.scene], ["AiEgp", "AiMet"], self.tmp / "out",
                       skeleton=EGGPAWN)
        self.assertFalse([r.error for r in res if r.error])
        rel = sorted(str(r.written.relative_to(self.tmp / "out")).replace("\\", "/") for r in res)
        base = "UNION/Content/01_Union/Blueprint/Character/Animation/"
        self.assertEqual(rel, sorted([
            base + "ABP_AiEgp_Driver.uasset", base + "ABP_AiMet.uasset",
            base + "Menu/ABP_MenuDriver_AiEgp.uasset", base + "Menu/ABP_MenuDriver_AiMet.uasset",
            base + "Scene/ABP_AiEgp_SceneDriver.uasset", base + "Scene/ABP_AiMet_SceneDriver.uasset"]))
        for r in res:
            self.assertTrue(r.written.with_suffix(".uexp").exists())
            self.assertEqual(UAsset.load(r.written).asset_name, r.written.stem)
        # sources untouched
        self.assertEqual(UAsset.load(self.driver).asset_name, "ABP_Extnd12_Character12001_Driver")

    def test_keep_folder_and_skeleton(self):
        a = UAsset.load(self.driver)
        aw.swap(a, "AiSon", skeleton=None, base_folder=None)
        self.assertTrue(a.folder_name.startswith("/Game/02_Union/"))
        self.assertIn("SK_Extnd12_Character12001_Skeleton", a.names)

    def test_bad_inputs(self):
        a = UAsset.load(self.driver)
        with self.assertRaises(aw.SwapError):
            aw.swap(a, "Ai Egp")
        with self.assertRaises(aw.SwapError):
            aw.swap(a, "AiEgp", skeleton="SK_Eggpawn_Skeleton")

    def test_presets(self):
        p = aw.preset_from_name("Ai Eggpawn", EGGPAWN)
        self.assertEqual((p.target, p.name), ("AiEgp", "Ai Eggpawn"))
        p.sources = {"driver": str(self.driver)}
        saved = p.save(self.tmp / "presets" / "eggpawn.json")
        q = aw.load_preset(saved)
        self.assertEqual((q.target, q.skeleton, q.sources), ("AiEgp", EGGPAWN, {"driver": str(self.driver)}))
        (self.tmp / "presets" / "other.json").write_text('{"hello": 1}')
        (self.tmp / "presets" / "broken.json").write_text('{"format": "crossworlds-animswap-preset", "target": ""}')
        found, problems = aw.list_presets([self.tmp / "presets"])
        self.assertEqual([x.target for x in found], ["AiEgp"])
        self.assertEqual(len(problems), 1)
        from_file = aw.preset_from_uasset(self.scene)
        self.assertEqual(from_file.target, "Extnd12")
        self.assertTrue(from_file.skeleton.endswith("SK_Extnd12_Character12001_Skeleton"))
        self.assertEqual(from_file.base_folder, "02_Union")

    def test_find_abps(self):
        (self.src / "SK_Thing.uasset").write_bytes(b"x")
        found = aw.find_abps([self.tmp])
        self.assertEqual({p.name for p in found}, {self.driver.name, self.menu.name, self.scene.name})


class AnimationNameTests(unittest.TestCase):
    """Typing / editing animation names: the AS_ files themselves and the ABP references to them."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        folder = "/Game/06_Union/Asset/Character/Extnd35_Character35002/Animation"
        self.anims = []
        for action in ("select_left", "item_use_back", "emote_special_01"):
            name = f"AS_chr_Extnd35_character35002_{action}"
            self.anims.append(write_abp(self.tmp / "anims", asset=name, package=f"{folder}/{name}",
                                        skeleton="/Game/06_Union/Asset/Character/Extnd35_Character35002/Mesh/"
                                                 "SK_Extnd35_Character35002_Skeleton"))
        self.abp = write_abp(self.tmp / "abp")

    def test_common_part_and_rule(self):
        names = [p.stem for p in self.anims]
        self.assertEqual(aw.common_part(names), "chr_Extnd35_character35002")
        self.assertEqual(aw.common_part(["AS_chr_Extnd35_character35002_select_left"]), "chr_Extnd35_character35002")

    def test_rename_animation_file(self):
        a = UAsset.load(self.anims[0])
        data = a.export_data(0)
        ch = aw.rename_animation(a, "AS_chr_Asuka_select_left", skeleton=EGGPAWN)
        self.assertEqual(a.asset_name, "AS_chr_Asuka_select_left")
        self.assertTrue(a.folder_name.endswith("/Extnd35_Character35002/Animation/AS_chr_Asuka_select_left"))
        self.assertTrue(ch)
        b = UAsset.from_bytes(*a.to_bytes())
        self.assertEqual(b.export_data(0), data)
        self.assertEqual(aw.skeleton_path(b), EGGPAWN)
        # a full path moves it as well
        c = UAsset.load(self.anims[1])
        aw.rename_animation(c, "/Game/01_Union/Asset/Character/Sonic/Animation/AS_Sonic_item_use_back")
        self.assertEqual(c.folder_name, "/Game/01_Union/Asset/Character/Sonic/Animation/AS_Sonic_item_use_back")
        with self.assertRaises(aw.SwapError):
            aw.rename_animation(UAsset.load(self.anims[2]), "has spaces")

    def test_rename_animation_keep_model(self):
        a = UAsset.load(self.anims[0])
        skel = aw.skeleton_path(a)
        aw.rename_animation(a, "AS_chr_Asuka_select_left", skeleton=EGGPAWN, keep_model=True)
        self.assertEqual(a.asset_name, "AS_chr_Asuka_select_left")
        b = UAsset.from_bytes(*a.to_bytes())
        self.assertEqual(aw.skeleton_path(b), skel)
        self.assertIn("SK_Extnd35_Character35002_Skeleton", b.names)
        res = aw.build_animations([(self.anims[1], "AS_chr_Asuka_item_use_back")], self.tmp / "keep",
                                  skeleton=EGGPAWN, keep_model=True)
        self.assertEqual(aw.skeleton_path(UAsset.load(res[0].written)), skel)

    def test_build_animations_and_missing_uexp(self):
        self.anims[2].with_suffix(".uexp").unlink()   # like a file shared without its .uexp
        jobs = [(p, p.stem.replace("chr_Extnd35_character35002", "chr_Asuka")) for p in self.anims]
        res = aw.build_animations(jobs, self.tmp / "out")
        self.assertFalse([r.error for r in res if r.error])
        self.assertEqual(sorted(r.written.name for r in res),
                         sorted(["AS_chr_Asuka_select_left.uasset", "AS_chr_Asuka_item_use_back.uasset",
                                 "AS_chr_Asuka_emote_special_01.uasset"]))
        warned = [r for r in res if r.warning]
        self.assertEqual(len(warned), 1)
        self.assertFalse(warned[0].written.with_suffix(".uexp").exists())
        self.assertTrue(UAsset.load(warned[0].written).missing_uexp)

    def test_abp_references(self):
        a = UAsset.load(self.abp)
        refs = aw.anim_refs(a)
        self.assertEqual([r.name for r in refs], ["AS_Extnd12_Character12001_Idle", "AS_Extnd12_Character12001_Boost"])
        mapping = {refs[0].path: "AS_Asuka_Idle",                                  # by path, name only
                   "AS_Extnd12_Character12001_Boost": "/Game/01_Union/Anim/AS_Asuka_Boost"}  # by name, full path
        ch = aw.swap(a, None, anim_map=mapping)                                     # keep its own character
        self.assertTrue(ch)
        self.assertEqual(a.asset_name, "ABP_Extnd12_Character12001_Driver")
        new = {r.name: r.path for r in aw.anim_refs(UAsset.from_bytes(*a.to_bytes()))}
        self.assertEqual(new["AS_Asuka_Idle"], "/Game/02_Union/Asset/Character/Extnd12/Anim/AS_Asuka_Idle")
        self.assertEqual(new["AS_Asuka_Boost"], "/Game/01_Union/Anim/AS_Asuka_Boost")

    def test_preset_keeps_animation_renames(self):
        p = aw.Preset(name="Asuka", target="AiEgp",
                      animations=[{"from": "AS_a", "to": "AS_b", "file": str(self.anims[0])}, {"from": "", "to": "x"}])
        q = aw.load_preset(p.save(self.tmp / "asuka.json"))
        self.assertEqual(q.animations, [{"from": "AS_a", "to": "AS_b", "file": str(self.anims[0])}])
        self.assertFalse(q.keep_model)
        p.keep_model = True
        self.assertTrue(aw.load_preset(p.save(self.tmp / "asuka2.json")).keep_model)


class RetocTests(unittest.TestCase):
    def test_command_and_version_guess(self):
        self.assertEqual(retoc.version_from_engines(["UE5.2", "UE5.3", "UE5.4"]), "UE5_4")
        cmd = retoc.pack_command(Path("retoc.exe"), Path("stage"), Path("out/My_P.utoc"), "UE5_4", "--foo")
        self.assertEqual(cmd[1:], ["--foo", "to-zen", "--version", "UE5_4", "stage", str(Path("out/My_P.utoc"))])
        with self.assertRaises(retoc.RetocError):
            retoc.pack_command(Path("r"), Path("s"), Path("o.utoc"), "", "")


if __name__ == "__main__":
    unittest.main()
