"""Settings: appearance & scale, game, downloads, storage, about."""
from __future__ import annotations

import webbrowser

from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QLabel, QListWidget, QMessageBox, QVBoxLayout, QWidget

from ... import __version__, games, launcher
from ...install.extract import find_7zip
from ...util import fmt_size, open_path
from ..app import Page, app_title
from ..controls import (Button, Card, Choice, IconLabel, OutlineButton, ResponsiveGrid, ScaleSlider, Scroll, SearchEdit,
                        Switch, hbox,
                        label)
from ..images import HAVE_PIL
from .. import motion
from ..look import look

THEMES = {"Dark": "dark", "Light": "light", "OLED (black)": "oled"}
BACKDROP_FPS = {"Same as animations": -1, "30 fps": 30, "15 fps (lighter)": 15, "Still picture": 0}
RAR_PREFER = {"Automatic (7-Zip, then RAR)": "auto", "7-Zip first": "7zip", "WinRAR / UnRAR first": "rar"}
TEXT_WARNINGS = {"Show them": "show", "Hide (status bar + hidden list)": "hide",
                 "Ignore (don't report at all)": "ignore"}
GLOW_INTENSITY = {"Subtle": 0.3, "Medium": 0.6, "Strong": 0.85, "Max": 1.0}
GLOW_BLUR = {"Sharp": 4.0, "Soft": 12.0, "Dreamy": 22.0}
GLOW_RANGE = {"Tight": 3.0, "Normal": 8.0, "Wide": 16.0}
STAGGERS = {"Together (0 ms)": 0, "Quick (25 ms)": 25, "Normal (40 ms)": 40, "Slow (80 ms)": 80}
BOOT_COLORS = {"Phosphor green": "phosphor", "Amber": "amber", "Game colour": "accent"}


