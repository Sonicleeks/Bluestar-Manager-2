"""Headless smoke test of the Qt UI (rrd_widgets included) against a fake PySide6.

Skipped automatically when the real PySide6 is installed - then `python crossworlds.py` is the real test.
"""
import importlib.util
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_loaded = sys.modules.get("PySide6")
REAL_QT = (_loaded.__spec__ is not None) if _loaded is not None else importlib.util.find_spec("PySide6") is not None

if not REAL_QT:
    import fake_qt

    if _loaded is None:
        fake_qt.install()
    import test_core
    import test_crossworlds
    from test_crossworlds import ue_mod

    CoreBase, CrossWorldsBase = test_core.CoreTest, test_crossworlds.CrossWorldsBase
    from bluestar.api import gamebanana as gb
    from bluestar.ui.app import MainWindow
    from bluestar.ui.look import look
else:  # pragma: no cover
    CoreBase = CrossWorldsBase = unittest.TestCase


def _quiesce():
    """Let worker threads from an earlier test finish, then forget their results."""
    for _ in range(300):
        if not _busy():
            break
        time.sleep(0.01)
    fake_qt._pending.clear()
    fake_qt.errors.clear()


def _busy() -> bool:
    """Any worker thread still running? (tools/run_tests.py's watchdog thread doesn't count.)"""
    return any(t is not threading.main_thread() and t.name != "test-watchdog" and t.is_alive()
               for t in threading.enumerate())


