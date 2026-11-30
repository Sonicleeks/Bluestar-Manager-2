"""Folder scanning for .pak sets, custom mods folder, and batch install/update from links."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_crossworlds import CrossWorldsBase, ue_mod  # noqa: E402
from bluestar import scanner  # noqa: E402
from bluestar.api import gamebanana as gb  # noqa: E402


def touch(p: Path, text: str = "x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


class ParseLinks(unittest.TestCase):
    def test_parse_many(self):
        text = """Check these out:
        https://gamebanana.com/mods/624953 and https://gamebanana.com/sounds/1234
        https://gamebanana.com/mods/624953   (duplicate)
        555001
        not a link 12
        """
        self.assertEqual(gb.parse_mod_refs(text), [("Mod", 624953), ("Sound", 1234), ("Mod", 555001)])


class CrossWorldsScan(CrossWorldsBase):
    def test_scan_reads_pak_sets(self):
        dl = self.root / "Downloads"
        for ext in ("pak", "ucas", "utoc"):
            touch(dl / "skins" / f"Shadow_P.{ext}")
        touch(dl / "music" / "Theme_P.pak")                 # pak-only mod (old style)
        touch(dl / "broken" / "Half_P.ucas")                # no .pak -> ignored
        touch(dl / "zips" / "Pack.zip")
        touch(dl / "readme.txt")
        found = scanner.scan([dl], self.state.mods_dir())
        names = {(m.name, m.kind) for m in found}
        self.assertEqual(names, {("Shadow_P", "pak"), ("Theme_P", "pak"), ("Pack", "archive")})
        shadow = next(m for m in found if m.name == "Shadow_P")
        self.assertEqual(shadow.parts, ["pak", "ucas", "utoc"])
        self.assertTrue(shadow.complete)
        only = scanner.scan([dl], include_archives=False)
        self.assertNotIn("archive", {m.kind for m in only})

    def test_scan_by_mod_folder(self):
        dl = self.root / "Downloads"
        for ext in ("pak", "ucas", "utoc"):                       # a Blue Star mod: mod.ini + options
            touch(dl / "Super Shadow" / "Models" / f"Shadow_P.{ext}")
            touch(dl / "Super Shadow" / "Models" / f"ShadowAlt_P.{ext}")
        touch(dl / "Super Shadow" / "mod.ini", "[Main]\nName=Super Shadow\n")
        touch(dl / "Packs" / "Music" / "Theme_P.pak")             # plain folder, no mod.ini
        touch(dl / "Packs" / "Music" / "Theme_P.ucas")            # (incomplete: no .utoc)
        touch(dl / "Loose_P.pak")                                  # right in the scanned folder: stays a set
        touch(dl / "zips" / "Pack.zip")
        found = scanner.scan([dl], self.state.mods_dir(), by_folder=True)
        by = {m.name: m for m in found}
        self.assertEqual(by["Super Shadow"].kind, "folder")
        self.assertEqual(by["Super Shadow"].sets, 2)
        self.assertIn("mod.ini", by["Super Shadow"].parts)
        self.assertTrue(by["Super Shadow"].complete)
        self.assertEqual(by["Packs"].kind, "folder")
        self.assertFalse(by["Packs"].complete)                     # flags the incomplete set inside
        self.assertEqual(by["Loose_P"].kind, "pak")
        self.assertEqual(by["Pack"].kind, "archive")
        self.assertNotIn("Shadow_P", by)                           # no separate sets in folder mode
        flat = {m.name for m in scanner.scan([dl], self.state.mods_dir())}
        self.assertTrue({"Shadow_P", "ShadowAlt_P", "Theme_P", "Loose_P"} <= flat)

        inst = self.im.list()[0]
        item = self.im.install_local_folder(inst.id, by["Super Shadow"].folder)
        self.assertEqual(item.title, "Super Shadow")
        self.im.apply(inst.id)
        mods = self.state.mods_dir()
        self.assertTrue(list(mods.rglob("mod.ini")), "the whole folder went in, mod.ini included")
        self.assertTrue(list(mods.rglob("Shadow_P.pak")))
        again = self.im.install_local_folder(inst.id, by["Super Shadow"].folder)
        self.assertEqual(again.id, item.id, "same folder -> same entry")

    def test_add_found_set_to_instance(self):
        dl = self.root / "Downloads"
        files = [touch(dl / f"Shadow_P.{e}") for e in ("pak", "ucas", "utoc")]
        inst = self.im.list()[0]
        item = self.im.install_local_files(inst.id, files, "Shadow")
        self.assertEqual(sorted(item.deployed_names), ["Shadow_P.pak", "Shadow_P.ucas", "Shadow_P.utoc"])
        self.assertTrue(all(f.exists() for f in files), "the originals stay where they were")
        again = self.im.install_local_files(inst.id, files, "Shadow")
        self.assertEqual(again.id, item.id, "same files -> same entry, not a duplicate")

    def test_custom_mods_folder_moves_applied_mods(self):
        self.gb.add(1, "A", [(11, 100, ue_mod("A_P"))])
        inst = self.im.list()[0]
        d = self.state.cache.details(1)
        self.im.install_gamebanana(inst.id, d, d.latest_file)
        self.assertTrue((self.mods / "A_P.pak").exists())
        custom = self.root / "MyMods"
        self.state.set_mods_dir(custom)
        self.assertFalse((self.mods / "A_P.pak").exists())
        self.assertTrue((custom / "A_P.pak").exists())
        self.state.set_mods_dir("")
        self.assertTrue((self.mods / "A_P.pak").exists())
        self.assertFalse((custom / "A_P.pak").exists())

    def test_links_install_and_update(self):
        self.gb.add(1, "A", [(11, 100, ue_mod("A_P"))])
        self.gb.add(2, "B", [(21, 100, ue_mod("B_P"))])
        self.gb.add(3, "C", [(31, 100, ue_mod("C_P"))])
        inst = self.im.list()[0]
        d = self.state.cache.details(1)
        a = self.im.install_gamebanana(inst.id, d, d.latest_file)
        d3 = self.state.cache.details(3)
        c = self.im.install_gamebanana(inst.id, d3, d3.latest_file)
        self.im.set_frozen(c.id, True)
        self.gb.mods[1]["versions"].append((12, 200, ue_mod("A_P")))
        self.gb.mods[3]["versions"].append((32, 200, ue_mod("C_P")))
        links = ("https://gamebanana.com/mods/1\nhttps://gamebanana.com/mods/2\n"
                 "https://gamebanana.com/mods/3\nhttps://gamebanana.com/mods/99")
        rep = self.im.apply_links(inst.id, links)
        self.assertEqual(rep["updated"], ["A"])
        self.assertEqual(rep["installed"], ["B"])
        self.assertEqual(rep["skipped"], ["C: frozen"])
        self.assertEqual(len(rep["errors"]), 1)
        self.assertEqual(self.im.entry(a.id).version_id, 12)
        rep = self.im.apply_links(inst.id, links, install_new=False)
        self.assertEqual(sorted(rep["current"]), ["A", "B"])

    def test_links_update_only_skips_new(self):
        self.gb.add(2, "B", [(21, 100, ue_mod("B_P"))])
        rep = self.im.apply_links(self.im.list()[0].id, "gamebanana.com/mods/2", install_new=False)
        self.assertEqual(rep["skipped"], ["B: not in this instance"])
        self.assertEqual(self.im.content(self.im.list()[0].id), [])


if __name__ == "__main__":
    unittest.main()