class SettingsPage(Page):
    title = "Settings"
    nav = "settings"

    def __init__(self, app, **kw):
        super().__init__(app, **kw)
        s = self.core.settings
        self.sections: dict = {}
        sc = Scroll(spacing=6)
        self.scroll = sc
        fold = Button("Fold all", kind="ghost", icon="expand_less", height=30)
        fold.clicked.connect(lambda *_: self.fold_all(False))
        unfold = Button("Unfold all", kind="ghost", icon="expand_more", height=30)
        unfold.clicked.connect(lambda *_: self.fold_all(True))
        self.search = SearchEdit("Search settings (font, theme, loader, warnings…)", width=340)
        self.search.textChanged.connect(self.filter_sections)
        self.search_note = label("", "muted")
        self.lay.addLayout(hbox(self.search, self.search_note, None, fold, unfold))
        self.lay.addWidget(sc)
        L = sc.lay

        # ---- appearance --------------------------------------------------- #
        card = self._section(L, "Appearance")
        self.theme = Choice(card, list(THEMES), next(k for k, v in THEMES.items() if v == s.theme), width=160)
        self.theme.changed.connect(self.set_theme)
        card.lay.addLayout(hbox(label("Light or dark"), None, self.theme))
        self._build_theme_gallery(card)
        from .. import fonts

        self.font_choice = Choice(card, list(fonts.CHOICES),
                                  next((k for k, v in fonts.CHOICES.items() if v == s.ui_font), next(iter(fonts.CHOICES))),
                                  width=260)
        self.font_choice.changed.connect(self.set_font)
        self.font_pick = OutlineButton("Choose…", icon="search")
        self.font_pick.clicked.connect(lambda *_: self.pick_font())
        self.font_name = label("", "muted")
        card.lay.addLayout(hbox(label("Interface font"), None, self.font_name, self.font_choice, self.font_pick))
        self._show_font_name()

        # icons and the navigation rail
        from .. import iconfx, icons
        from ..controls import MENU_ANIMS, NAV_INDICATORS

        def pick(d, v):
            return next((k for k, x in d.items() if x == v), next(iter(d)))

        self.ic_set = Choice(card, list(icons.SETS), pick(icons.SETS, s.icon_set), width=260)
        self.ic_preview = QLabel()
        card.lay.addLayout(hbox(label("Icons (Material, or Lucide / Tabler / Phosphor)"), None, self.ic_preview,
                                self.ic_set))
        self.ic_anim = Choice(card, list(iconfx.STYLES), pick(iconfx.STYLES, s.icon_anim), width=200)
        self.ic_hover = Switch(checked=s.icon_anim_hover)
        card.lay.addLayout(hbox(label("Icon animations (gear spins, download drops, trash wiggles…)"), None,
                                self.ic_anim, label("on hover", "muted"), self.ic_hover))
        self.nav_hover = Switch(checked=s.nav_hover)
        card.lay.addLayout(hbox(label("Menu buttons light up when hovered"), None, self.nav_hover))
        self.nav_ind = Choice(card, list(NAV_INDICATORS), pick(NAV_INDICATORS, s.nav_indicator), width=200)
        card.lay.addLayout(hbox(label("Current page in the menu"), None, self.nav_ind))
        self.menu_anim = Choice(card, list(MENU_ANIMS), pick(MENU_ANIMS, s.menu_anim), width=240)
        self.menu_text = Switch(checked=s.menu_text_morph)
        try_menu = Button("Try it", kind="ghost", icon="menu")
        try_menu.clicked.connect(lambda *_: self.app.toggle_rail())
        card.lay.addLayout(hbox(label("Collapse button (X ↔ three bars)"), None, self.menu_anim,
                                label("morph the text", "muted"), self.menu_text, try_menu))
        for ch in (self.ic_set, self.ic_anim, self.nav_ind, self.menu_anim):
            ch.changed.connect(lambda _t: self.save_look_options())
        for sw in (self.ic_hover, self.nav_hover, self.menu_text):
            sw.clicked.connect(lambda *_: self.save_look_options())
        self._icon_preview()

        self.scale_lbl = label("", "brand")
        self.scale = ScaleSlider(lo=60, hi=250, value=int(round(s.ui_scale * 100)))
        self.scale.valueChanged.connect(lambda v: self.scale_lbl.setText(f"{v}%"))
        self.scale.settled.connect(lambda _v: self.apply_scale())
        reset = Button("Reset", kind="ghost", icon="restart_alt")
        reset.clicked.connect(lambda: (self.scale.setValue(100), self.apply_scale()))
        self.scale_lbl.setText(f"{self.scale.value()}%")
        card.lay.addLayout(hbox(label("UI scale (buttons, text, everything)"), None, self.scale, self.scale_lbl, reset))
        self.auto = Switch(checked=s.auto_scale)
        self.auto.clicked.connect(self.apply_scale)
        card.lay.addLayout(hbox(label("Grow and shrink with the window size"), None, self.auto))
        card.lay.addWidget(label("Tip: Ctrl + and Ctrl - change the scale anywhere, Ctrl 0 resets it.", "muted"))
        self.reduce = Switch(checked=s.reduce_motion)
        self.reduce.clicked.connect(self.save_motion)
        card.lay.addLayout(hbox(label("Reduce motion (no sliding, shaking, shimmer or confetti)"), None, self.reduce))
        self.party = Switch(checked=s.celebrations)
        self.party.clicked.connect(self.save_motion)
        preview = Button("Preview", kind="ghost", icon="celebration")
        preview.clicked.connect(lambda: motion.celebrate(self.app))
        card.lay.addLayout(hbox(label("Confetti after installing or updating several mods"), None, preview,
                                self.party))

        self._build_layout_and_play(L)

        # ---- transitions (transitions.dev) ----------------------------------- #
        from .. import transitions as tr

        def key_for(d: dict, v):
            return next((k for k, x in d.items() if x == v), next(iter(d)))

        card = self._section(L, "Transitions")
        card.lay.addWidget(label("How pages, tabs, buttons and dialogs move - timings and curves from "
                                 "transitions.dev. Reduce motion (above) turns all of them off.", "muted", wrap=True))
        self.tr_page = Choice(card, list(tr.PAGE_STYLES), key_for(tr.PAGE_STYLES, s.page_transition), width=220)
        self.tr_dist = Choice(card, list(tr.DISTANCES), key_for(tr.DISTANCES, s.page_distance), width=160)
        card.lay.addLayout(hbox(label("Changing pages"), None, self.tr_page, self.tr_dist))
        self.tr_btn = Choice(card, list(tr.BUTTON_STYLES), key_for(tr.BUTTON_STYLES, s.button_feedback), width=220)
        card.lay.addLayout(hbox(label("Clicking buttons"), None, self.tr_btn))
        self.tr_speed = Choice(card, list(tr.SPEEDS), key_for(tr.SPEEDS, s.transition_speed), width=180)
        card.lay.addLayout(hbox(label("Speed"), None, self.tr_speed))
        self.tr_tabs = Choice(card, list(tr.TAB_STYLES),
                              key_for(tr.TAB_STYLES, s.tab_style if s.tab_transitions else "none"), width=200)
        card.lay.addLayout(hbox(label("Switching tabs (Content / Not managed / Local files, Description / Files / "
                                      "Gallery) - the tabs stay, the page below changes", wrap=True), None,
                                self.tr_tabs))
        self.tr_dialogs = Switch(checked=s.dialog_fade)
        card.lay.addLayout(hbox(label("Fade dialogs in"), None, self.tr_dialogs))
        for ch in (self.tr_page, self.tr_dist, self.tr_btn, self.tr_speed, self.tr_tabs):
            ch.changed.connect(lambda _t: self.save_transitions())
        for sw in (self.tr_dialogs,):
            sw.clicked.connect(self.save_transitions)
        prev = Button("Preview page change", kind="ghost", icon="animation")
        prev.clicked.connect(self.preview_transition)
        card.lay.addLayout(hbox(None, prev))

        # ---- motion & effects (Motion springs + Magic UI) ------------------- #
        self._build_effects(L, key_for)
        self._build_notifications(L, key_for)

        # ---- game ---------------------------------------------------------- #
        g = games.active()
        card = self._section(L, g.name)
        card.lay.addWidget(label("Game folder"))
        self.path = SearchEdit(g.folder_hint)
        self.path.setText(s.game_path)
        browse = OutlineButton("Browse…", icon="folder_open")
        browse.clicked.connect(self.browse_path)
        detect = OutlineButton("Auto-detect", icon="travel_explore")
        detect.clicked.connect(self.detect_path)
        save = Button("Save", kind="brand", icon="save")
        save.clicked.connect(self.save_path)
        card.lay.addLayout(hbox(self.path, browse, detect, save))
        card.lay.addWidget(label("Launch options"))
        self.args = SearchEdit(g.launch_note)
        self.args.setText(s.launch_args)
        save_args = OutlineButton("Save", icon="save")
        save_args.clicked.connect(self.save_args)
        card.lay.addLayout(hbox(self.args, save_args))
        card.lay.addWidget(label(f"Passed to {g.short} when you press Play.", "muted"))

        # ---- mods folder & local folders ------------------------------------ #
        card = self._section(L, "Mod folders")
        card.lay.addWidget(label("Mods folder - where the applied instance's mods are placed", "title"))
        self.default_mods = label("", "muted", wrap=True)
        card.lay.addWidget(self.default_mods)
        self.mods_path = SearchEdit("Leave empty to use the game's default folder")
        self.mods_path.setText(s.mods_dir_override)
        mb = OutlineButton("Browse…", icon="folder_open")
        mb.clicked.connect(self.browse_mods)
        mreset = Button("Use default", kind="ghost", icon="restart_alt")
        mreset.clicked.connect(lambda: (self.mods_path.setText(""), self.save_mods_dir()))
        msave = Button("Save", kind="brand", icon="save")
        msave.clicked.connect(self.save_mods_dir)
        card.lay.addLayout(hbox(self.mods_path, mb, mreset, msave))
        card.lay.addWidget(label("Changing it moves the applied instance's mods from the old folder to the new one.",
                                 "muted", wrap=True))
        card.lay.addSpacing(look().px(10))
        what = ".pak sets (.pak + .ucas + .utoc)"
        card.lay.addWidget(label("Folders to read for local mods", "title"))
        card.lay.addWidget(label(f"These folders (and their sub-folders) are read for {what} and mod archives. "
                                 "They show up on each instance's 'Local files' tab, ready to add.", "muted",
                                 wrap=True))
        self.scan_list = QListWidget()
        self.scan_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.scan_list.setMaximumHeight(look().px(140))
        card.lay.addWidget(self.scan_list)
        sadd = OutlineButton("Add folder…", icon="create_new_folder")
        sadd.clicked.connect(self.add_scan_dir)
        srem = Button("Remove selected", kind="ghost", icon="delete")
        srem.clicked.connect(self.remove_scan_dirs)
        sview = OutlineButton("Show found mods", icon="inventory_2")
        sview.clicked.connect(lambda: self.core.instances.applied_id and self.app.navigate(
            "instance", instance_id=self.core.instances.applied_id, tab="local"))
        card.lay.addLayout(hbox(sadd, srem, None, sview))
        self._fill_scan_list()
        self._show_default_mods()

        # ---- boot animation ------------------------------------------------- #
        self.prefix_sw = Switch(checked=s.load_order_prefix)
        self.prefix_sw.clicked.connect(self.save_prefix)
        winner = "the alphabetically last file" if g.later_wins else "the alphabetically first folder"
        card.lay.addLayout(hbox(label("Load mods in priority order (names them 001-, 002-…)"), None, self.prefix_sw))
        card.lay.addWidget(label(f"{g.short} gives {winner} the win when two mods change the same thing, so the "
                                 "mods at the top of an instance's Load order get the winning numbers. Reorder "
                                 "them on the instance page.", "muted", wrap=True))

        if g.ue_project:
            from ...cw import text as cwtext

            card = self._section(L, "Text changes")
            card.lay.addWidget(label("Mods can change in-game text with .json files (Blue Star Manager's format). "
                                     "Their changes are merged into the game's own text and packed as "
                                     "~mods/zzzLocresMod/!LocresMod_P.pak when you apply an instance. That needs "
                                     "the game's base text: a folder with <language>/Game.locres (extracted with "
                                     "FModel, or Blue Star Manager's Tools/Locres folder - found automatically).",
                                     "muted", wrap=True))
            self.text_on = Switch(checked=s.text_merge)
            self.text_on.clicked.connect(self.save_text)
            card.lay.addLayout(hbox(label("Merge mods' text changes"), None, self.text_on))
            self.text_dir = SearchEdit("Base text folder (empty = look for Blue Star's)", icon="folder")
            self.text_dir.setText(s.text_base_dir)
            tb = OutlineButton("Browse…", icon="folder_open")
            tb.clicked.connect(self.browse_text_dir)
            card.lay.addLayout(hbox(self.text_dir, tb))
            self.repak = SearchEdit("repak.exe (optional - the built-in pak writer is used otherwise)", icon="terminal")
            self.repak.setText(s.repak_path)
            rb2 = OutlineButton("Browse…", icon="folder_open")
            rb2.clicked.connect(self.browse_repak)
            save_t = Button("Save", kind="brand", icon="save")
            save_t.clicked.connect(self.save_text)
            card.lay.addLayout(hbox(self.repak, rb2, save_t))
            base = self.core.instances.text_base()
            langs = cwtext.available_languages(base) if base else []
            self.text_status = label(f"Game text found for: {', '.join(langs)} ({base})" if langs else
                                     "Game text not found yet.", "muted", wrap=True)
            card.lay.addWidget(self.text_status)

            from ...uasset import retoc

            card = self._section(L, "Unreal tools")
            card.lay.addWidget(label("retoc packs the Animation Swapper's output (or any edited .uasset files) into "
                                     "the .utoc/.ucas/.pak files the game loads - the same tool UAssetGUI uses. "
                                     "Get it from github.com/trumank/retoc.", "muted", wrap=True))
            self.retoc_path = SearchEdit("retoc.exe", icon="terminal")
            self.retoc_path.setText(s.retoc_path or str(retoc.find() or ""))
            rb = OutlineButton("Browse…", icon="folder_open")
            rb.clicked.connect(self.browse_retoc)
            card.lay.addLayout(hbox(label("retoc"), self.retoc_path, rb))
            self.retoc_ver = Choice(card, ["Ask / guess", *retoc.VERSIONS], s.retoc_version or "Ask / guess", width=150)
            self.retoc_extra = SearchEdit("extra arguments (optional)", icon="terminal")
            self.retoc_extra.setText(s.retoc_extra)
            save_rt = Button("Save", kind="brand", icon="save")
            save_rt.clicked.connect(self.save_retoc)
            card.lay.addLayout(hbox(label("Engine version"), self.retoc_ver, self.retoc_extra, save_rt))

        card = self._section(L, "Boot animation")
        self.boot_on = Switch(checked=s.boot_animation)
        self.boot_on.clicked.connect(self.save_boot)
        card.lay.addLayout(hbox(label("Play a boot animation while the game starts"), None, self.boot_on))
        self.boot_color = Choice(card, list(BOOT_COLORS), next(k for k, v in BOOT_COLORS.items() if v == s.boot_color),
                                 width=170)
        self.boot_color.changed.connect(lambda _t: self.save_boot())
        card.lay.addLayout(hbox(label("Screen colour"), None, self.boot_color))
        self.boot_speed_lbl = label(f"{int(s.boot_speed * 100)}%", "brand")
        self.boot_speed = ScaleSlider(lo=50, hi=300, value=int(s.boot_speed * 100))
        self.boot_speed.valueChanged.connect(lambda v: self.boot_speed_lbl.setText(f"{v}%"))
        self.boot_speed.settled.connect(lambda _v: self.save_boot())
        card.lay.addLayout(hbox(label("Speed"), None, self.boot_speed, self.boot_speed_lbl))
        from ..boot_tips import STYLES as TIP_STYLES

        self.boot_tips = Choice(card, list(TIP_STYLES.values()), TIP_STYLES.get(s.boot_tips, TIP_STYLES["both"]),
                                width=170)
        self.boot_tips.changed.connect(lambda _t: self.save_boot())
        card.lay.addLayout(hbox(label("Tips while it boots (Tails' advice, Eggman's complaints)"), None,
                                self.boot_tips))
        preview = OutlineButton("Preview", icon="play_arrow", filled=True)
        preview.clicked.connect(lambda: self.app.boot_animation(self.core.instances.applied_id or None, preview=True))
        card.lay.addLayout(hbox(label("Click or press any key during the animation to skip it.", "muted"), None,
                                preview))

        # ---- downloads ------------------------------------------------------ #
        card = self._section(L, "Downloads & content")
        self.par_lbl = label(str(s.max_concurrent_downloads), "brand")
        self.par = ScaleSlider(lo=1, hi=10, value=s.max_concurrent_downloads)
        self.par.valueChanged.connect(lambda v: self.par_lbl.setText(str(v)))
        self.par.settled.connect(lambda _v: self.save_parallel())
        card.lay.addLayout(hbox(label("Parallel downloads (installing several mods, updates)"), None, self.par,
                                self.par_lbl))
        self.flagged = Switch(checked=s.show_flagged_previews)
        self.flagged.clicked.connect(self.save_flagged)
        card.lay.addLayout(hbox(label("Show preview images for content with a warning"), None, self.flagged))

        # ---- archives (7-Zip / RAR) ------------------------------------------- #
        card = self._section(L, "Archives")
        card.lay.addWidget(label("Mods come as .zip, .7z or .rar. Zip works out of the box; .7z and .rar need "
                                 "7-Zip, and .rar can also use WinRAR / UnRAR. Leave a box empty and the app "
                                 "finds the tool itself.", "muted", wrap=True))
        self.seven_path = SearchEdit("7z.exe - e.g. C:\\Program Files\\7-Zip\\7z.exe", icon="folder_zip")
        self.seven_path.setText(s.sevenzip_path)
        b7 = OutlineButton("Browse…", icon="folder_open")
        b7.clicked.connect(lambda *_: self.browse_tool("sevenzip"))
        card.lay.addLayout(hbox(label("7-Zip"), self.seven_path, b7))
        self.rar_path = SearchEdit("UnRAR.exe / Rar.exe - e.g. C:\\Program Files\\WinRAR\\UnRAR.exe",
                                   icon="folder_zip")
        self.rar_path.setText(s.rar_path)
        brar = OutlineButton("Browse…", icon="folder_open")
        brar.clicked.connect(lambda *_: self.browse_tool("rar"))
        card.lay.addLayout(hbox(label("RAR"), self.rar_path, brar))
        self.rar_prefer = Choice(card, list(RAR_PREFER), key_for(RAR_PREFER, s.rar_prefer), width=260)
        self.rar_prefer.changed.connect(lambda _t: self.save_tools())
        card.lay.addLayout(hbox(label("Open .rar files with"), None, self.rar_prefer))
        for ed in (self.seven_path, self.rar_path):
            ed.editingFinished.connect(self.save_tools)
        self.tools_status = label("", "muted", wrap=True)
        card.lay.addWidget(self.tools_status)
        find = Button("Auto-find", kind="brand", icon="search")
        find.clicked.connect(lambda *_: self.auto_find_tools())
        get7 = Button("Get 7-Zip", kind="ghost", icon="open_in_new")
        get7.clicked.connect(lambda *_: webbrowser.open("https://www.7-zip.org/download.html"))
        getrar = Button("Get WinRAR / UnRAR", kind="ghost", icon="open_in_new")
        getrar.clicked.connect(lambda *_: webbrowser.open("https://www.rarlab.com/download.htm"))
        card.lay.addLayout(hbox(get7, getrar, None, find))
        self._tools_status()

        # ---- warnings --------------------------------------------------------- #
        card = self._section(L, "Warnings")
        self.w_dl = Switch(checked=s.hide_download_warnings)
        card.lay.addLayout(hbox(label("Hide warnings when downloading (no “Install anyway?” questions or problem "
                                      "pop-ups when installing, updating or using links)"), None, self.w_dl))
        self.w_scan = Switch(checked=s.hide_scan_warnings)
        card.lay.addLayout(hbox(label("…also skip GameBanana's file-scan warning (installs files its scan flagged)"),
                                None, self.w_scan))
        self.w_launch = Switch(checked=s.hide_launch_warnings)
        card.lay.addLayout(hbox(label("Hide warnings when launching the game (no pop-ups after Play / Apply, "
                                      "no “Play vanilla?” question)"), None, self.w_launch))
        self.w_text = Choice(card, list(TEXT_WARNINGS), key_for(TEXT_WARNINGS, s.text_warnings), width=300)
        self.w_text.changed.connect(lambda _t: self.save_warnings())
        card.lay.addLayout(hbox(label("Text change warnings (base text not found, unknown keys…)"), None,
                                self.w_text))
        for sw in (self.w_dl, self.w_scan, self.w_launch):
            sw.clicked.connect(lambda *_: self.save_warnings())
        self.w_scan.setEnabled(s.hide_download_warnings)
        shown = Button("Show hidden warnings", kind="ghost", icon="warning")
        shown.clicked.connect(lambda *_: self.show_hidden_warnings())
        card.lay.addLayout(hbox(label("Hidden warnings still show in the status bar, and are kept here.", "muted"),
                                None, shown))

        # ---- storage ---------------------------------------------------------- #
        card = self._section(L, "Storage")
        card.lay.addWidget(label("Every download is stored once and shared by all instances. Applying an instance "
                                 f"links files into {g.mods_label} - instant when the store is on the same drive as "
                                 "the game (and the drive is NTFS), otherwise they're copied.", "muted", wrap=True))
        self.store_lbl = label("")
        self.usage_lbl = label("Calculating size…", "muted")
        card.lay.addWidget(self.store_lbl)
        card.lay.addWidget(self.usage_lbl)
        btns = []
        for text, fn, ic in (("Open store folder", lambda: open_path(self.core.store.root), "folder_open"),
                             ("Move store…", self.move_store, "drive_file_move"),
                             ("Clean up unused files", self.gc, "cleaning_services"),
                             ("Clear GameBanana cache", self.clear_cache, "delete")):
            b = OutlineButton(text, icon=ic)
            b.clicked.connect(fn)
            btns.append(b)
        card.lay.addLayout(hbox(*btns, None))

        # ---- about ------------------------------------------------------------- #
        card = self._section(L, "About")
        seven = find_7zip()
        for line in (
            f"{app_title()} {__version__} - {g.name}",
            f"App data: {self.core.dirs.settings_dir}",
            f"7-Zip: {seven}" if seven else "7-Zip: not found - needed for .7z mods (Settings → Archives)",
            "Extra image formats: Pillow installed" if HAVE_PIL else "Extra image formats: pip install pillow",
            "Free software under the GPL-3.0 licence, with no warranty. Licences: NOTICE.md.",
            "Not affiliated with SEGA, Sonic Team or GameBanana.",
        ):
            card.lay.addWidget(label(line, "muted", wrap=True))
        data = OutlineButton("Open app data folder", icon="folder_open")
        data.clicked.connect(lambda: open_path(self.core.dirs.settings_dir))
        card.lay.addLayout(hbox(data, None))
        L.addStretch(1)
        self.refresh_storage()

    SECTION_ICONS = {"Appearance": "palette", "Mod folders": "folder", "Boot animation": "terminal",
                     "Text changes": "translate",
                     "Transitions": "animation", "Warnings": "warning", "Archives": "folder_zip",
                     "Layout": "aspect_ratio", "Play button": "play_arrow", "Motion & effects": "auto_awesome",
                     "Notifications": "celebration",
                     "Unreal tools": "data_object",
                     "Downloads & content": "download", "Storage": "storage", "About": "info"}

    def _section(self, L, title: str) -> Card:
        """A heading + card; click the heading to fold the card away (remembered)."""
        from ..controls import Collapsible

        L.addSpacing(look().px(8))
        heading = IconLabel(self.SECTION_ICONS.get(title, "sports_esports"), title, "h2", color="brand", size=24)
        card = Card(padding=16)
        folded = title in (self.core.settings.settings_collapsed or [])
        sec = Collapsible(heading, card, open_=not folded, on_change=lambda o, t=title: self._section_folded(t, o))
        L.addWidget(sec.head)
        L.addWidget(card)
        self.sections[title] = sec
        return card

    def _section_folded(self, title: str, is_open: bool) -> None:
        s = self.core.settings
        folded = [t for t in (s.settings_collapsed or []) if t != title]
        if not is_open:
            folded.append(title)
        s.settings_collapsed = folded
        self.core.save_settings()

    def section_text(self, title: str) -> str:
        """Everything a search can match in a section: its title and every label, button, switch label and
        drop-down choice inside it."""
        from PySide6.QtWidgets import QAbstractButton, QLabel

        sec = self.sections[title]
        bits = [title]
        for w in sec.body.findChildren(QLabel):
            bits.append(w.text())
        for w in sec.body.findChildren(QAbstractButton):
            bits.append(w.text())
        for w in sec.body.findChildren(Choice):
            bits += [str(x) for x in (vars(w).get("items_list") or [])]
        return " ".join(str(b) for b in bits).lower()

    def filter_sections(self, text: str) -> None:
        """Search: only the sections that mention every word stay, unfolded; clearing it puts things back."""
        words = [w for w in str(text or "").lower().split() if w]
        shown = 0
        for title, sec in self.sections.items():
            if not words:
                sec.head.setVisible(True)
                sec.body.setVisible(sec.is_open)
                continue
            hay = self.section_text(title)
            hit = all(w in hay for w in words)
            sec.head.setVisible(hit)
            sec.body.setVisible(hit)
            shown += hit
        self.search_note.setText("" if not words else (f"{shown} section(s)" if shown else "Nothing matches"))

    def fold_all(self, open_: bool) -> None:
        for sec in self.sections.values():
            sec.set_open(open_)

    # ---- handlers ------------------------------------------------------------ #
    # ---- layout + play button ----------------------------------------------- #
    def _build_layout_and_play(self, L) -> None:
        from ..controls import PLAY_DIRECTIONS, PLAY_GRADIENTS, PLAY_SIZES, PLAY_STYLES, PLAY_WIDTHS, PlayButton

        s = self.core.settings

        def pick(d, v):
            return next((k for k, x in d.items() if x == v), next(iter(d)))

        card = self._section(L, "Layout")
        self.fit_sw = Switch(checked=s.fit_window)
        self.fit_sw.clicked.connect(lambda *_: self.save_layout())
        card.lay.addLayout(hbox(label("Fit Home and Library to the window: no scrolling - cards that don't fit go "
                                      "on pages (◀ 1 / 3 ▶), so nothing jumps while images load", wrap=True),
                                None, self.fit_sw))
        self.cw_lbl = label("", "brand")
        self.cw = ScaleSlider(lo=200, hi=700, value=int(s.loadout_card_width))
        self.cw.valueChanged.connect(lambda v: self.cw_lbl.setText(f"{v} px"))
        self.cw.settled.connect(lambda _v: self.save_layout())
        self.cw_lbl.setText(f"{self.cw.value()} px")
        card.lay.addLayout(hbox(label("Loadout card width"), None, self.cw, self.cw_lbl))
        self.ch_lbl = label("", "brand")
        self.ch = ScaleSlider(lo=60, hi=400, value=int(s.loadout_card_height or 60))
        self.ch.valueChanged.connect(lambda v: self.ch_lbl.setText("auto" if v <= 60 else f"{v} px"))
        self.ch.settled.connect(lambda _v: self.save_layout())
        self.ch_lbl.setText("auto" if self.ch.value() <= 60 else f"{self.ch.value()} px")
        card.lay.addLayout(hbox(label("Loadout card length (far left = as tall as needed)"), None, self.ch,
                                self.ch_lbl))

        card = self._section(L, "Play button")
        self.pb_style = Choice(card, list(PLAY_STYLES), pick(PLAY_STYLES, s.play_style), width=220)
        self.pb_grad = Choice(card, list(PLAY_GRADIENTS), pick(PLAY_GRADIENTS, s.play_gradient)
                              if s.play_gradient in ("accent", "custom") else
                              (s.play_gradient if s.play_gradient in PLAY_GRADIENTS else "Game accent"), width=200)
        card.lay.addLayout(hbox(label("Look"), None, self.pb_style, label("colours", "muted"), self.pb_grad))
        self.pb_c1 = Button("", kind="neutral", height=30)
        self.pb_c2 = Button("", kind="neutral", height=30)
        self.pb_c1.clicked.connect(lambda *_: self.pick_play_color(1))
        self.pb_c2.clicked.connect(lambda *_: self.pick_play_color(2))
        self.pb_dir = Choice(card, list(PLAY_DIRECTIONS), pick(PLAY_DIRECTIONS, s.play_gradient_dir), width=170)
        self.pb_anim = Switch(checked=s.play_animated)
        card.lay.addLayout(hbox(label("Custom colours"), self.pb_c1, self.pb_c2, None, self.pb_dir,
                                label("moving", "muted"), self.pb_anim))
        self.pb_size = Choice(card, list(PLAY_SIZES), pick(PLAY_SIZES, s.play_size), width=140)
        self.pb_width = Choice(card, list(PLAY_WIDTHS), pick(PLAY_WIDTHS, s.play_width), width=160)
        card.lay.addLayout(hbox(label("Size"), None, self.pb_size, label("width", "muted"), self.pb_width))
        self.pb_preview = PlayButton("Play")
        card.lay.addLayout(hbox(label("Preview", "muted"), None, self.pb_preview))
        for ch in (self.pb_style, self.pb_grad, self.pb_dir, self.pb_size, self.pb_width):
            ch.changed.connect(lambda _t: self.save_play())
        self.pb_anim.clicked.connect(lambda *_: self.save_play())
        self._color_swatches()

    def save_layout(self) -> None:
        s = self.core.settings
        fit_changed = s.fit_window != self.fit_sw.isChecked()
        s.fit_window = self.fit_sw.isChecked()
        s.loadout_card_width = int(self.cw.value())
        s.loadout_card_height = 0 if self.ch.value() <= 60 else int(self.ch.value())
        self.core.save_settings()
        self.app.apply_effect_settings()
        self.app.toast("Layout saved - " + ("Home and Library now fit the window" if s.fit_window and fit_changed
                                             else "it applies when you open Home or Library"))

    def save_play(self) -> None:
        from ..controls import PLAY_DIRECTIONS, PLAY_GRADIENTS, PLAY_SIZES, PLAY_STYLES, PLAY_WIDTHS

        s = self.core.settings
        s.play_style = PLAY_STYLES.get(self.pb_style.value(), "glow")
        g = PLAY_GRADIENTS.get(self.pb_grad.value(), "accent")
        s.play_gradient = g if g in ("accent", "custom") else self.pb_grad.value()
        s.play_gradient_dir = PLAY_DIRECTIONS.get(self.pb_dir.value(), "horizontal")
        s.play_animated = self.pb_anim.isChecked()
        s.play_size = PLAY_SIZES.get(self.pb_size.value(), "medium")
        s.play_width = PLAY_WIDTHS.get(self.pb_width.value(), "auto")
        self.core.save_settings()
        self.app.apply_effect_settings()
        look().refresh()            # every Play button re-styles (size, colours, text colour)
        self._color_swatches()

    def pick_play_color(self, which: int) -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog

        s = self.core.settings
        cur = QColor(s.play_color1 if which == 1 else s.play_color2)
        c = QColorDialog.getColor(cur, self, "Play button colour")
        if not c.isValid():
            return
        if which == 1:
            s.play_color1 = c.name()
        else:
            s.play_color2 = c.name()
        self.pb_grad.set_value("Custom colours")
        if self.pb_style.value() == "Rainbow glow ring":
            self.pb_style.set_value("Gradient")
        self.save_play()

    def _color_swatches(self) -> None:
        s = self.core.settings
        for btn, col in ((self.pb_c1, s.play_color1), (self.pb_c2, s.play_color2)):
            btn.setText(col)
            btn.setStyleSheet("")
            btn.setToolTip("Pick a colour")
            btn.set_icon("palette")

    def save_look_options(self) -> None:
        from .. import iconfx, icons
        from ..controls import MENU_ANIMS, NAV_INDICATORS

        s = self.core.settings
        new_set = icons.SETS.get(self.ic_set.value(), "material")
        changed_set = new_set != s.icon_set
        s.icon_set = new_set
        s.icon_anim = iconfx.STYLES.get(self.ic_anim.value(), "semantic")
        s.icon_anim_hover = self.ic_hover.isChecked()
        s.nav_hover = self.nav_hover.isChecked()
        s.nav_indicator = NAV_INDICATORS.get(self.nav_ind.value(), "bar")
        s.menu_anim = MENU_ANIMS.get(self.menu_anim.value(), "morph")
        s.menu_text_morph = self.menu_text.isChecked()
        self.core.save_settings()
        self.app.apply_effect_settings()
        for b in self.app.nav.values():
            b.update()
        self.app.collapse_btn.update()
        if changed_set:   # rebuild this page so every icon on it is redrawn in the new set
            pos = self.scroll.verticalScrollBar().value()
            self.app.navigate("settings", _push=False, _transition="none")
            self.app.page.scroll.verticalScrollBar().setValue(pos)
        else:
            self._icon_preview()

    def _icon_preview(self) -> None:
        """A strip of a few icons in the chosen set."""
        from PySide6.QtGui import QPainter, QPixmap
        from PySide6.QtCore import Qt as _Qt

        from ..icons import pixmap

        n, sz = 6, look().px(20)
        gap = look().px(6)
        strip = QPixmap(n * (sz + gap), sz)
        strip.fill(_Qt.transparent)
        p = QPainter(strip)
        for i, name in enumerate(("home", "download", "settings", "delete", "search", "favorite")):
            p.drawPixmap(i * (sz + gap), 0, pixmap(name, sz, "text"))
        p.end()
        self.ic_preview.setPixmap(strip)

    def set_font(self, text: str) -> None:
        from .. import fonts

        mode = fonts.CHOICES.get(text, "bundled")
        s = self.core.settings
        if mode == "custom" and not (s.custom_font_family or s.custom_font_file):
            self.pick_font()                         # nothing picked yet: open the picker straight away
            return
        s.ui_font = mode
        self._apply_font()

    def pick_font(self) -> None:
        """Any installed font (searchable, with a preview) or a font file."""
        from .. import fonts
        from ..fontpicker import FontPicker

        s = self.core.settings
        dlg = FontPicker(self, fonts.custom_family() or s.custom_font_family, s.custom_font_file)
        if dlg.exec() and dlg.family:
            s.custom_font_family, s.custom_font_file = dlg.family, dlg.file
            s.ui_font = "custom"
        self.font_choice.set_value(next((k for k, v in fonts.CHOICES.items() if v == s.ui_font),
                                        next(iter(fonts.CHOICES))))
        self._apply_font()

    def _apply_font(self) -> None:
        from .. import fonts

        s = self.core.settings
        self.core.save_settings()
        fonts.set_mode(s.ui_font, s.custom_font_family, s.custom_font_file)
        self._show_font_name()
        look().refresh()

    def _show_font_name(self) -> None:
        from .. import fonts

        s = self.core.settings
        fam = fonts.custom_family() or s.custom_font_family
        self.font_name.setText(fam if s.ui_font == "custom" and fam else "")

    def set_theme(self, text: str) -> None:
        self.core.settings.theme = THEMES.get(text, "dark")
        self.core.save_settings()
        look().set_theme(self.core.settings.theme)
        self.app.apply_theme_settings()
        for sw in getattr(self, "swatches", []):
            sw.update()

    # ---- the 20 themes + animated background ---------------------------------- #
    def _build_theme_gallery(self, card) -> None:
        from .. import themes
        from ..theme_picker import ThemeSwatch

        s = self.core.settings
        card.lay.addWidget(label("Colour theme - each comes in light and dark (pick above). Homebrew has the "
                                 "Homebrew Channel's bubbles and waves: click a bubble to pop it.", "muted",
                                 wrap=True))
        self.swatches = [ThemeSwatch(t, self.pick_theme) for t in themes.THEMES]
        grid = ResponsiveGrid(min_col=160, max_cols=6)
        grid.set_widgets(self.swatches)
        card.lay.addWidget(grid)
        for sw in self.swatches:
            sw.selected = sw.theme.key == themes.get(s.color_theme).key

        def pick(d, v):
            return next((k for k, x in d.items() if x == v), next(iter(d)))

        self.bd_style = Choice(card, list(themes.BACKDROPS), pick(themes.BACKDROPS, s.backdrop), width=230)
        self.bd_fps = Choice(card, list(BACKDROP_FPS), pick(BACKDROP_FPS, s.backdrop_fps), width=170)
        card.lay.addLayout(hbox(label("Animated background"), None, self.bd_style, self.bd_fps))
        self.bd_bubbles_lbl = label("", "brand")
        self.bd_bubbles = ScaleSlider(lo=0, hi=40, value=int(s.bubbles))
        self.bd_bubbles.valueChanged.connect(lambda v: self.bd_bubbles_lbl.setText("by time of day" if v == 0
                                                                                   else str(v)))
        self.bd_bubbles.settled.connect(lambda _v: self.save_backdrop())
        self.bd_bubbles_lbl.setText("by time of day" if self.bd_bubbles.value() == 0 else str(self.bd_bubbles.value()))
        self.bd_pop = Switch(checked=s.bubble_pop)
        self.bd_waves = Switch(checked=s.backdrop_waves)
        card.lay.addLayout(hbox(label("Bubbles"), None, self.bd_bubbles, self.bd_bubbles_lbl,
                                label("pop on click", "muted"), self.bd_pop, label("waves", "muted"),
                                self.bd_waves))
        for ch in (self.bd_style, self.bd_fps):
            ch.changed.connect(lambda _t: self.save_backdrop())
        for sw in (self.bd_pop, self.bd_waves):
            sw.clicked.connect(lambda *_: self.save_backdrop())

    def pick_theme(self, key: str) -> None:
        self.core.settings.color_theme = key
        self.core.save_settings()
        for sw in self.swatches:
            sw.selected = sw.theme.key == key
            sw.update()
        self.app.apply_theme_settings()
        from .. import themes

        self.app.toast(f"Theme: {themes.get(key).name}")

    def save_backdrop(self) -> None:
        from .. import themes

        s = self.core.settings
        s.backdrop = themes.BACKDROPS.get(self.bd_style.value(), "theme")
        s.backdrop_fps = BACKDROP_FPS.get(self.bd_fps.value(), -1)
        s.bubbles = int(self.bd_bubbles.value())
        s.bubble_pop = self.bd_pop.isChecked()
        s.backdrop_waves = self.bd_waves.isChecked()
        self.core.save_settings()
        self.app.apply_theme_settings()

    def browse_text_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Folder with the game's text", self.text_dir.text())
        if d:
            self.text_dir.setText(d)
            self.save_text()

    def browse_repak(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Find repak", self.repak.text(), "repak (repak*);;All files (*)")
        if path:
            self.repak.setText(path)
            self.save_text()

    def save_text(self) -> None:
        from pathlib import Path

        from ...cw import text as cwtext

        s = self.core.settings
        d, rp = self.text_dir.text().strip(), self.repak.text().strip()
        if d and not cwtext.available_languages(Path(d)):
            motion.shake(self.text_dir)
            self.app.toast("No <language>/Game.locres in that folder", "warn")
            return
        if rp and not Path(rp).is_file():
            motion.shake(self.repak)
            self.app.toast("That repak file doesn't exist", "warn")
            return
        s.text_merge, s.text_base_dir, s.repak_path = self.text_on.isChecked(), d, rp
        self.core.save_settings()
        base = self.core.instances.text_base()
        langs = cwtext.available_languages(base) if base else []
        self.text_status.setText(f"Game text found for: {', '.join(langs)} ({base})" if langs else
                                 "Game text not found yet.")
        aid = self.core.instances.applied_id
        if aid:
            self.app.mutate(lambda: self.core.instances.rebuild_text(aid),
                            lambda probs: (self.app.toast("Text changes rebuilt"),
                                           self.app.show_problems(probs, "Text changes")),
                            status="Rebuilding text…")
        else:
            self.app.toast("Text settings saved.")

    def save_prefix(self) -> None:
        self.core.settings.load_order_prefix = self.prefix_sw.isChecked()
        self.core.save_settings()
        aid = self.core.instances.applied_id
        if aid:
            self.app.mutate(lambda: self.core.instances.apply(aid), lambda probs: (
                self.app.toast("Load order applied."), self.app.show_problems(probs)), status="Renaming mods…")

    def save_transitions(self) -> None:
        from .. import transitions as tr

        s = self.core.settings
        s.page_transition = tr.PAGE_STYLES.get(self.tr_page.value(), "slide")
        s.page_distance = tr.DISTANCES.get(self.tr_dist.value(), 8)
        s.button_feedback = tr.BUTTON_STYLES.get(self.tr_btn.value(), "press")
        s.transition_speed = tr.SPEEDS.get(self.tr_speed.value(), 1.0)
        s.tab_style = tr.TAB_STYLES.get(self.tr_tabs.value(), "crossfade")
        s.tab_transitions = s.tab_style != "none"
        s.dialog_fade = self.tr_dialogs.isChecked()
        self.core.save_settings()
        self.app.apply_transition_settings()

    def preview_transition(self) -> None:
        """Replay the page change on this page (forward, then back after a moment)."""
        from PySide6.QtCore import QTimer

        app = self.app
        self.save_transitions()

        def go(direction):
            pos = app.page.scroll.verticalScrollBar().value() if hasattr(app.page, "scroll") else 0
            app.navigate("settings", _push=False, _direction=direction)
            if hasattr(app.page, "scroll"):
                app.page.scroll.verticalScrollBar().setValue(pos)

        go(1)
        QTimer.singleShot(700, lambda: go(-1))

    def browse_retoc(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Find retoc", self.retoc_path.text(),
                                              "retoc (retoc*.exe retoc*);;All files (*)")
        if path:
            self.retoc_path.setText(path)
            self.save_retoc()

    def save_retoc(self) -> None:
        from pathlib import Path

        s = self.core.settings
        p = self.retoc_path.text().strip()
        if p and not Path(p).is_file():
            motion.shake(self.retoc_path)
            self.app.toast("That retoc file doesn't exist", "warn")
            return
        s.retoc_path = p
        s.retoc_version = "" if self.retoc_ver.value().startswith("Ask") else self.retoc_ver.value()
        s.retoc_extra = self.retoc_extra.text().strip()
        self.core.save_settings()
        self.app.toast("Unreal tools saved.")

    def _build_effects(self, L, key_for) -> None:
        from .. import magic
        from ..motionlab import FeelPreview
        from ..physics import FEELS

        s = self.core.settings
        card = self._section(L, "Motion & effects")
        card.lay.addWidget(label("Choose how the app feels. Buttons, toggles, the menu, highlights and pop-ins move on "
                                 "a spring (Motion's physics); the effects below are from Magic UI.", "muted",
                                 wrap=True))
        self.fx_fps = Choice(card, list(motion.FPS_CHOICES),
                             next((k for k, v in motion.FPS_CHOICES.items() if v == s.anim_fps), "60 fps (smooth)"),
                             width=200)
        self.fx_fps.changed.connect(lambda _t: self.save_effects())
        card.lay.addLayout(hbox(IconLabel("speed", "Frame rate"), label("backgrounds, beams, shimmer, icons, boot "
                                                                       "screen", "muted"), None, self.fx_fps))
        self.feels = {desc: key for key, (desc, _sp) in FEELS.items()}
        self.fx_feel = Choice(card, list(self.feels), key_for(self.feels, s.feel), width=320)
        self.fx_feel.changed.connect(lambda _t: self.save_effects(preview=True))
        card.lay.addLayout(hbox(IconLabel("speed", "Feel"), None, self.fx_feel))

        self.fx_custom = QWidget()
        cl = QVBoxLayout(self.fx_custom)
        cl.setContentsMargins(0, 0, 0, 0)
        self.fx_k = ScaleSlider(lo=10, hi=1000, value=int(s.feel_stiffness))
        self.fx_c = ScaleSlider(lo=0, hi=150, value=int(s.feel_damping))
        self.fx_m = ScaleSlider(lo=1, hi=50, value=int(round(s.feel_mass * 10)))
        self.fx_vals = {}
        for name, sl, fmt in (("Stiffness", self.fx_k, str), ("Damping", self.fx_c, str),
                              ("Mass", self.fx_m, lambda v: f"{v / 10:.1f}")):
            val = label(fmt(sl.value()), "brand")
            sl.valueChanged.connect(lambda v, val=val, fmt=fmt: val.setText(fmt(v)))
            sl.settled.connect(lambda _v: self.save_effects(preview=True))
            cl.addLayout(hbox(label(name), None, sl, val))
        self.fx_custom.setVisible(s.feel == "custom")
        card.lay.addWidget(self.fx_custom)

        self.feel_preview = FeelPreview(height=130)
        replay = Button("Replay", kind="ghost", icon="replay")
        replay.clicked.connect(lambda *_a: self.feel_preview.replay())
        card.lay.addWidget(self.feel_preview)
        card.lay.addLayout(hbox(label("Higher stiffness = faster, lower damping = more bounce, more mass = heavier.",
                                      "muted"), None, replay))

        self.fx_entr = Choice(card, list(magic.ENTRANCES), key_for(magic.ENTRANCES, s.entrance), width=220)
        self.fx_stag = Choice(card, list(STAGGERS), key_for(STAGGERS, s.entrance_stagger), width=160)
        card.lay.addLayout(hbox(label("Cards and rows appear"), None, self.fx_entr, self.fx_stag))
        self.fx_click = Choice(card, list(magic.CLICKS), key_for(magic.CLICKS, s.click_effect), width=220)
        card.lay.addLayout(hbox(label("Click effect"), None, self.fx_click))
        self.fx_hover = Choice(card, list(magic.HOVERS), key_for(magic.HOVERS, s.card_hover), width=220)
        card.lay.addLayout(hbox(label("Hovering a card"), None, self.fx_hover))
        self.fx_title = Choice(card, list(magic.TITLES), key_for(magic.TITLES, s.title_effect), width=220)
        card.lay.addLayout(hbox(label("Page titles"), None, self.fx_title))
        self.fx_bg = Choice(card, list(magic.BACKGROUNDS), key_for(magic.BACKGROUNDS, s.banner_bg), width=220)
        card.lay.addLayout(hbox(label("Home banner background"), None, self.fx_bg))
        from .. import loaders

        self.fx_loader = Choice(card, list(loaders.LOADERS), key_for(loaders.LOADERS, s.loader_style), width=220)
        self.fx_lspeed = Choice(card, list(loaders.SPEEDS), key_for(loaders.SPEEDS, s.loader_speed), width=150)
        self.fx_lsize = Choice(card, list(loaders.SIZES), key_for(loaders.SIZES, s.loader_size), width=110)
        card.lay.addLayout(hbox(label("Loading animation"), None, self.fx_loader, self.fx_lspeed, self.fx_lsize))
        self.fx_progress = Choice(card, list(loaders.PROGRESS), key_for(loaders.PROGRESS, s.progress_style),
                                  width=220)
        card.lay.addLayout(hbox(label("Progress while saving options"), None, self.fx_progress))
        self.fx_check = Choice(card, list(loaders.CHECKS), key_for(loaders.CHECKS, s.check_style), width=260)
        card.lay.addLayout(hbox(label("Saved check"), None, self.fx_check))
        self.fx_beamcol = Choice(card, list(magic.BEAM_COLORS), key_for(magic.BEAM_COLORS, s.beam_colors), width=260)
        card.lay.addLayout(hbox(label("Beam colours (border beam, mod → game beam)"), None, self.fx_beamcol))
        self.fx_gint = Choice(card, list(GLOW_INTENSITY), key_for(GLOW_INTENSITY, s.glow_intensity), width=130)
        self.fx_gblur = Choice(card, list(GLOW_BLUR), key_for(GLOW_BLUR, s.glow_blur), width=130)
        self.fx_grange = Choice(card, list(GLOW_RANGE), key_for(GLOW_RANGE, s.glow_range), width=130)
        card.lay.addLayout(hbox(label("Hover glow on options"), None, label("Intensity", "muted"), self.fx_gint,
                                label("Blur", "muted"), self.fx_gblur, label("Range", "muted"), self.fx_grange))
        for ch in (self.fx_entr, self.fx_stag, self.fx_click, self.fx_hover, self.fx_title, self.fx_bg,
                   self.fx_loader, self.fx_lspeed, self.fx_lsize, self.fx_progress, self.fx_check, self.fx_beamcol,
                   self.fx_gint, self.fx_gblur, self.fx_grange):
            ch.changed.connect(lambda _t: self.save_effects())

        self.fx_shimmer = Choice(card, list(magic.SHIMMER_STYLES), key_for(magic.SHIMMER_STYLES, s.shimmer_style),
                                 width=240)
        self.fx_shimmer.changed.connect(lambda _t: self.save_effects())
        card.lay.addLayout(hbox(label("Shimmer style (Play button)"), None, self.fx_shimmer))
        self.fx_switches = {}
        for key, text in (("shimmer", "Shimmer on the Play button"),
                          ("border_beam", "Border beam round the applied loadout"),
                          ("dock_rail", "Menu icons grow on hover (dock)"),
                          ("number_ticker", "Numbers count up on a spring"),
                          ("pulse_play", "Play button pulses now and then"),
                          ("config_anim", "Animate the Configure dialog and saving options"),
                          ("smooth_scroll", "Smooth mouse-wheel scrolling (glides instead of jumping)"),
                          ("status_loader", "Status bar shows the loading animation (instead of the equaliser)"),
                          ("crt_overlay", "CRT scanlines over the whole window (HEROS terminal)"),
                          ("beam_shimmer", "Shimmer along the border beam and the mod → game beam"),
                          ("hover_glow", "Options shimmer inside and glow outside under the mouse (Configure)")):
            sw = Switch(checked=bool(getattr(s, key)))
            sw.clicked.connect(lambda *_: self.save_effects())
            self.fx_switches[key] = sw
            card.lay.addLayout(hbox(label(text), None, sw))
        gallery = Button("Open animation gallery", kind="brand", icon="auto_awesome")
        gallery.clicked.connect(lambda: self.app.navigate("motionlab"))
        card.lay.addLayout(hbox(label("Try every effect live, then pick one with “Use this”.", "muted"), None, gallery))

    # ---- notifications ------------------------------------------------------ #
    def _build_notifications(self, L, key_for) -> None:
        from .. import notify

        s = self.core.settings
        card = self._section(L, "Notifications")
        card.lay.addWidget(label("How messages like “Installed” or “Switched” appear. The Xbox and achievement "
                                 "pop-ups are animated and can show an icon or your own picture.", "muted",
                                 wrap=True))
        self.nt_style = Choice(card, list(notify.STYLES), key_for(notify.STYLES, s.notify_style), width=230)
        card.lay.addLayout(hbox(label("Style"), None, self.nt_style))
        self.nt_color = Choice(card, list(notify.COLORS), key_for(notify.COLORS, s.notify_color), width=200)
        self.nt_secs = Choice(card, list(notify.SECONDS), key_for(notify.SECONDS, s.notify_seconds), width=170)
        card.lay.addLayout(hbox(label("Colour"), None, self.nt_color, label("Stays for"), self.nt_secs))
        self.nt_media = Choice(card, list(notify.MEDIA), key_for(notify.MEDIA, s.notify_media), width=140)
        self.nt_icon = Choice(card, list(notify.ICONS), key_for(notify.ICONS, s.notify_icon), width=200)
        self.nt_logo = Switch(checked=s.notify_logo)
        self.nt_logo.clicked.connect(lambda *_: self.save_notifications())
        card.lay.addLayout(hbox(label("Show the trophy / logo"), self.nt_logo, None, self.nt_media, self.nt_icon))
        self.nt_ease = Choice(card, list(notify.EASES), key_for(notify.EASES, s.notify_ease), width=260)
        self.nt_speed = Choice(card, list(notify.SPEEDS), key_for(notify.SPEEDS, s.notify_speed), width=150)
        card.lay.addLayout(hbox(label("Animation"), None, self.nt_ease, self.nt_speed))
        self.nt_pic = SearchEdit("Picture for the logo (png / jpg - cropped round)", icon="image")
        self.nt_pic.setText(s.notify_picture)
        pb = OutlineButton("Browse…", icon="folder_open")
        pb.clicked.connect(self.browse_notify_picture)
        card.lay.addLayout(hbox(self.nt_pic, pb))
        self.nt_title = SearchEdit("First line (empty = the app's name, or “Achievement unlocked”)", icon="title")
        self.nt_title.setText(s.notify_title)
        self.nt_pos = Choice(card, list(notify.POSITIONS), key_for(notify.POSITIONS, s.notify_position), width=170)
        card.lay.addLayout(hbox(self.nt_title, self.nt_pos))
        test = Button("Show a test notification", kind="brand", icon="celebration")
        test.clicked.connect(self.test_notification)
        save = Button("Save", kind="neutral", icon="save")
        save.clicked.connect(lambda *_a: self.save_notifications())
        card.lay.addLayout(hbox(None, save, test))
        for ch in (self.nt_style, self.nt_color, self.nt_secs, self.nt_media, self.nt_icon, self.nt_pos,
                   self.nt_ease, self.nt_speed):
            ch.changed.connect(lambda _t: self.save_notifications())

    def browse_notify_picture(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Picture for notifications", self.nt_pic.text(),
                                              "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;All files (*)")
        if path:
            self.nt_pic.setText(path)
            self.nt_media.set_value("Picture")
            self.save_notifications()

    def save_notifications(self) -> None:
        from .. import notify

        s = self.core.settings
        s.notify_style = notify.STYLES.get(self.nt_style.value(), "toast")
        s.notify_color = notify.COLORS.get(self.nt_color.value(), "accent")
        s.notify_seconds = notify.SECONDS.get(self.nt_secs.value(), 4.5)
        s.notify_media = notify.MEDIA.get(self.nt_media.value(), "icon")
        s.notify_icon = notify.ICONS.get(self.nt_icon.value(), "trophy")
        s.notify_picture = self.nt_pic.text().strip()
        s.notify_title = self.nt_title.text().strip()
        s.notify_position = notify.POSITIONS.get(self.nt_pos.value(), "bottom")
        s.notify_logo = self.nt_logo.isChecked()
        s.notify_ease = notify.EASES.get(self.nt_ease.value(), "smooth")
        s.notify_speed = notify.SPEEDS.get(self.nt_speed.value(), 1.0)
        self.core.save_settings()
        self.app.apply_effect_settings()

    def test_notification(self) -> None:
        self.save_notifications()
        self.app.toast("Test - 12 mods installed, ready to play")

    def save_effects(self, preview: bool = False) -> None:
        from .. import magic

        s = self.core.settings
        s.anim_fps = motion.FPS_CHOICES.get(self.fx_fps.value(), 60)
        s.feel = self.feels.get(self.fx_feel.value(), "smooth")
        s.feel_stiffness = float(self.fx_k.value())
        s.feel_damping = float(self.fx_c.value())
        s.feel_mass = self.fx_m.value() / 10
        s.entrance = magic.ENTRANCES.get(self.fx_entr.value(), "blurfade")
        s.entrance_stagger = STAGGERS.get(self.fx_stag.value(), 40)
        s.click_effect = magic.CLICKS.get(self.fx_click.value(), "ripple")
        s.card_hover = magic.HOVERS.get(self.fx_hover.value(), "spotlight")
        s.title_effect = magic.TITLES.get(self.fx_title.value(), "scramble")
        s.banner_bg = magic.BACKGROUNDS.get(self.fx_bg.value(), "particles")
        from .. import loaders

        s.loader_style = loaders.LOADERS.get(self.fx_loader.value(), "typing")
        s.loader_speed = loaders.SPEEDS.get(self.fx_lspeed.value(), 1.0)
        s.loader_size = loaders.SIZES.get(self.fx_lsize.value(), 1.0)
        s.progress_style = loaders.PROGRESS.get(self.fx_progress.value(), "ring")
        s.shimmer_style = magic.SHIMMER_STYLES.get(self.fx_shimmer.value(), "glint")
        s.check_style = loaders.CHECKS.get(self.fx_check.value(), "circle")
        s.beam_colors = magic.BEAM_COLORS.get(self.fx_beamcol.value(), "magic")
        s.glow_intensity = GLOW_INTENSITY.get(self.fx_gint.value(), 0.6)
        s.glow_blur = GLOW_BLUR.get(self.fx_gblur.value(), 12.0)
        s.glow_range = GLOW_RANGE.get(self.fx_grange.value(), 8.0)
        for key, sw in self.fx_switches.items():
            setattr(s, key, sw.isChecked())
        self.core.save_settings()
        self.app.apply_effect_settings()
        self.fx_custom.setVisible(s.feel == "custom")
        if preview:
            self.feel_preview.set_spring(None)

    def browse_tool(self, which: str) -> None:
        box = self.seven_path if which == "sevenzip" else self.rar_path
        filt = ("7-Zip (7z.exe 7z 7zz 7za);;All files (*)" if which == "sevenzip"
                else "RAR tools (UnRAR.exe Rar.exe unrar rar unar);;All files (*)")
        path, _ = QFileDialog.getOpenFileName(self, "Find 7-Zip" if which == "sevenzip" else "Find UnRAR / WinRAR",
                                              box.text(), filt)
        if path:
            box.setText(path)
            self.save_tools()

    def save_tools(self) -> None:
        from pathlib import Path

        s = self.core.settings
        for box, key in ((self.seven_path, "sevenzip_path"), (self.rar_path, "rar_path")):
            p = box.text().strip().strip('"')
            if p and not Path(p).is_file():
                motion.shake(box)
                self.app.toast(f"{p} doesn't exist", "warn")
                continue
            setattr(s, key, p)
        s.rar_prefer = RAR_PREFER.get(self.rar_prefer.value(), "auto")
        self.core.save_settings()
        self._tools_status()

    def auto_find_tools(self) -> None:
        found = self.core.auto_find_tools(force=True)
        self.seven_path.setText(self.core.settings.sevenzip_path)
        self.rar_path.setText(self.core.settings.rar_path)
        self._tools_status()
        hits = [v for v in found.values() if v]
        self.app.toast(f"Found {len(hits)} of 2 tools" if hits else "Didn't find 7-Zip or WinRAR/UnRAR",
                       "ok" if len(hits) == 2 else "warn")

    def _tools_status(self) -> None:
        from ...install import extract

        r = extract.tool_report()
        seven = f"7-Zip: {r['7zip']}" if r["7zip"] else "7-Zip: not found"
        rar = f"RAR: {r['rar']}" if r["rar"] else "WinRAR/UnRAR: not found"
        z7 = r["7z_with"] or "nothing found - install 7-Zip"
        rr = r["rar_with"] or "nothing found - install 7-Zip or WinRAR"
        self.tools_status.setText(f"{seven}\n{rar}\n.7z files open with {z7}; .rar files open with {rr}.")

    def save_warnings(self) -> None:
        s = self.core.settings
        s.hide_download_warnings = self.w_dl.isChecked()
        s.hide_scan_warnings = self.w_scan.isChecked() and s.hide_download_warnings
        s.hide_launch_warnings = self.w_launch.isChecked()
        s.text_warnings = TEXT_WARNINGS.get(self.w_text.value(), "show")
        self.w_scan.setEnabled(s.hide_download_warnings)
        if not s.hide_download_warnings and self.w_scan.isChecked():
            self.w_scan.set_checked(False)
        self.core.save_settings()

    def show_hidden_warnings(self) -> None:
        hidden = list(self.app.hidden_warnings)
        if not hidden:
            self.app.toast("No hidden warnings this session.")
            return
        QMessageBox.information(self, "Hidden warnings", "\n".join(hidden[-40:]))

    def save_motion(self) -> None:
        s = self.core.settings
        s.reduce_motion, s.celebrations = self.reduce.isChecked(), self.party.isChecked()
        self.core.save_settings()
        motion.set_reduce_motion(s.reduce_motion)
        motion.set_celebrations(s.celebrations)

    def apply_scale(self) -> None:
        user = self.scale.value() / 100
        self.core.settings.ui_scale = user
        self.core.settings.auto_scale = self.auto.isChecked()
        self.core.save_settings()
        look().set_scale(user_scale=user, auto_scale=self.auto.isChecked())

    def browse_path(self) -> None:
        p = QFileDialog.getExistingDirectory(self, f"Choose the '{games.active().install_dir}' folder")
        if p:
            self.path.setText(p)
            self.save_path()

    def detect_path(self) -> None:
        found = launcher.find_game()
        if not found:
            motion.shake(self.path)
            QMessageBox.warning(self, "Not found", f"Couldn't find {games.active().name} in your Steam libraries.")
            return
        self.path.setText(str(found))
        self.save_path()

    def save_path(self) -> None:
        try:
            root = self.core.set_game_path(self.path.text().strip())
        except Exception as e:  # noqa: BLE001
            motion.shake(self.path)
            self.app.show_error(e)
            return
        self.path.setText(str(root))
        self.refresh_storage()
        self.app.toast(f"Game folder set to {root}")

    def save_args(self) -> None:
        self.core.settings.launch_args = self.args.text().strip()
        self.core.save_settings()
        self.app.toast("Launch options saved.")

    def save_parallel(self) -> None:
        self.core.settings.max_concurrent_downloads = int(self.par.value())
        self.core.save_settings()

    def save_flagged(self) -> None:
        self.core.settings.show_flagged_previews = self.flagged.isChecked()
        self.core.save_settings()

    def refresh_storage(self) -> None:
        self.store_lbl.setText(f"Store: {self.core.store.root}")
        self.app.run_bg(self.core.store.disk_usage, lambda n: self.usage_lbl.setText(f"Using {fmt_size(n) or '0 B'}"),
                        quiet=True, on_error=lambda e: None)

    def move_store(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Choose an EMPTY folder for the content store")
        if p:
            self.app.mutate(lambda: self.core.move_store(p),
                            lambda _r: (self.refresh_storage(), self.app.toast("Content store moved.")),
                            status="Moving content store…")

    def gc(self) -> None:
        self.app.mutate(self.core.store.collect_garbage,
                        lambda r: (self.refresh_storage(),
                                   self.app.toast(f"Removed {r[0]} unused download(s), freed "
                                                  f"{fmt_size(r[1]) if r[1] else '0 B'}.")),
                        status="Cleaning up…")

    def _show_default_mods(self) -> None:
        d = self.core.default_mods_dir()
        cur = self.core.settings.mods_dir_override
        self.default_mods.setText(f"Default: {d}" + (f"\nIn use: {cur}" if cur else "") if d else
                                  "Set the game folder first to see the default.")

    def browse_mods(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Choose the folder mods should go in")
        if p:
            self.mods_path.setText(p)
            self.save_mods_dir()

    def save_mods_dir(self) -> None:
        path = self.mods_path.text().strip()
        if path == self.core.settings.mods_dir_override:
            return

        def done(new):
            self._show_default_mods()
            self.app.toast(f"Mods folder: {new}")

        self.app.mutate(lambda: self.core.set_mods_dir(path), done, status="Moving mods to the new folder…")

    def _fill_scan_list(self) -> None:
        self.scan_list.clear()
        for d in self.core.settings.scan_dirs:
            self.scan_list.addItem(d)
        if not self.core.settings.scan_dirs:
            self.scan_list.addItem("(none yet - the mods folder is always read)")

    def add_scan_dir(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Choose a folder to read for mod files")
        if p and p not in self.core.settings.scan_dirs:
            self.core.settings.scan_dirs.append(p)
            self.core.save_settings()
            self._fill_scan_list()

    def remove_scan_dirs(self) -> None:
        gone = {it.text() for it in self.scan_list.selectedItems()}
        self.core.settings.scan_dirs = [d for d in self.core.settings.scan_dirs if d not in gone]
        self.core.save_settings()
        self._fill_scan_list()

    def save_boot(self) -> None:
        s = self.core.settings
        s.boot_animation = self.boot_on.isChecked()
        s.boot_color = BOOT_COLORS.get(self.boot_color.value(), "phosphor")
        s.boot_speed = self.boot_speed.value() / 100
        from ..boot_tips import STYLES as TIP_STYLES

        s.boot_tips = next((k for k, v in TIP_STYLES.items() if v == self.boot_tips.value()), "both")
        self.core.save_settings()

    def clear_cache(self) -> None:
        self.core.cache.clear()
        self.app.toast("GameBanana cache cleared.")
