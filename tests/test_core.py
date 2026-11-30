"""Offline tests for the ported core: content store, instances, deploy, updates, packs."""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bluestar import games, launcher  # noqa: E402
from bluestar.api import gamebanana as gb  # noqa: E402
from bluestar.error import ContentError, InputError  # noqa: E402
from bluestar.state import State  # noqa: E402


def pak(stem: str, folder: str = "", data: str = "p") -> dict:
    """A UE pak set (.pak + .ucas + .utoc), optionally inside a folder."""
    pre = f"{folder}/" if folder else ""
    return {f"{pre}{stem}.pak": data, f"{pre}{stem}.ucas": "c", f"{pre}{stem}.utoc": "t"}


def folder_mod(name: str, ini: str = "v1", extra: dict | None = None) -> dict:
    """A Blue Star style mod folder: mod.ini (text, copied) + a pak set (binary, hard-linked)."""
    return {f"{name}/mod.ini": f"[Main]\nName={name}\n; {ini}\n", **pak(f"{name}_P", name), **(extra or {})}


def zip_bytes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class FakeGameBanana:
    """Stands in for the network: mods[id] = list of (file_id, date, files_dict)."""

    def __init__(self):
        self.mods: dict[int, dict] = {}
        self.downloads: list[int] = []

    def add(self, mod_id, name, versions):
        self.mods[mod_id] = {"name": name, "versions": versions}

    def profile(self, mod_id, model="Mod"):
        if int(mod_id) not in self.mods:
            raise gb.GameBananaError("GameBanana returned HTTP 404")
        m = self.mods[int(mod_id)]
        return {
            "_idRow": mod_id, "_sName": m["name"], "_aSubmitter": {"_sName": "author"},
            "_aGame": {"_idRow": 21640}, "_aCategory": {"_sName": "Skins"},
            "_aFiles": [{"_idRow": v[0], "_sFile": v[3] if len(v) > 3 else f"{m['name']}_{v[0]}.zip",
                         "_tsDateAdded": v[1]} for v in m["versions"]],
        }

    def download(self, file, dest_dir, progress=None, cancel=None, chunk=0):
        self.downloads.append(file.id)
        for m in self.mods.values():
            for v in m["versions"]:
                fid, files = v[0], v[2]
                if fid == file.id:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    p = dest_dir / file.filename
                    p.write_bytes(zip_bytes(files))
                    if progress:
                        progress(1, 1)
                    return p
        raise gb.GameBananaError("no such file")


class CoreTest(unittest.TestCase):
    """A fake Sonic Racing: CrossWorlds install + fake GameBanana."""

    def setUp(self):
        games.set_active("crossworlds")
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.game = self.root / "steamapps" / "common" / "SonicRacingCrossWorlds"
        paks = self.game / "UNION" / "Content" / "Paks"
        paks.mkdir(parents=True)
        (paks / "pakchunk0-Windows.pak").write_text("base game")
        self.custom = paks / "~mods"
        self.custom.mkdir()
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
        self.state = self.new_state()

    def new_state(self):
        st = State(self.root / "home")
        st.set_game_path(self.game)
        st.startup()
        st.settings.load_order_prefix = False   # most tests check plain deployed names
        return st

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.state.db.close()
        self.tmp.cleanup()

    @property
    def im(self):
        return self.state.instances

    def install(self, instance_id, mod_id, file_index=-1):
        d = self.state.cache.details(mod_id)
        f = sorted(d.files, key=lambda f: f.date_added)[file_index]
        return self.im.install_gamebanana(instance_id, d, f)

    def local_zip(self, name, files):
        p = self.root / f"{name}.zip"
        p.write_bytes(zip_bytes(files))
        return p


GUN = ["Gun_P.pak", "Gun_P.ucas", "Gun_P.utoc"]


