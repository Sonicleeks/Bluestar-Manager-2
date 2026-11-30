"""Sonic Racing: CrossWorlds profile: UE .pak/.ucas/.utoc layout, ~mods deployment, packs."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_core import FakeGameBanana  # noqa: E402
from bluestar import games, launcher  # noqa: E402
from bluestar.api import gamebanana as gb  # noqa: E402
from bluestar.error import ContentError, InputError  # noqa: E402
from bluestar.state import State  # noqa: E402


def ue_mod(stem: str, folder: str = "") -> dict:
    pre = f"{folder}/" if folder else ""
    return {f"{pre}{stem}.pak": "p", f"{pre}{stem}.ucas": "c", f"{pre}{stem}.utoc": "t"}


class CrossWorldsBase(unittest.TestCase):
    """Fake SonicRacingCrossWorlds install + fake GameBanana (no tests of its own)."""

    def setUp(self):
        self.prev = games.active().key
        games.set_active("crossworlds")
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.game = self.root / "steamapps" / "common" / "SonicRacingCrossWorlds"
        (self.game / "UNION" / "Content" / "Paks").mkdir(parents=True)
        (self.game / "UNION" / "Content" / "Paks" / "pakchunk0-Windows.pak").write_text("base game")
        self.mods = self.game / "UNION" / "Content" / "Paks" / "~mods"
        self.gb = FakeGameBanana()
        self.patches = [
            mock.patch.object(gb, "get_profile_raw", self.gb.profile),
            mock.patch.object(gb, "download_file", self.gb.download),
            mock.patch.object(launcher, "is_game_running", lambda: False),
            mock.patch.object(launcher, "find_game", lambda: None),
            mock.patch.object(launcher, "launch_game", lambda args="": None),
        ]
        for p in self.patches:
            p.start()
        self.state = State(self.root / "home")
        self.state.set_game_path(self.game / "UNION")  # a folder inside the game is accepted too
        self.state.startup()
        self.state.settings.load_order_prefix = False   # most tests check plain deployed names
        self.im = self.state.instances

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.state.db.close()
        self.tmp.cleanup()
        games.set_active(self.prev)

    def install(self, inst, mod_id):
        d = self.state.cache.details(mod_id)
        return self.im.install_gamebanana(inst, d, d.latest_file)


class CrossWorldsTests(CrossWorldsBase):
    def test_profile_paths(self):
        self.assertEqual(self.state.game_root(), self.game)
        self.assertEqual(self.state.mods_dir(), self.mods)
        store = games.active().store_dir(self.game)
        self.assertEqual(store, self.game / ".crossworlds_mm_store")
        self.assertNotIn("Paks", store.parts, "UE mounts anything under Paks, so the store must live outside it")

    def test_pak_set_installs_flat_into_mods(self):
        self.gb.add(1, "Shadow Skin", [(11, 100, {"Shadow Skin/~mods/ShadowSkin_P.pak": "p",
                                                  "Shadow Skin/~mods/ShadowSkin_P.ucas": "c",
                                                  "Shadow Skin/~mods/ShadowSkin_P.utoc": "t",
                                                  "Shadow Skin/readme.txt": "hi"})])
        item = self.install(self.im.list()[0].id, 1)
        self.assertEqual(sorted(item.deployed_names), ["ShadowSkin_P.pak", "ShadowSkin_P.ucas", "ShadowSkin_P.utoc"])
        for ext in ("pak", "ucas", "utoc"):
            self.assertTrue((self.mods / f"ShadowSkin_P.{ext}").is_file())
        self.assertFalse((self.mods / "readme.txt").exists())

    def test_name_clash_keeps_set_together_and_P_suffix(self):
        self.mods.mkdir(parents=True)
        (self.mods / "Music_P.pak").write_text("user's own")
        self.gb.add(2, "Music", [(21, 100, ue_mod("Music_P"))])
        item = self.install(self.im.list()[0].id, 2)
        self.assertEqual(sorted(item.deployed_names), ["2_Music_P.pak", "2_Music_P.ucas", "2_Music_P.utoc"])
        self.assertEqual((self.mods / "Music_P.pak").read_text(), "user's own")

    def test_alternative_versions_only_first_folder(self):
        files = {**ue_mod("Kart_P", "Option A - Blue"), **ue_mod("Kart_P", "Option B - Red")}
        self.gb.add(3, "Kart", [(31, 100, files)])
        item = self.install(self.im.list()[0].id, 3)
        self.assertEqual(len(item.deployed_names), 3)

    def test_switch_instances(self):
        self.gb.add(1, "A", [(11, 100, ue_mod("A_P"))])
        self.gb.add(2, "B", [(21, 100, ue_mod("B_P"))])
        a = self.im.list()[0]
        b = self.im.create("Other")
        self.install(a.id, 1)
        self.install(b.id, 2)
        self.im.apply(b.id)
        self.assertFalse((self.mods / "A_P.pak").exists())
        self.assertTrue((self.mods / "B_P.pak").exists())
        self.assertTrue((self.game / "UNION" / "Content" / "Paks" / "pakchunk0-Windows.pak").exists())

    def test_not_a_pak_mod(self):
        self.gb.add(4, "Loose sound", [(41, 100, {"voice.wav": "w"})])
        with self.assertRaises(ContentError) as cm:
            self.install(self.im.list()[0].id, 4)
        self.assertIn(".pak", str(cm.exception))

    def test_utoc_without_pak_rejected(self):
        self.gb.add(5, "Broken", [(51, 100, {"X_P.utoc": "t", "X_P.ucas": "c"})])
        with self.assertRaises(ContentError):
            self.install(self.im.list()[0].id, 5)

    def test_batch_install_and_sounds(self):
        for mid in (1, 2, 3):
            self.gb.add(mid, f"M{mid}", [(mid * 10, 100, ue_mod(f"M{mid}_P"))])
        details, _ = self.im.resolve_many([("Mod", 1), ("Sound", 2), ("Mod", 3)])
        items, errors = self.im.install_many(self.im.list()[0].id, [(d, d.latest_file) for d in details])
        self.assertEqual(errors, [])
        self.assertEqual(len(list(self.mods.glob("*.pak"))), 3)

    def test_unmanaged_pak_adopt(self):
        self.mods.mkdir(parents=True)
        (self.mods / "Manual_P.pak").write_text("p")
        names = [u["name"] for u in self.im.unmanaged()]
        self.assertEqual(names, ["Manual_P.pak"])
        self.im.adopt("Manual_P.pak", self.im.list()[0].id)
        self.assertEqual(self.im.unmanaged(), [])

    def test_pack_is_tagged_with_game(self):
        self.gb.add(1, "A", [(11, 100, ue_mod("A_P"))])
        inst = self.im.list()[0]
        self.install(inst.id, 1)
        path = self.root / "out.cwpack"
        self.im.export_pack(inst.id, path)
        self.assertEqual(json.loads(path.read_text())["game"], "crossworlds")
        other = self.root / "other.pack"
        other.write_text(json.dumps({"format": "bluestar-pack", "game": "othergame", "content": []}))
        with self.assertRaises(InputError):
            self.im.import_pack(other)

    def test_data_folder_is_crossworlds(self):
        from bluestar.state.dirs import default_settings_dir
        with mock.patch.dict("os.environ", {"BLUESTAR_HOME": ""}):
            self.assertIn("crossworlds", str(default_settings_dir()).lower())


if __name__ == "__main__":
    unittest.main()