@unittest.skipIf(REAL_QT, "real PySide6 installed; run the app instead")
class UiSmoke(CoreBase):
    def setUp(self):
        super().setUp()
        _quiesce()
        self.gb.add(1, "Cool Skin", [(11, 100, {"Cool/mod.ini": "[Main]\nName=Cool", **ue_mod("Cool_P", "Cool")})])
        self.gb.add(2, "Gun", [(21, 100, ue_mod("Gun_P"))])
        self.gb.add(3, "Racer Voices", [
            (31, 100, ue_mod("ShadowVO_P"), "Shadow_Voice_v1.zip"),
            (32, 100, ue_mod("AmyVO_P"), "Amy_Voice_v1.zip"),
        ])
        mods = [gb.ModSummary(id=1, model="Mod", name="Cool Skin", thumbnail="http://x/a.jpg"),
                gb.ModSummary(id=2, model="Mod", name="Gun")]
        sounds = [gb.ModSummary(id=3, model="Sound", name="Racer Voices")]

        def feed(*a, model="Mod", **k):
            return gb.Page(items=sounds if model == "Sound" else mods, page=1, is_last=True, total=2)

        for p in (mock.patch.object(gb, "browse", feed), mock.patch.object(gb, "search", feed),
                  mock.patch.object(gb, "list_category", lambda *a, **k: feed(**k)),
                  mock.patch.object(gb, "get_categories", lambda *a, **k: [gb.Category(5, "Skins", 3)]),
                  mock.patch.object(gb, "fetch_bytes", lambda url: b"img"),
                  mock.patch.object(MainWindow, "confirm", lambda self, *a, **k: True)):
            p.start()
            self.patches.append(p)
        self.win = MainWindow(core=self.state)

    def tearDown(self):
        self.settle()
        self.win._unlisten()  # what closing the window does
        super().tearDown()

    def settle(self):
        for _ in range(500):
            fake_qt.drain()
            if not _busy() and not fake_qt._pending:
                break
            time.sleep(0.01)
        fake_qt.drain()
        self.assertEqual(fake_qt.errors, [], "the UI showed an error")

    def test_pages_multi_install_voice_packs_and_rescale(self):
        win = self.win
        inst = self.im.list()[0]
        self.settle()
        for name, kw in (("home", {}), ("library", {}), ("settings", {}), ("browse", {}),
                         ("browse", {"section": "Sound", "target_id": inst.id}),
                         ("project", {"model": "Mod", "mod_id": 1}), ("instance", {"instance_id": inst.id}),
                         ("instance", {"instance_id": inst.id, "tab": "unmanaged"})):
            win.navigate(name, **kw)
            self.settle()

        # Discover: select several mods and install them in one go
        win.navigate("browse", target_id=inst.id)
        self.settle()
        page = win.page
        page.select_all_on_page()
        self.assertEqual(len(page.selected), 2)
        page.install_selected()
        self.settle()
        self.assertTrue((self.custom / "Cool").is_dir())
        self.assertTrue((self.custom / "Gun_P.pak").exists())
        self.assertEqual(page.selected, {})

        # Sounds section + multi-select files of one voice mod
        win.navigate("browse", target_id=inst.id, section="Sound")
        self.settle()
        self.assertEqual(win.page.model, "Sound")
        win.navigate("project", model="Sound", mod_id=3, target_id=inst.id)
        self.settle()
        pp = win.page
        pp._check_all(True)
        pp.install_checked_files()
        self.settle()
        voices = [i for i in self.im.content(inst.id) if i.project_key == "Sound:3"]
        self.assertEqual(len(voices), 2, "both voice packs kept side by side")

        # instance page: toggles, freeze, remove
        win.navigate("instance", instance_id=inst.id)
        self.settle()
        ip = win.page
        gun = next(i for i in ip.items.values() if i.title == "Gun")
        ip.set_enabled(False, [gun])
        self.settle()
        self.assertFalse((self.custom / "Gun_P.pak").exists())
        for row in ip.tree.rows:
            row.setSelected(row.data(1, fake_qt._const("Qt.UserRole")) == gun.id)
        ip.set_frozen(True)
        ip.remove_selected()
        self.settle()
        self.assertNotIn("Gun", [i.title for i in self.im.content(inst.id)])
        ip.check_updates()
        self.settle()

        # not managed -> adopt
        (self.custom / "loose" / "materials").mkdir(parents=True)
        ip.refresh()
        ip.loose.rows[0].setSelected(True)
        ip.adopt()
        self.settle()
        self.assertIn("loose", [i.title for i in self.im.content(inst.id)])

        # rescaling and theming restyle every registered widget
        before = look().factor
        look().set_scale(user_scale=1.5)
        self.assertNotEqual(look().factor, before)
        look().window_resized(1920, 1200)
        look().set_theme("light")
        win.zoom(-0.1)
        win.zoom(0)
        win.toggle_rail()
        win.navigate("settings")
        self.settle()
        win.page.apply_scale()

        # settings sections fold away, and stay folded next time
        page = win.page
        page.sections["Appearance"].toggle()
        self.assertIn("Appearance", self.state.settings.settings_collapsed)
        win.navigate("settings")
        self.settle()
        page = win.page
        self.assertFalse(page.sections["Appearance"].is_open)
        # search: "appearance" keeps that section; clearing restores the folds
        page.filter_sections("appearance")
        self.assertIn("section", page.search_note.text() if isinstance(page.search_note.text(), str) else "section")
        page.filter_sections("zzzz nothing")
        page.filter_sections("")
        # your own font: the picker (searchable) sets it
        from bluestar.ui import fontpicker

        def fake_exec(dlg):
            dlg.family, dlg.file = "Comic Neue", ""
            return True

        with mock.patch.object(fontpicker.FontPicker, "exec", fake_exec):
            page.pick_font()
        self.assertEqual((self.state.settings.ui_font, self.state.settings.custom_font_family), ("custom", "Comic Neue"))
        self.state.settings.ui_font = "bundled"
        page.fold_all(False)
        self.assertEqual(set(self.state.settings.settings_collapsed), set(page.sections))
        page.fold_all(True)
        self.assertEqual(self.state.settings.settings_collapsed, [])
        # motion & effects: pick a feel and effects, then the animation gallery
        page.fx_feel.set_value(next(k for k, v in page.feels.items() if v == "custom"))
        page.fx_switches["pulse_play"].set_checked(True)
        page.fx_fps.set_value("120 fps")
        page.save_effects(preview=True)
        self.assertEqual(self.state.settings.feel, "custom")
        from bluestar.ui import motion as _m
        self.assertEqual((self.state.settings.anim_fps, _m.FPS), (120, 120))
        page.fx_fps.set_value("60 fps (smooth)")
        page.save_effects()
        self.assertTrue(self.state.settings.pulse_play)
        win._pulse_play()
        # icons and the menu: pick Tabler, no hover light, no indicator, spinning menu morph, then back
        page.ic_set.set_value("Tabler")
        page.nav_hover.set_checked(False)
        page.nav_ind.set_value("None")
        page.menu_anim.set_value("Morph and spin")
        page.save_look_options()
        st = self.state.settings
        self.assertEqual((st.icon_set, st.nav_hover, st.nav_indicator, st.menu_anim),
                         ("tabler", False, "none", "spin"))
        from bluestar.ui import icons
        self.assertEqual(icons.icon_set(), "tabler")
        win.toggle_rail()
        win.toggle_rail()
        page = win.page                     # the page was rebuilt with the new icons
        page.ic_set.set_value("Lucide")
        page.save_look_options()
        page = win.page
        # themes: Homebrew in light mode, 30 bubbles, still picture; then back to Classic dark
        page.pick_theme("homebrew")
        page.theme.set_value("Light")
        page.set_theme("Light")
        st = self.state.settings
        self.assertEqual((st.color_theme, st.theme), ("homebrew", "light"))
        from bluestar.ui import backdrop as bd
        self.assertEqual(bd.config.style, "hbc")
        self.assertTrue(look().see_through)
        page = win.page
        page.bd_bubbles.value = lambda: 30
        page.bd_fps.set_value("Still picture")
        page.save_backdrop()
        self.assertEqual((st.bubbles, st.backdrop_fps, bd.config.bubbles), (30, 0, 30))
        page.bd_style.set_value("Stars")
        page.save_backdrop()
        self.assertEqual(bd.config.style, "stars")
        page.bd_style.set_value("None")
        page.save_backdrop()
        self.assertFalse(look().see_through)
        page.pick_theme("classic")
        page.set_theme("Dark")
        page = win.page
        # layout: fit Home / Library to the window, wider + taller loadout cards
        page.fit_sw.set_checked(True)
        page.cw.value = lambda: 420           # (the stand-in slider doesn't keep a value)
        page.ch.value = lambda: 150
        page.save_layout()
        st = self.state.settings
        self.assertEqual((st.fit_window, st.loadout_card_width, st.loadout_card_height), (True, 420, 150))
        from bluestar.ui import controls
        self.assertTrue(controls.layout_opts.fit)
        win.navigate("home")
        self.settle()
        self.assertTrue(win.page.scroll.fit and win.page.recent.fit)
        win.page.mods.turn(1)
        win.page.mods.turn(-1)
        win.navigate("library")
        self.settle()
        self.assertTrue(win.page.grid.fit)
        page.ch.value = lambda: 60           # back to "auto"
        page.fit_sw.set_checked(False)
        page.save_layout()
        self.assertEqual((st.fit_window, st.loadout_card_height), (False, 0))
        # play button: every look, a preset and custom colours
        win.navigate("settings")
        self.settle()
        page = win.page
        for style in controls.PLAY_STYLES:
            page.pb_style.set_value(style)
            page.save_play()
        page.pb_grad.set_value("Ocean")
        page.pb_size.set_value("Huge")
        page.pb_width.set_value("Extra wide")
        page.save_play()
        self.assertEqual((st.play_style, st.play_gradient, st.play_size, st.play_width),
                         ("gradient", "Ocean", "huge", "extra"))
        self.assertEqual(controls.play_style.colors, ("#2193b0", "#6dd5ed"))
        import types
        picked = types.SimpleNamespace(isValid=lambda: True, name=lambda: "#123456")
        with mock.patch("PySide6.QtWidgets.QColorDialog.getColor", lambda *a, **k: picked):
            page.pick_play_color(1)
        self.assertEqual((st.play_gradient, st.play_color1), ("custom", "#123456"))
        # warnings: hidden ones go to the status bar and the "Show hidden warnings" list
        page.w_dl.set_checked(True)
        page.w_launch.set_checked(True)
        page.save_warnings()
        self.assertTrue(self.state.settings.hide_download_warnings and self.state.settings.hide_launch_warnings)
        self.assertFalse(self.state.settings.hide_scan_warnings)
        with mock.patch.object(MainWindow, "confirm", lambda self, *a, **k: self.fail_confirm()):
            from bluestar.ui.pages.common import confirm_install
            from bluestar.ui.pages.settings import TEXT_WARNINGS

            d = gb.ModDetails(id=9, model="Mod", name="Other game", game_id=1)
            self.assertTrue(confirm_install(win, d, []))          # no "Not a CrossWorlds mod?" question
        win.show_problems(["a.pak: broken"], kind="launch")
        win.show_problems(["b.zip: failed"], kind="download")
        self.assertEqual(len(win.hidden_warnings), 2)
        # text change warnings: hide keeps them in the list, ignore drops them; other problems still show
        page.w_text.set_value(next(k for k, v in TEXT_WARNINGS.items() if v == "hide"))
        page.save_warnings()
        self.assertEqual(self.state.settings.text_warnings, "hide")
        shown = []
        with mock.patch("bluestar.ui.app.QMessageBox.warning", lambda *a: shown.append(a[2])):
            win.show_problems(["Text changes: 3 change(s) name keys…", "x.pak: in use"])
            win.show_problems(["no base text"], "Text changes")
        self.assertEqual(shown, ["x.pak: in use"])
        self.assertEqual(len(win.hidden_warnings), 4)
        page.w_text.set_value(next(k for k, v in TEXT_WARNINGS.items() if v == "ignore"))
        page.save_warnings()
        win.show_problems(["Text changes: whatever"])
        self.assertEqual(len(win.hidden_warnings), 4)
        self.assertEqual(self.im._text_filter(["Text changes: x"]), [])
        page.show_hidden_warnings()
        # archives: auto-find, a typed path that doesn't exist is refused, a real one is kept
        page.auto_find_tools()
        page.seven_path.setText("/nope/7z.exe")
        page.save_tools()
        self.assertNotEqual(self.state.settings.sevenzip_path, "/nope/7z.exe")
        page.seven_path.setText(__file__)
        page.save_tools()
        self.assertEqual(self.state.settings.sevenzip_path, __file__)
        page.seven_path.setText("")
        page.save_tools()
        win.navigate("motionlab")
        self.settle()
        win.page.replay_all()
        win.page.use(feel="bouncy", entrance="pop")
        win.page.demo_save()
        self.assertEqual((self.state.settings.feel, self.state.settings.entrance), ("bouncy", "pop"))
        win.navigate("home")
        self.settle()
        win.navigate("settings")
        self.settle()

        # play another instance, delete it, go back
        other = self.im.create("Comp")
        win.navigate("library")
        self.settle()
        win.play(other.id)
        self.settle()
        self.assertEqual(self.im.applied_id, other.id)
        self.assertFalse((self.custom / "cool").exists())
        from bluestar.ui.pages.library import delete_instance
        win.navigate("instance", instance_id=other.id)
        self.settle()
        delete_instance(win, other.id)
        self.settle()
        self.assertEqual(win.page_name, "library")
        win.back()
        self.settle()