class InstanceTests(CoreTest):
    def test_startup_creates_applied_instance(self):
        insts = self.im.list()
        self.assertEqual(len(insts), 1)
        self.assertTrue(insts[0].applied)

    def test_install_deploys_and_hardlinks(self):
        self.gb.add(1, "Shadow", [(11, 100, folder_mod("Shadow"))])
        inst = self.im.list()[0]
        item = self.install(inst.id, 1)
        self.assertEqual(item.deployed_names, ["Shadow"])
        deployed = self.custom / "Shadow" / "Shadow_P.pak"
        self.assertTrue(deployed.is_file())
        stored = self.state.store.get(item.stored_file_id)
        src = stored.entry_path("Shadow") / "Shadow_P.pak"
        self.assertEqual(os.stat(src).st_ino, os.stat(deployed).st_ino, "binary files are hard links")
        self.assertNotEqual(os.stat(stored.entry_path("Shadow") / "mod.ini").st_ino,
                            os.stat(self.custom / "Shadow" / "mod.ini").st_ino, "text files are copies")

    def test_store_reuse_between_instances(self):
        self.gb.add(1, "Skin", [(11, 100, folder_mod("Skin"))])
        a = self.im.list()[0]
        b = self.im.create("Race night")
        self.install(a.id, 1)
        self.install(b.id, 1)
        self.assertEqual(self.gb.downloads, [11], "second install reuses the content store")
        self.assertFalse(self.im.content(b.id)[0].deployed_names, "b isn't applied")

    def test_switch_instances(self):
        self.gb.add(1, "Skin", [(11, 100, folder_mod("Skin"))])
        self.gb.add(2, "Gun", [(21, 100, pak("Gun_P"))])
        a = self.im.list()[0]
        b = self.im.create("Other")
        self.install(a.id, 1)
        self.install(b.id, 2)
        self.assertTrue((self.custom / "Skin").is_dir())
        self.assertFalse((self.custom / "Gun_P.pak").exists())
        self.assertEqual(self.im.apply(b.id), [])
        self.assertFalse((self.custom / "Skin").exists())
        self.assertTrue((self.custom / "Gun_P.pak").is_file())
        self.im.apply(a.id)
        self.assertTrue((self.custom / "Skin").is_dir())
        self.assertFalse((self.custom / "Gun_P.pak").exists())

    def test_local_edits_survive_switching(self):
        # a folder put into ~mods by hand (no mod.ini) and adopted is deployed as-is, so edits are tracked
        (self.custom / "Skin").mkdir()
        (self.custom / "Skin" / "settings.cfg").write_text("orig")
        (self.custom / "Skin" / "Skin_P.pak").write_text("p")
        a = self.im.list()[0]
        b = self.im.create("Other")
        item = self.im.adopt("Skin", a.id)
        stored_before = self.im.entry(item.id).stored_file_id
        (self.custom / "Skin" / "settings.cfg").write_text("my tweak")
        (self.custom / "Skin" / "notes.txt").write_text("new")
        self.im.apply(b.id)
        self.assertFalse((self.custom / "Skin").exists())
        self.assertTrue(self.im.entry(item.id).modified_locally)
        self.im.apply(a.id)
        self.assertEqual((self.custom / "Skin" / "settings.cfg").read_text(), "my tweak")
        self.assertTrue((self.custom / "Skin" / "notes.txt").exists())
        # the stored original is untouched
        orig = self.state.store.get(stored_before)
        self.assertEqual((orig.entry_path("Skin") / "settings.cfg").read_text(), "orig")

    def test_toggle_and_remove(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P"))])
        inst = self.im.list()[0]
        item = self.install(inst.id, 1)
        self.assertEqual(sorted(item.deployed_names), GUN)
        self.im.set_enabled(item.id, False)
        self.assertFalse((self.custom / "Gun_P.pak").exists())
        self.im.set_enabled(item.id, True)
        self.assertTrue((self.custom / "Gun_P.pak").exists())
        self.im.remove_content(item.id)
        self.assertFalse((self.custom / "Gun_P.pak").exists())
        self.assertEqual(self.im.content(inst.id), [])
        count, _ = self.state.store.collect_garbage()
        self.assertEqual(count, 1)

    def test_name_conflict_with_user_file(self):
        (self.custom / "Pack_P.pak").write_text("user's own")
        self.gb.add(1, "Pack", [(31, 100, pak("Pack_P"))])
        item = self.install(self.im.list()[0].id, 1)
        self.assertEqual(sorted(item.deployed_names), ["2_Pack_P.pak", "2_Pack_P.ucas", "2_Pack_P.utoc"])
        self.assertEqual((self.custom / "Pack_P.pak").read_text(), "user's own")

    def test_updates_and_freeze(self):
        self.gb.add(1, "Skin", [(11, 100, pak("Skin_P", data="v1"))])
        inst = self.im.list()[0]
        item = self.install(inst.id, 1)
        self.gb.mods[1]["versions"].append((12, 200, pak("Skin_P", data="v2")))
        updates, errors = self.im.check_updates(inst.id)
        self.assertEqual([u.id for u in updates], [item.id])
        self.assertEqual(self.im.get(inst.id).update_count, 1)

        self.im.set_frozen(item.id, True)
        with self.assertRaises(InputError):
            self.im.update(item.id)
        self.assertEqual(self.im.check_updates(inst.id)[0], [])
        self.im.set_frozen(item.id, False)

        new = self.im.update(item.id)
        self.assertEqual(new.version_id, 12)
        self.assertFalse(new.has_update)
        self.assertEqual((self.custom / "Skin_P.pak").read_text(), "v2")

    def test_update_all_parallel(self):
        for mid in (1, 2, 3):
            self.gb.add(mid, f"M{mid}", [(mid * 10, 100, pak(f"M{mid}_P", data="1"))])
        inst = self.im.list()[0]
        for mid in (1, 2, 3):
            self.install(inst.id, mid)
        for mid in (1, 2, 3):
            self.gb.mods[mid]["versions"].append((mid * 10 + 1, 200, pak(f"M{mid}_P", data="2")))
        self.im.check_updates(inst.id)
        self.assertEqual(self.im.update_all(inst.id), [])
        self.assertEqual(sorted(i.version_id for i in self.im.content(inst.id)), [11, 21, 31])
        self.assertEqual((self.custom / "M2_P.pak").read_text(), "2")

    def test_unmanaged_adopt(self):
        (self.custom / "MySkin").mkdir()
        (self.custom / "MySkin" / "mod.ini").write_text("[Main]")
        (self.custom / "MySkin" / "MySkin_P.pak").write_text("p")
        self.assertEqual([u["name"] for u in self.im.unmanaged()], ["MySkin"])
        inst = self.im.list()[0]
        item = self.im.adopt("MySkin", inst.id)
        self.assertEqual(item.deployed_names, ["MySkin"])
        self.assertEqual(self.im.unmanaged(), [])
        other = self.im.create("Vanilla")
        self.im.apply(other.id)
        self.assertFalse((self.custom / "MySkin").exists())

    def test_remove_applied_instance(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P"))])
        inst = self.im.list()[0]
        self.install(inst.id, 1)
        self.im.remove(inst.id)
        self.assertFalse((self.custom / "Gun_P.pak").exists())
        self.assertEqual(self.im.applied_id, "")

    def test_duplicate(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P"))])
        inst = self.im.list()[0]
        self.install(inst.id, 1)
        dup = self.im.duplicate(inst.id)
        self.assertEqual(dup.content_count, 1)
        self.assertEqual(self.gb.downloads, [21])

    def test_pack_roundtrip(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P")), (22, 200, pak("Gun_P", data="v2"))])
        self.gb.add(2, "Skin", [(31, 100, folder_mod("Skin"))])
        inst = self.im.list()[0]
        self.install(inst.id, 1, file_index=0)
        h = self.install(inst.id, 2)
        self.im.set_enabled(h.id, False)
        self.im.install_local(inst.id, self.local_zip("mine", pak("Mine_P")), "Mine")
        path = self.root / "out.cwpack"
        self.assertEqual(self.im.export_pack(inst.id, path), 1)
        new, errors = self.im.import_pack(path, "Imported")
        self.assertEqual(errors, [])
        items = {i.title: i for i in self.im.content(new.id)}
        self.assertEqual(items["Gun"].version_id, 21)
        self.assertFalse(items["Skin"].enabled)
        self.assertNotIn("Mine", items)

    def test_missing_files_are_repaired_on_apply(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P"))])
        inst = self.im.list()[0]
        self.install(inst.id, 1)
        (self.custom / "Gun_P.pak").unlink()
        self.im.apply(inst.id)
        self.assertTrue((self.custom / "Gun_P.pak").exists())

    def test_persistence(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P"))])
        inst = self.im.list()[0]
        self.install(inst.id, 1)
        self.state.db.close()
        self.state = State(self.root / "home")
        self.assertEqual(self.state.instances.list()[0].content_count, 1)
        self.assertEqual(self.state.instances.applied_id, inst.id)

    def test_nothing_installable(self):
        with self.assertRaises(ContentError):
            self.im.install_local(self.im.list()[0].id, self.local_zip("bad", {"readme.txt": "x"}), "Bad")

    def test_zip_slip_blocked(self):
        with self.assertRaises(ContentError):
            self.im.install_local(self.im.list()[0].id, self.local_zip("evil", {"../../x/Evil_P.pak": "x"}), "E")
        self.assertFalse((self.root / "x").exists())


class MultiInstallTests(CoreTest):
    def test_install_many_parallel(self):
        for mid in (1, 2, 3):
            self.gb.add(mid, f"M{mid}", [(mid * 10, 100, pak(f"M{mid}_P"))])
        inst = self.im.list()[0]
        details, errors = self.im.resolve_many([("Mod", 1), ("Mod", 2), ("Mod", 3), ("Mod", 99)])
        self.assertEqual([d.name for d in details], ["M1", "M2", "M3"])
        self.assertEqual(len(errors), 1)
        items, errors = self.im.install_many(inst.id, [(d, d.latest_file) for d in details])
        self.assertEqual(errors, [])
        self.assertEqual(len(items), 3)
        for mid in (1, 2, 3):
            self.assertTrue((self.custom / f"M{mid}_P.pak").exists())

    def test_voice_packs_multi_file_and_per_file_updates(self):
        self.gb.add(7, "Racer Voices", [
            (71, 100, pak("ShadowVO_P", data="s1"), "Shadow_Voice_v1.zip"),
            (72, 100, pak("AmyVO_P", data="a1"), "Amy_Voice_v1.zip"),
            (73, 100, pak("TailsVO_P", data="t1"), "Tails_Voice_v1.zip"),
        ])
        inst = self.im.list()[0]
        d = self.state.cache.details(7, "Mod")
        pick = [f for f in d.files if f.id in (71, 72)]
        items, errors = self.im.install_many(inst.id, [(d, f) for f in pick])
        self.assertEqual(errors, [])
        self.assertEqual(sorted(i.version_id for i in self.im.content(inst.id)), [71, 72])
        self.assertTrue((self.custom / "ShadowVO_P.pak").is_file())
        self.assertTrue((self.custom / "AmyVO_P.pak").is_file())

        # adding a third file later keeps the other two
        self.im.install_gamebanana(inst.id, d, next(f for f in d.files if f.id == 73), keep_siblings=True)
        self.assertEqual(len(self.im.content(inst.id)), 3)

        # only the Shadow pack gets a new version -> only that entry is outdated
        self.gb.mods[7]["versions"].append((74, 200, pak("ShadowVO_P", data="s2"), "Shadow_Voice_v2.zip"))
        updates, _ = self.im.check_updates(inst.id)
        self.assertEqual([u.version_id for u in updates], [71])
        self.assertEqual(self.im.update_all(inst.id), [])
        ids = sorted(i.version_id for i in self.im.content(inst.id))
        self.assertEqual(ids, [72, 73, 74])
        self.assertEqual((self.custom / "ShadowVO_P.pak").read_text(), "s2")

    def test_sound_section(self):
        self.gb.add(8, "Boost sound", [(81, 100, pak("Boost_P"))])
        inst = self.im.list()[0]
        d = self.state.cache.details(8, "Sound")
        self.assertEqual(d.model, "Sound")
        item = self.im.install_gamebanana(inst.id, d, d.latest_file)
        self.assertEqual(item.project_key, "Sound:8")
        self.assertTrue((self.custom / "Boost_P.pak").exists())

    def test_single_file_mod_still_replaced_on_reinstall(self):
        self.gb.add(1, "Gun", [(21, 100, pak("Gun_P", data="1")), (22, 200, pak("Gun_P", data="2"))])
        inst = self.im.list()[0]
        d = self.state.cache.details(1)
        self.im.install_gamebanana(inst.id, d, d.files[0])
        self.im.install_gamebanana(inst.id, d, d.files[1])
        self.assertEqual([i.version_id for i in self.im.content(inst.id)], [22])


if __name__ == "__main__":
    unittest.main()
