"""Mod priority / load order: ordering, the 001- name prefixes per game, and text-merge precedence."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_crossworlds import CrossWorldsBase, ue_mod  # noqa: E402
from test_cw_modini import make_locres_bytes  # noqa: E402
from bluestar.cw import locres, pak, text  # noqa: E402


def text_mod(name, value):
    return {f"{name}/mod.ini": f"[Main]\nName={name}\n",
            f"{name}/mod.json": json.dumps([{"Language": "en", "Namespace": "UI", "Key": "Start", "Value": value}]),
            **ue_mod(f"{name}_P", name)}


class CrossWorldsLoadOrder(CrossWorldsBase):
    def setUp(self):
        super().setUp()
        self.state.settings.load_order_prefix = True
        self.inst = self.im.list()[0].id
        self.im.apply(self.inst)
        self.gb.add(1, "Alpha", [(11, 100, ue_mod("Alpha_P"))])
        self.gb.add(2, "Beta", [(21, 100, ue_mod("Beta_P"))])

    def names(self):
        return sorted(p.name for p in self.mods.iterdir())

    def test_new_mods_go_on_top_and_win(self):
        a = self.install(self.inst, 1)
        b = self.install(self.inst, 2)
        self.assertEqual([i.title for i in self.im.content(self.inst)], ["Beta", "Alpha"])
        # Unreal: the alphabetically later file wins, so the top mod gets the highest number
        self.assertIn("002-Beta_P.pak", self.names())
        self.assertIn("001-Alpha_P.utoc", self.names())
        self.im.move([a.id], "top")
        self.assertEqual([i.title for i in self.im.content(self.inst)], ["Alpha", "Beta"])
        self.assertIn("002-Alpha_P.pak", self.names())
        self.assertIn("001-Beta_P.ucas", self.names())
        self.assertNotIn("002-Beta_P.pak", self.names())
        self.im.move([a.id], +1)                                  # down one
        self.assertEqual([i.title for i in self.im.content(self.inst)], ["Beta", "Alpha"])
        self.assertEqual(self.im.move([a.id], +1), [])            # already at the bottom: nothing to do
        self.im.set_order(self.inst, [a.id, b.id])
        self.assertIn("002-Alpha_P.pak", self.names())
        # turning prefixes off renames back on the next apply
        self.state.settings.load_order_prefix = False
        self.im.apply(self.inst)
        self.assertIn("Alpha_P.pak", self.names())
        self.assertFalse([n for n in self.names() if n[:3].isdigit()])

    def test_text_merge_follows_priority(self):
        base = self.root / "base" / "en"
        base.mkdir(parents=True)
        (base / "Game.locres").write_bytes(make_locres_bytes())
        self.state.settings.text_base_dir = str(base.parent)
        self.gb.add(3, "TextA", [(31, 100, text_mod("TextA", "From A"))])
        self.gb.add(4, "TextB", [(41, 100, text_mod("TextB", "From B"))])
        a = self.install(self.inst, 3)
        self.install(self.inst, 4)

        def start():
            _, files = pak.read_pak(self.mods / text.PAK_FOLDER / text.PAK_NAME)
            return locres.Locres.from_bytes(files["UNION/Content/Localization/Game/en/Game.locres"]).get("UI", "Start")

        self.assertEqual(start(), "From B")          # B is on top
        self.im.move([a.id], "top")
        self.assertEqual(start(), "From A")
        self.assertTrue((self.mods / "002-TextA").is_dir())   # mod.ini folders get the prefix too


if __name__ == "__main__":
    unittest.main()