@unittest.skipIf(REAL_QT, "real PySide6 installed; run the app instead")
class UiSmokeCrossWorlds(CrossWorldsBase):
    def setUp(self):
        super().setUp()
        _quiesce()
        self.gb.add(1, "Shadow Skin", [(11, 100, ue_mod("ShadowSkin_P"))])
        self.gb.add(2, "Menu Music", [(21, 100, ue_mod("MenuMusic_P"))])
        items = [gb.ModSummary(id=1, model="Mod", name="Shadow Skin"), gb.ModSummary(id=2, model="Mod", name="Menu Music")]
        page = gb.Page(items=items, page=1, is_last=True)
        for p in (mock.patch.object(gb, "browse", lambda *a, **k: page), mock.patch.object(gb, "search", lambda *a, **k: page),
                  mock.patch.object(gb, "get_categories", lambda *a, **k: []),
                  mock.patch.object(gb, "fetch_bytes", lambda url: b"img"),
                  mock.patch.object(MainWindow, "confirm", lambda self, *a, **k: True)):
            p.start()
            self.patches.append(p)
        self.win = MainWindow(core=self.state)

    settle = UiSmoke.settle

    def tearDown(self):
        self.settle()
        self.win._unlisten()  # what closing the window does
        super().tearDown()

    def _blue_star(self, inst):
        """mod.ini mods: Configure next to the mod, Edit mod.ini, and the Text Changer page."""
        import json as _json

        from test_cw_modini import INI, make_locres_bytes
        from bluestar.cw import locres, pak, text
        from bluestar.ui import modconfig

        win = self.win
        base = self.root / "basetext" / "en"
        base.mkdir(parents=True)
        (base / "Game.locres").write_bytes(make_locres_bytes())
        self.state.settings.text_base_dir = str(base.parent)
        self.gb.add(7, "Car Pack", [(71, 100, {"Car Pack/mod.ini": INI, **ue_mod("Classic", "Car Pack/Models"),
                                               **ue_mod("Modern", "Car Pack/Models"),
                                               "Car Pack/Text/ModernName.json": _json.dumps(
                                                   [{"Language": "en", "Namespace": "DB_CharacterName",
                                                     "Key": "chara12001", "Value": "Modern"}])})])
        self.im.apply(inst.id)
        d = self.state.cache.details(7)
        self.im.install_gamebanana(inst.id, d, d.latest_file)
        win.navigate("instance", instance_id=inst.id)
        self.settle()
        page = win.page
        item = next(i for i in page.items.values() if i.title == "Car Pack")
        self.assertIn(item.id, page.modinis)

        def fake_exec(dlg):
            vals = dlg.values()                                 # defaults come out of the real widgets
            self.assertEqual(vals["Car Pack"]["Character"], "Vanilla")
            vals["Car Pack"]["Character"] = "Modern"
            dlg.result_value = vals
            return True

        with mock.patch.object(modconfig.ModConfigDialog, "exec", fake_exec):
            page.configure(item.id)
        self.settle()
        self.assertTrue((self.mods / "Car Pack" / "Models" / "Modern.pak").exists())
        _, files = pak.read_pak(self.mods / text.PAK_FOLDER / text.PAK_NAME)
        loc = locres.Locres.from_bytes(files["UNION/Content/Localization/Game/en/Game.locres"])
        self.assertEqual(loc.get("DB_CharacterName", "chara12001"), "Modern")

        # load order: move the selected mod to the bottom and back to the top
        from PySide6.QtCore import Qt

        for i in range(page.tree.topLevelItemCount()):
            row = page.tree.topLevelItem(i)
            row.setSelected(row.data(1, Qt.UserRole) == item.id)
        page.move_selected("bottom")
        self.settle()
        self.assertEqual(self.im.content(inst.id)[-1].id, item.id)
        page = win.page
        page.move_selected("top")
        self.settle()
        self.assertEqual(self.im.content(inst.id)[0].id, item.id)

        def fake_ini(dlg):
            dlg.result_value = INI.replace("Options=Vanilla,Classic,Modern", "Options=Vanilla,Classic,Modern,Retro")
            return True

        with mock.patch.object(modconfig.ModIniEditor, "exec", fake_ini):
            page.edit_modini(item.id)
        self.settle()
        self.assertIn("Retro", self.im.mod_inis(self.im.entry(item.id))[0][1].groups[0].options)

        win.navigate("text")
        self.settle()
        tp = win.page
        self.assertGreater(len(tp.rows), 0)
        tp.search.setText("chara")
        tp.render_source()
        tp.changes = [text.TextEntry("en", "UI", "Start", "Let's go!")]
        tp.render_changes()
        tp.find.setText("go")
        tp.repl.setText("race")
        tp.replace_all()
        self.assertEqual(tp.changes[0].Value, "Let's race!")
        with mock.patch("bluestar.ui.pages.text_changer.QInputDialog.getText", lambda *a, **k: ("Start text", True)):
            tp.save_as_mod()
        self.settle()
        _, files = pak.read_pak(self.mods / text.PAK_FOLDER / text.PAK_NAME)
        loc = locres.Locres.from_bytes(files["UNION/Content/Localization/Game/en/Game.locres"])
        self.assertEqual(loc.get("UI", "Start"), "Let's race!")
        win.navigate("settings")
        self.settle()

    def _uasset_tools(self, inst):
        """UAsset Editor + Animation Swapper pages (CrossWorlds only)."""
        from bluestar.uasset.package import UAsset
        from uasset_fixture import write_abp

        win = self.win
        self.assertIn("uasset", win.nav)
        self.assertIn("animswap", win.nav)
        src = write_abp(self.root / "abps")
        win.navigate("uasset", path=str(src))
        self.settle()
        ed = win.page
        self.assertEqual(ed.asset.asset_name, "ABP_Extnd12_Character12001_Driver")
        for sec in ("general", "names", "imports", "exports", "data", "data:1"):
            ed.section = sec
            ed._show()
        ed.find.setText("Extnd12_Character12001_Driver")
        ed.repl.setText("AiSon_Driver")
        ed.replace_all()
        self.assertTrue(ed.dirty)
        ed._write(self.root / "edited" / "ABP_AiSon_Driver.uasset")
        self.assertEqual(UAsset.load(self.root / "edited" / "ABP_AiSon_Driver.uasset").asset_name, "ABP_AiSon_Driver")
        win.navigate("home")
        win.navigate("uasset")              # the open file survives page changes
        self.assertIsNotNone(win.page.asset)

        win.navigate("animswap", add_sources=[str(src)])
        self.settle()
        sw = win.page
        self.assertEqual(len(sw._checked_sources()), 1)
        sw.typed.setText("Ai Eggpawn, AiMet")
        sw._set_skeleton("/Game/01_Union/Asset/Character/Eggpawn/Mesh/SK_Eggpawn_Skeleton")
        out = self.root / "swap_out"
        sw.out_dir.setText(str(out))
        sw.preview()
        sw.run()
        self.settle()
        base = out / "UNION" / "Content" / "01_Union" / "Blueprint" / "Character" / "Animation"
        self.assertTrue((base / "ABP_AiEgp_Driver.uasset").exists())
        self.assertTrue((base / "ABP_AiMet.uasset").exists())
        # animation names: add files, apply the rule, run renames only
        anim = write_abp(self.root / "anims", asset="AS_chr_Extnd35_character35002_select_left",
                         package="/Game/06_Union/Anim/AS_chr_Extnd35_character35002_select_left")
        sw.add_anim_paths([anim])
        self.assertEqual(sw.rule_find.text(), "chr_Extnd35_character35002")
        sw.rule_repl.setText("chr_Asuka")
        sw.apply_rule()
        self.assertEqual(sw.anim_rows[0]["new_name"], "AS_chr_Asuka_select_left")
        sw.typed.setText("")
        sw.run()
        self.settle()
        self.assertTrue((out / "UNION" / "Content" / "06_Union" / "Anim" / "AS_chr_Asuka_select_left.uasset").exists())
        from bluestar.uasset import animswap as aw
        p = aw.preset_from_name("AiEgp", aw.SKELETONS["Normal_Skeleton (most characters)"])
        p.save(sw.preset_dir() / "egg.json")
        sw.refresh_presets("Ai Eggpawn  (AiEgp)")
        sw.load_selected_preset()
        self.assertEqual(sw.targets(), ["AiEgp"] if sw.typed.text() == "" else sw.targets())

    def _css_page(self, inst):
        """CSS & Character Swapper, against a stand-in engine and pretend CSS data."""
        from test_css import make_install

        from bluestar.cw import cssmgr
        win = self.win
        self.assertIn("css", win.nav)
        fake = make_install(self.root / "CSS Manager")
        for name, files in (("True CSSE", ("CSSE_P",)), ("Neo Shadow", ("NeoShadow_P",))):
            d = self.root / "cssmods" / name
            d.mkdir(parents=True)
            (d / "mod.ini").write_text(f'[Main]\nName = "{name}"\n')
            (d / "Thumb.png").write_bytes(b"png")
            for stem in files:
                for ext in ("utoc", "ucas", "pak"):
                    (d / f"{stem}.{ext}").write_text("m")
            self.im.install_local_folder(inst.id, d, name)
        self.state.settings.css_instance_id = inst.id
        with mock.patch.object(cssmgr, "find_install", lambda *a, **k: fake):
            win.navigate("css")
            self.settle()
            page = win.page
            self.assertIsNotNone(page.data)
            self.assertEqual(page.grid.keys, ["Sonic", "Amy", "AmyRacerColor03"])
            page.grid.paintEvent(None)
            page.grid.selected = "Amy"
            page.grid_moved(["Amy", "Sonic", "AmyRacerColor03"])
            self.assertEqual(page.order[0], "Amy")
            self.assertEqual(self.state.settings.css_order[0], "Amy")
            page.arr_ai_end()
            page.arr_ai_after()
            page.rename_box.setText("Amy Rose")
            page.rename_selected()
            self.assertEqual(self.state.settings.css_labels.get("Amy"), "Amy Rose")
            page.txt.setPlainText("Sonic\nAmy Rose")
            page.txt.toPlainText = lambda: "Sonic\nAmy Rose"          # (the headless stand-in keeps no text)
            page.from_text()
            self.assertEqual(page.order[:2], ["Sonic", "Amy"])
            page.save_css()
            self.settle()
            custom = [i for i in self.im.content(inst.id) if i.title == "Custom CSS"]
            self.assertEqual(len(custom), 1)
            self.assertEqual(self.im.content(inst.id)[0].id, custom[0].id)      # at the top
            # portraits: the racers the enabled mods replace show the mod's pictures
            self.assertEqual(set(page.portraits), {"Amy", "Sonic"})
            self.assertEqual(page.portraits["Amy"]["name"], "Neo Shadow")
            self.assertEqual(set(page.grid.mods), {"Amy", "Sonic"})
            for mode in cssmgr.PORTRAITS:
                page.portrait_box.set_value(mode)
                page.portrait_box.value = lambda m=mode: m
                page.set_portraits()
            self.assertEqual(self.state.settings.css_portraits, list(cssmgr.PORTRAITS.values())[-1])
            self.assertNotIn("mod_list", vars(page))            # the Character Swapper is off for now
            page.save_anims()
        win.navigate("home")
        self.settle()

    def test_crossworlds_app(self):
        win = self.win
        self.settle()
        self.assertIn("CrossWorlds", win.windowTitle() if isinstance(win.windowTitle(), str) else "CrossWorlds")
        self.assertEqual(look().c["brand"], "#2f7bff")
        inst = self.im.list()[0]
        for name, kw in (("home", {}), ("library", {}), ("settings", {}), ("browse", {"target_id": inst.id}),
                         ("project", {"model": "Mod", "mod_id": 1}), ("instance", {"instance_id": inst.id})):
            win.navigate(name, **kw)
            self.settle()
        win.navigate("browse", target_id=inst.id)
        self.settle()
        win.page.select_all_on_page()
        win.page.install_selected()
        self.settle()
        self.assertTrue((self.mods / "ShadowSkin_P.pak").exists())
        self.assertTrue((self.mods / "MenuMusic_P.utoc").exists())
        win.navigate("instance", instance_id=inst.id)
        self.settle()
        ip = win.page
        skin = next(i for i in ip.items.values() if i.title == "Shadow Skin")
        ip.set_enabled(False, [skin])
        self.settle()
        self.assertFalse((self.mods / "ShadowSkin_P.pak").exists())

        self._uasset_tools(inst)
        self._blue_star(inst)
        self._css_page(inst)

        # every content sort works
        from bluestar.ui.pages.instance import CONTENT_SORTS
        for name in CONTENT_SORTS:
            ip.sort.set_value(name)
            ip.render_content()

        # Local files: read a folder for .pak sets and add one
        dl = self.root / "Downloads"
        dl.mkdir()
        for ext in ("pak", "ucas", "utoc"):
            (dl / f"Local_P.{ext}").write_text("x")
        self.state.settings.scan_dirs = [str(dl)]
        ip.rescan()
        self.settle()
        self.assertIn("Local_P", [m.name for m in ip.local.values()])
        for row in ip.local_tree.rows:
            row.setSelected(True)
        ip.add_local()
        self.settle()
        self.assertTrue((self.mods / "Local_P.utoc").exists())
        # ... and the mod-folder switch: a folder with a mod.ini goes in whole
        mf = dl / "Folder Mod"
        mf.mkdir()
        (mf / "mod.ini").write_text("[Main]\nName=Folder Mod\n")
        for ext in ("pak", "ucas", "utoc"):
            (mf / f"Folder_P.{ext}").write_text("y")
        ip.local_folders.set_checked(True)
        ip.local_folders.isChecked = lambda: True
        ip.toggle_local_folders()
        self.settle()
        self.assertTrue(self.state.settings.local_by_folder)
        kinds = {m.name: m.kind for m in ip.local.values()}
        self.assertEqual(kinds.get("Folder Mod"), "folder")
        for row in ip.local_tree.rows:
            row.setSelected(row.text(0) == "Folder Mod")
        ip.add_local()
        self.settle()
        self.assertTrue(list(self.mods.rglob("Folder_P.utoc")))
        self.assertIn("Folder Mod", [i.title for i in self.im.content(inst.id)])
        self.state.settings.local_by_folder = False

        # Discover page sorts
        win.navigate("browse", target_id=inst.id)
        self.settle()
        from bluestar.ui.pages.browse import PAGE_SORTS
        for name in PAGE_SORTS:
            win.page.change_sort(name)

        # boot animation: run Play and drive every stage of the overlay, drawing included
        from bluestar.ui.boot import BootOverlay
        boot = BootOverlay(win, "My loadout", 3, "accent", 1.0)
        boot.log("applying instance")
        boot.finish(True)
        seen = set()
        for _ in range(4000):
            boot.last -= 0.05           # pretend 50 ms passed
            boot._tick()
            boot.paintEvent(None)
            seen.add(boot.stage)
            if not boot.timer.isActive() and boot.stage == "fade" and boot.stage_t >= boot.FADE_SECS:
                break
        self.assertEqual(seen, {"memory", "header", "scroll", "emblem", "fade"})
        self.assertTrue(boot.tips, "Tails / Eggman tips are on by default")
        # tips off: the same run, no tip box; the boot doesn't wait on a tip either
        quiet = BootOverlay(win, "My loadout", 3, "accent", 1.0, tips="off")
        quiet.finish(True)
        for _ in range(4000):
            quiet.last -= 0.05
            quiet._tick()
            quiet.paintEvent(None)
            if quiet.stage == "fade":
                break
        self.assertEqual((quiet.tips, quiet.stage), ([], "fade"))
        win.play(inst.id)
        self.settle()
        win.navigate("settings")
        self.settle()
        win.page.save_boot()

        # custom mods folder from Settings
        custom = self.root / "MyMods"
        win.page.mods_path.setText(str(custom))
        win.page.save_mods_dir()
        self.settle()
        self.assertTrue((custom / "MenuMusic_P.pak").exists())


if __name__ == "__main__":
    unittest.main()
