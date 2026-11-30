"""Animation Swapper (CrossWorlds): reuse a character's Animation Blueprints for other characters.

Follows the guide "How to edit characters Animation Blueprints to reuse animations": pick the ABP files
(Driver / Menu driver / Scene driver), the character(s) to swap to, the skeleton they use, and press
Swap. Presets keep a target + skeleton (+ source files) as JSON; they can also be made from an existing
ABP .uasset or by typing a name.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QInputDialog, QListView, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QTableWidget, QTableWidgetItem,
                               QTreeWidget, QTreeWidgetItem)

from ... import games
from ...error import BluestarError
from ...uasset import animswap as aw
from ...uasset import retoc
from ...uasset.package import UAsset, UAssetError
from ...util import open_path
from .. import motion
from ..app import Page
from ..controls import Button, Card, Choice, IconLabel, OutlineButton, Scroll, SearchEdit, Switch, hbox, label
from ..icons import icon

KEEP_SKELETON = "Keep the source's skeleton"
CUSTOM_SKELETON = "Custom path…"


class AnimSwapPage(Page):
    title = "Animation Swapper"
    nav = "animswap"

    def __init__(self, app, add_sources=None, **kw):
        super().__init__(app, **kw)
        s = self.core.settings
        st = getattr(app, "animswap_state", None) or {}
        self.sources: list[Path] = [Path(p) for p in st.get("sources", [])]
        self.infos: dict[str, aw.AbpInfo] = {}
        self.last_results: list[aw.SwapResult] = []
        sc = Scroll(spacing=6)
        self.lay.addWidget(sc)
        L = sc.lay

        L.addWidget(label("Reuse a character's animations for another one: the Animation Blueprints are renamed "
                          "inside the files (package name, class names and /Game path), moved into the game's "
                          "01_Union folder and pointed at the right skeleton. Animation names are left alone.",
                          "muted", wrap=True))

        # ---- presets -------------------------------------------------------- #
        card = self._section(L, "Presets", "tune")
        self.preset_box = Choice(card, [], width=320)
        load = Button("Load", kind="brand", icon="download")
        load.clicked.connect(self.load_selected_preset)
        save = OutlineButton("Save as preset…", icon="save")
        save.clicked.connect(self.save_preset)
        imp = OutlineButton("Open .json…", icon="file_open")
        imp.clicked.connect(self.import_preset)
        from_ua = OutlineButton("From a .uasset…", icon="data_object")
        from_ua.clicked.connect(self.preset_from_uasset)
        folder = Button("Presets folder", kind="ghost", icon="folder_open")
        folder.clicked.connect(lambda: open_path(self.preset_dir()))
        card.lay.addLayout(hbox(self.preset_box, load, None, from_ua, imp, save, folder))
        self.preset_note = label("", "muted", wrap=True)
        card.lay.addWidget(self.preset_note)

        # ---- sources -------------------------------------------------------- #
        card = self._section(L, "1. Animation Blueprints to reuse", "account_tree")
        add_files = OutlineButton("Add files…", icon="upload_file")
        add_files.clicked.connect(self.add_files)
        add_folder = OutlineButton("Add folder…", icon="create_new_folder")
        add_folder.clicked.connect(self.add_folder)
        scan = OutlineButton("Find in my mod folders", icon="travel_explore")
        scan.clicked.connect(self.scan_folders)
        edit = Button("Open in editor", kind="ghost", icon="edit")
        edit.clicked.connect(self.open_in_editor)
        rm = Button("Remove", kind="ghost", icon="delete")
        rm.clicked.connect(self.remove_selected)
        card.lay.addLayout(hbox(add_files, add_folder, scan, None, edit, rm))
        self.src_tree = QTreeWidget()
        self.src_tree.setHeaderLabels(["File", "Kind", "Character", "Skeleton", "Folder"])
        self.src_tree.setRootIsDecorated(False)
        self.src_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.src_tree.setMinimumHeight(look_px(180))
        self.src_tree.itemDoubleClicked.connect(lambda _i, _c: self.open_in_editor())
        card.lay.addWidget(self.src_tree)
        card.lay.addWidget(label("Tick the files to use. A character normally has three: ABP_<Char>_Driver, "
                                 "ABP_MenuDriver_<Char> and ABP_<Char>_SceneDriver. Drop .uasset files or folders "
                                 "on this page to add them.", "muted", wrap=True))

        # ---- targets -------------------------------------------------------- #
        card = self._section(L, "2. Swap to", "person")
        self.typed = SearchEdit("Type names, e.g. AiEgp, Ai Sonic, MetalSonic (comma separated)", icon="edit")
        pick = OutlineButton("Character from a .uasset…", icon="data_object")
        pick.clicked.connect(self.target_from_uasset)
        card.lay.addLayout(hbox(self.typed, pick))
        self.roster = QListWidget()
        self.roster.setSelectionMode(QAbstractItemView.NoSelection)
        self.roster.setFlow(QListView.Flow.LeftToRight)
        self.roster.setWrapping(True)
        self.roster.setResizeMode(QListView.ResizeMode.Adjust)
        self.roster.setMinimumHeight(look_px(150))
        for code, name in aw.AI_ROSTER:
            it = QListWidgetItem(f"{name}  ({code})")
            it.setData(Qt.UserRole, code)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.roster.addItem(it)
        card.lay.addWidget(label("AI skins (names from the guide). Tick as many as you like - each gets its own "
                                 "copy of the ABPs. Metal Sonic's driver is named ABP_AiMet / ABP_MetalSonic with "
                                 "no _Driver, as the game expects.", "muted", wrap=True))
        sel_all = Button("All", kind="ghost", icon="select_all")
        sel_all.clicked.connect(lambda: self._check_roster(True))
        sel_none = Button("None", kind="ghost", icon="deselect")
        sel_none.clicked.connect(lambda: self._check_roster(False))
        card.lay.addLayout(hbox(None, sel_all, sel_none))
        card.lay.addWidget(self.roster)

        # ---- skeleton ------------------------------------------------------- #
        card = self._section(L, "3. Skeleton", "hexagon")
        self.skel_box = Choice(card, [KEEP_SKELETON, *aw.SKELETONS, CUSTOM_SKELETON], KEEP_SKELETON, width=320)
        self.skel_box.changed.connect(lambda _t: self._skeleton_changed())
        self.skel_path = SearchEdit("/Game/01_Union/Asset/Character/…/SK_…_Skeleton", icon="hexagon")
        read = OutlineButton("Read from a .uasset…", icon="data_object")
        read.clicked.connect(self.skeleton_from_uasset)
        card.lay.addLayout(hbox(self.skel_box, self.skel_path, read))
        self.keep_model = Switch(checked=bool(st.get("keep_model", False)))
        self.keep_model.clicked.connect(lambda *_: self._keep_model_changed())
        card.lay.addLayout(hbox(label("Keep the character model - leave its mesh / skeleton references "
                                      "(SK_…, …/Mesh/…) exactly as they are, so the character keeps its own "
                                      "model .uasset"), None, self.keep_model))
        card.lay.addWidget(label("Most characters use Normal_Skeleton or Large_Skeleton "
                                 "(01_Union/Asset/Character/Common/Skeleton); some, like Eggpawn, have their own. "
                                 "Check which one the character uses - the wrong skeleton makes it T-pose in game.",
                                 "muted", wrap=True))

        # ---- animations ----------------------------------------------------- #
        card = self._section(L, "4. Animation names (optional)", "animation")
        card.lay.addWidget(label("Rename animations - the AS_… files themselves and/or the ABPs' references to "
                                 "them. Add animation files, pull the names the ABPs use, or type names. Edit any "
                                 "'New name' cell, or use the rule below for all of them at once.", "muted", wrap=True))
        a_files = OutlineButton("Add animation files…", icon="upload_file")
        a_files.clicked.connect(self.add_anim_files)
        a_folder = OutlineButton("Add folder…", icon="create_new_folder")
        a_folder.clicked.connect(self.add_anim_folder)
        a_abp = OutlineButton("Names from the ABPs", icon="account_tree")
        a_abp.clicked.connect(self.anims_from_abps)
        a_type = OutlineButton("Type a name…", icon="edit")
        a_type.clicked.connect(self.type_anim)
        a_rm = Button("Remove", kind="ghost", icon="delete")
        a_rm.clicked.connect(self.remove_anims)
        card.lay.addLayout(hbox(a_files, a_folder, a_abp, a_type, None, a_rm))
        self.rule_find = SearchEdit("Find, e.g. chr_Extnd35_character35002", icon="find_replace")
        self.rule_repl = SearchEdit("Replace with, e.g. chr_Asuka", icon="edit")
        apply_rule = Button("Apply to all", kind="brand", icon="find_replace")
        apply_rule.clicked.connect(self.apply_rule)
        card.lay.addLayout(hbox(label("Rule"), self.rule_find, self.rule_repl, apply_rule))
        self.rule_folder = SearchEdit("New folder for all, e.g. /Game/01_Union/Asset/Character/Sonic/Animation",
                                      icon="folder")
        apply_folder = OutlineButton("Set folder", icon="drive_file_move")
        apply_folder.clicked.connect(self.apply_folder)
        reset = Button("Reset names", kind="ghost", icon="restart_alt")
        reset.clicked.connect(self.reset_anims)
        card.lay.addLayout(hbox(label("Folder"), self.rule_folder, apply_folder, reset))
        self.anim_table = QTableWidget(0, 4)
        self.anim_table.setHorizontalHeaderLabels(["Animation", "New name", "New folder", "From"])
        self.anim_table.verticalHeader().setVisible(False)
        self.anim_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.anim_table.setMinimumHeight(look_px(200))
        self.anim_table.itemChanged.connect(self._anim_edited)
        card.lay.addWidget(self.anim_table)
        self.anim_skel = Switch(checked=True)
        self.anim_refs_switch = Switch(checked=True)
        card.lay.addLayout(hbox(label("Point renamed animation files at the skeleton above"), None, self.anim_skel))
        card.lay.addLayout(hbox(label("Update the ABPs so they use the new animation names"), None,
                                self.anim_refs_switch))
        self.anim_rows: list[dict] = []
        self._anim_filling = False

        # ---- output --------------------------------------------------------- #
        card = self._section(L, "5. Output", "folder")
        self.base_switch = Switch(checked=True)
        card.lay.addLayout(hbox(label("Move into the game's folder (/Game/02_Union/… → /Game/01_Union/…)"), None,
                                self.base_switch))
        self.out_dir = SearchEdit("Output folder", icon="folder")
        self.out_dir.setText(s.animswap_out_dir or str(self.core.dirs.settings_dir / "animswap_out"))
        browse = OutlineButton("Browse…", icon="folder_open")
        browse.clicked.connect(self.browse_out)
        card.lay.addLayout(hbox(self.out_dir, browse))

        preview = OutlineButton("Preview changes", icon="difference")
        preview.clicked.connect(self.preview)
        self.go = Button("Swap", kind="brand", icon="swap_horiz", height=40)
        self.go.clicked.connect(self.run)
        L.addLayout(hbox(None, preview, self.go))

        # ---- results -------------------------------------------------------- #
        card = self._section(L, "Results", "check_circle")
        self.result_view = QPlainTextEdit()
        self.result_view.setObjectName("plain")
        self.result_view.setReadOnly(True)
        self.result_view.setMinimumHeight(look_px(160))
        self.result_view.setPlainText("Nothing swapped yet.")
        card.lay.addWidget(self.result_view)
        open_out = OutlineButton("Open output folder", icon="folder_open")
        open_out.clicked.connect(lambda: open_path(Path(self.out_dir.text().strip() or ".")))
        self.pack_btn = Button("Pack with retoc…", kind="brand", icon="inventory_2")
        self.pack_btn.clicked.connect(self.pack)
        card.lay.addLayout(hbox(open_out, None, self.pack_btn))
        self.retoc_note = label("", "muted", wrap=True)
        card.lay.addWidget(self.retoc_note)
        L.addStretch(1)

        self.setAcceptDrops(True)
        self._restore(st)
        if add_sources:
            self.add_sources([Path(p) for p in add_sources])
        self.refresh_presets()
        self._skeleton_changed()
        self._update_retoc_note()

    # ------------------------------------------------------------------ helpers
    def _section(self, L, title: str, ic: str) -> Card:
        L.addSpacing(look_px(6))
        L.addWidget(IconLabel(ic, title, "h2", color="brand", size=22))
        card = Card(padding=14)
        L.addWidget(card)
        return card

    def preset_dir(self) -> Path:
        d = self.core.dirs.settings_dir / "animswap_presets"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save_state(self) -> None:
        self.app.animswap_state = {
            "sources": [str(p) for p in self.sources],
            "checked": [str(p) for p in self._checked_sources()],
            "targets": self._roster_checked(), "typed": self.typed.text(),
            "skel_choice": self.skel_box.value(), "skel_path": self.skel_path.text(),
            "base": self.base_switch.isChecked(), "anims": [dict(r) for r in self.anim_rows],
            "keep_model": self.keep_model.isChecked(),
            "rule": (self.rule_find.text(), self.rule_repl.text(), self.rule_folder.text())}

    def _restore(self, st: dict) -> None:
        self.render_sources(set(st.get("checked", [])) or None)
        for i in range(self.roster.count()):
            it = self.roster.item(i)
            if it.data(Qt.UserRole) in st.get("targets", []):
                it.setCheckState(Qt.Checked)
        self.typed.setText(st.get("typed", ""))
        if st.get("skel_choice"):
            self.skel_box.set_value(st["skel_choice"])
        self.skel_path.setText(st.get("skel_path", ""))
        if "base" in st:
            self.base_switch.setChecked(st["base"])
        self.keep_model.setChecked(bool(st.get("keep_model", False)))
        self._keep_model_changed()
        self.anim_rows = [dict(r) for r in st.get("anims", [])]
        f, r, d = st.get("rule", ("", "", ""))
        self.rule_find.setText(f)
        self.rule_repl.setText(r)
        self.rule_folder.setText(d)
        self.render_anims()

    def hideEvent(self, e) -> None:
        self._save_state()
        super().hideEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.toLocalFile()]
        presets = [p for p in paths if p.suffix.lower() == ".json"]
        for p in presets:
            self._apply_preset_file(p)
        files, anims = [], []
        for p in paths:
            if p.is_dir():
                files += aw.find_abps([p])
                anims += aw.find_anims([p])
            elif p.suffix.lower() in (".uasset", ".uexp"):
                u = p.with_suffix(".uasset")
                (files if u.name.startswith("ABP_") else anims).append(u)
        self.add_sources(files)
        self.add_anim_paths(anims)

    # ------------------------------------------------------------------ sources
    def add_sources(self, paths: list[Path]) -> None:
        known = {str(p).lower() for p in self.sources}
        added = 0
        for p in paths:
            if str(p).lower() not in known and p.exists():
                self.sources.append(p)
                known.add(str(p).lower())
                added += 1
        self.render_sources(None, newly=added)

    def render_sources(self, checked=None, newly: int = 0) -> None:
        prev = checked if checked is not None else {str(p) for p in self._checked_sources()}
        fresh = {str(p) for p in self.sources[len(self.sources) - newly:]} if newly else set()
        self.src_tree.clear()
        for p in self.sources:
            key = str(p)
            try:
                info = self.infos.get(key) or aw.inspect(p)
                self.infos[key] = info
                row = QTreeWidgetItem([p.name, aw.KIND_LABEL[info.kind], info.token,
                                       info.skeleton.rsplit("/", 1)[-1] or "?", info.base_folder or "?"])
                row.setToolTip(3, info.skeleton)
                row.setIcon(0, icon("data_object", "muted"))
                ok = True
            except (UAssetError, aw.SwapError, OSError) as e:
                row = QTreeWidgetItem([p.name, "can't read", "", str(e)[:80], ""])
                row.setIcon(0, icon("warning", "orange"))
                ok = False
            row.setData(0, Qt.UserRole, key)
            row.setToolTip(0, key)
            if ok:
                row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
                row.setCheckState(0, Qt.Checked if (key in prev or key in fresh or (checked is None and not prev))
                                  else Qt.Unchecked)
            self.src_tree.addTopLevelItem(row)
        for i in range(5):
            self.src_tree.resizeColumnToContents(i)
        self._save_state()

    def _checked_sources(self) -> list[Path]:
        out = []
        for i in range(self.src_tree.topLevelItemCount()):
            it = self.src_tree.topLevelItem(i)
            if it.checkState(0) == Qt.Checked:
                out.append(Path(it.data(0, Qt.UserRole)))
        return out

    def add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add Animation Blueprints", "", "Unreal assets (*.uasset)")
        self.add_sources([Path(p) for p in paths])

    def add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Find ABP_*.uasset files in…")
        if d:
            found = aw.find_abps([Path(d)])
            self.add_sources(found)
            self.app.toast(f"Found {len(found)} Animation Blueprint(s)" if found else "No ABP_*.uasset files there",
                           "ok" if found else "warn")

    def scan_folders(self) -> None:
        folders = [Path(f) for f in self.core.settings.scan_dirs]
        out = self.out_dir.text().strip()
        try:
            folders.append(self.core.mods_dir())
        except BluestarError:
            pass
        folders = [f for f in folders if out and Path(out) not in (f, *f.parents)] if out else folders
        if not folders:
            QMessageBox.information(self, "No folders", "Add folders to read in Settings → Mod folders first.")
            return

        def done(found):
            self.add_sources(found)
            self.app.toast(f"Found {len(found)} Animation Blueprint(s)" if found else
                           "No ABP_*.uasset files in your mod folders", "ok" if found else "warn")

        self.app.run_bg(lambda: aw.find_abps(folders), done, status="Looking for Animation Blueprints…")

    def remove_selected(self) -> None:
        keys = {it.data(0, Qt.UserRole) for it in self.src_tree.selectedItems()}
        self.sources = [p for p in self.sources if str(p) not in keys]
        self.render_sources()

    def open_in_editor(self) -> None:
        items = self.src_tree.selectedItems() or ([self.src_tree.topLevelItem(0)] if self.src_tree.topLevelItemCount()
                                                  else [])
        if items:
            self._save_state()
            self.app.uasset_doc = None
            self.app.navigate("uasset", path=items[0].data(0, Qt.UserRole))

    # ------------------------------------------------------------------ targets / skeleton
    def _check_roster(self, on: bool) -> None:
        for i in range(self.roster.count()):
            self.roster.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _roster_checked(self) -> list[str]:
        return [self.roster.item(i).data(Qt.UserRole) for i in range(self.roster.count())
                if self.roster.item(i).checkState() == Qt.Checked]

    def targets(self) -> list[str]:
        out = list(self._roster_checked())
        for part in self.typed.text().replace(";", ",").split(","):
            if part.strip():
                out.append(aw.preset_from_name(part).target)
        seen, uniq = set(), []
        for t in out:
            if t not in seen:
                seen.add(t)
                uniq.append(t)
        return uniq

    def _set_targets(self, tokens: list[str]) -> None:
        self._check_roster(False)
        codes = {self.roster.item(i).data(Qt.UserRole): i for i in range(self.roster.count())}
        typed = []
        for t in tokens:
            if t in codes:
                self.roster.item(codes[t]).setCheckState(Qt.Checked)
            else:
                typed.append(t)
        self.typed.setText(", ".join(typed))

    def _pick_uasset(self, title: str):
        path, _ = QFileDialog.getOpenFileName(self, title, "", "Unreal assets (*.uasset)")
        return Path(path) if path else None

    def target_from_uasset(self) -> None:
        p = self._pick_uasset("Character to swap to (one of its ABP files)")
        if not p:
            return
        try:
            info = aw.inspect(p)
        except (UAssetError, aw.SwapError, OSError) as e:
            QMessageBox.warning(self, "Can't use that file", str(e))
            return
        cur = [t.strip() for t in self.typed.text().split(",") if t.strip()]
        self.typed.setText(", ".join(cur + [info.token]))
        if info.skeleton and self.app.confirm("Skeleton", f"Also use its skeleton?\n{info.skeleton}"):
            self._set_skeleton(info.skeleton)

    def skeleton_from_uasset(self) -> None:
        p = self._pick_uasset("Read the skeleton from an ABP (or the skeleton asset itself)")
        if not p:
            return
        try:
            a = UAsset.load(p)
        except (UAssetError, OSError) as e:
            QMessageBox.warning(self, "Can't read that file", str(e))
            return
        path = aw.skeleton_path(a)
        if not path and a.folder_name and "skeleton" in a.folder_name.lower():
            path = a.folder_name
        if not path:
            motion.shake(self.skel_path)
            QMessageBox.information(self, "No skeleton", f"{p.name} doesn't reference a skeleton.")
            return
        self._set_skeleton(path)

    def _set_skeleton(self, path: str) -> None:
        label_for = {v: k for k, v in aw.SKELETONS.items()}
        if path in label_for:
            self.skel_box.set_value(label_for[path])
        else:
            self.skel_box.set_value(CUSTOM_SKELETON)
        self.skel_path.setText(path)
        self._skeleton_changed()

    def _skeleton_changed(self) -> None:
        v = self.skel_box.value()
        if v in aw.SKELETONS:
            self.skel_path.setText(aw.SKELETONS[v])
        elif v == KEEP_SKELETON:
            self.skel_path.setText("")
        self.skel_path.setEnabled(v == CUSTOM_SKELETON)

    def _keep_model_changed(self) -> None:
        on = self.keep_model.isChecked()
        self.skel_box.setEnabled(not on)
        self.skel_path.setEnabled(not on and self.skel_box.value() == CUSTOM_SKELETON)
        self._save_state()

    def skeleton(self):
        v = self.skel_box.value()
        if v == KEEP_SKELETON:
            return None
        return self.skel_path.text().strip() or None

    def browse_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    # ------------------------------------------------------------------ presets
    def refresh_presets(self, select: str = "") -> None:
        presets, problems = aw.list_presets([self.preset_dir()])
        self._presets = {f"{p.name}  ({p.target})": p for p in presets}
        names = list(self._presets) or ["(no presets yet)"]
        self.preset_box.set_items(names, select if select in self._presets else names[0])
        self.preset_note.setText(("Problems: " + "; ".join(problems)) if problems else
                                 f"{len(presets)} preset(s) in {self.preset_dir()}")

    def load_selected_preset(self) -> None:
        p = self._presets.get(self.preset_box.value())
        if not p:
            motion.shake(self.preset_box)
            return
        self.apply_preset(p)

    def apply_preset(self, p: aw.Preset) -> None:
        self._set_targets([p.target])
        if p.skeleton:
            self._set_skeleton(p.skeleton)
        else:
            self.skel_box.set_value(KEEP_SKELETON)
            self._skeleton_changed()
        self.base_switch.setChecked(bool(p.base_folder))
        self.keep_model.setChecked(p.keep_model)
        self._keep_model_changed()
        if p.animations:
            self.anim_rows = []
            for row in p.animations:
                self._add_anim_row(row["from"], row.get("file"), "preset", new=row["to"])
            self.render_anims()
        srcs = [Path(v) for v in p.sources.values()]
        missing = [s.name for s in srcs if not s.exists()]
        self.add_sources([s for s in srcs if s.exists()])
        if srcs:
            keep = {str(s) for s in srcs if s.exists()}
            for i in range(self.src_tree.topLevelItemCount()):
                it = self.src_tree.topLevelItem(i)
                if it.flags() & Qt.ItemIsUserCheckable:
                    it.setCheckState(0, Qt.Checked if it.data(0, Qt.UserRole) in keep else Qt.Unchecked)
        self._save_state()
        self.app.toast(f"Loaded preset {p.name}" + (f" - missing: {', '.join(missing)}" if missing else ""),
                       "warn" if missing else "ok")

    def _apply_preset_file(self, path: Path) -> None:
        try:
            p = aw.load_preset(path)
        except aw.SwapError as e:
            QMessageBox.warning(self, "Not a preset", str(e))
            return
        dest = self.preset_dir() / path.name
        if path.resolve() != dest.resolve():
            p.save(dest)
        self.refresh_presets(f"{p.name}  ({p.target})")
        self.apply_preset(p)

    def import_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open preset", "", "Presets (*.json)")
        if path:
            self._apply_preset_file(Path(path))

    def preset_from_uasset(self) -> None:
        p = self._pick_uasset("Make a preset from a character's ABP")
        if not p:
            return
        try:
            pr = aw.preset_from_uasset(p)
        except (UAssetError, aw.SwapError, OSError) as e:
            QMessageBox.warning(self, "Can't use that file", str(e))
            return
        name, ok = QInputDialog.getText(self, "New preset", "Preset name:", text=pr.name)
        if not ok or not name.strip():
            return
        pr.name = name.strip()
        pr.save(self.preset_dir() / f"{aw.slug(pr.name)}.json")
        self.refresh_presets(f"{pr.name}  ({pr.target})")
        self.apply_preset(pr)

    def save_preset(self) -> None:
        try:
            targets = self.targets()
        except aw.SwapError as e:
            QMessageBox.warning(self, "Preset", str(e))
            return
        if not targets:
            if self.anim_rows:
                targets = ["Anims"]
            else:
                motion.shake(self.typed)
                QMessageBox.information(self, "Preset", "Pick a character to swap to, or add animations, first.")
                return
        default = aw.ROSTER_NAMES.get(targets[0], targets[0])
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:", text=default)
        if not ok or not name.strip():
            return
        sources = {}
        for p in self._checked_sources():
            info = self.infos.get(str(p))
            if info:
                sources[info.kind] = str(p)
        made = []
        for t in targets:  # one preset per target keeps presets simple to share
            nm = name.strip() if len(targets) == 1 else f"{name.strip()} - {aw.ROSTER_NAMES.get(t, t)}"
            pr = aw.Preset(name=nm, target=t, skeleton=self.skeleton() or "",
                           base_folder=aw.BASE_FOLDER if self.base_switch.isChecked() else "", sources=sources,
                           animations=self.anim_preset_rows(), keep_model=self.keep_model.isChecked())
            pr.save(self.preset_dir() / f"{aw.slug(nm)}.json")
            made.append(pr)
        self.refresh_presets(f"{made[0].name}  ({made[0].target})")
        self.app.toast(f"Saved {len(made)} preset(s)")

    # ------------------------------------------------------------------ run
    def _inputs(self):
        sources = self._checked_sources()
        if not sources:
            if self.anim_jobs():  # renaming animation files only is fine too
                skel = self.skeleton()
                return [], [], skel, None
            motion.shake(self.src_tree)
            raise aw.SwapError("Add (and tick) at least one ABP .uasset to reuse, or animation files to rename.")
        targets = self.targets()
        if not targets:
            if self.anim_map() or self.skeleton():
                targets = [None]  # keep each ABP's own character; only re-point animations / skeleton
            else:
                motion.shake(self.roster)
                raise aw.SwapError("Pick at least one character to swap to (or rename some animations).")
        skel = self.skeleton()
        if self.skel_box.value() == CUSTOM_SKELETON and not skel:
            motion.shake(self.skel_path)
            raise aw.SwapError("Type the skeleton's /Game/… path, or choose a skeleton.")
        return sources, targets, skel, (aw.BASE_FOLDER if self.base_switch.isChecked() else None)

    def preview(self) -> None:
        try:
            sources, targets, skel, base = self._inputs()
        except aw.SwapError as e:
            QMessageBox.information(self, "Animation Swapper", str(e))
            return
        lines = []
        for src in sources:
            try:
                a = UAsset.load(src)
                ch = aw.swap(a, targets[0], skel, base, self.anim_map() if self.anim_refs_switch.isChecked() else None,
                             keep_model=self.keep_model.isChecked())
            except (UAssetError, aw.SwapError, OSError) as e:
                lines.append(f"✗ {src.name}: {e}\n")
                continue
            lines.append(f"{src.name} → {a.asset_name}.uasset")
            lines += [f"   {c.where}:  {c.old}\n      → {c.new}" for c in ch]
            lines.append("")
        if len(targets) > 1:
            lines.append(f"(showing {targets[0] or 'the same character'}; the other {len(targets) - 1} target(s) change the same way)")
        for src, new in self.anim_jobs():
            try:
                a = UAsset.load(src)
                ch = aw.rename_animation(a, new, skel if self.anim_skel.isChecked() else None,
                                         keep_model=self.keep_model.isChecked())
                lines.append(f"{Path(src).name} → {a.asset_name}.uasset")
                lines += [f"   {c.where}:  {c.old}\n      → {c.new}" for c in ch] + [""]
            except (UAssetError, aw.SwapError, OSError) as e:
                lines.append(f"✗ {Path(src).name}: {e}\n")
        self.result_view.setPlainText("\n".join(lines))

    def run(self) -> None:
        try:
            sources, targets, skel, base = self._inputs()
        except aw.SwapError as e:
            QMessageBox.information(self, "Animation Swapper", str(e))
            return
        out = Path(self.out_dir.text().strip() or (self.core.dirs.settings_dir / "animswap_out"))
        if any(out == p.parent or out in p.parents for p in sources):
            motion.shake(self.out_dir)
            QMessageBox.warning(self, "Output folder", "Choose an output folder that isn't where the source files are.")
            return
        self.core.settings.animswap_out_dir = str(out)
        self.core.save_settings()
        self._save_state()
        project = games.active().ue_project or "UNION"

        def done(results):
            self.last_results = results
            ok = [r for r in results if not r.error]
            bad = [r for r in results if r.error]
            lines = [f"✓ {r.target}: {r.written}" for r in ok] + [f"✗ {Path(r.source).name} → {r.target}: {r.error}"
                                                                  for r in bad]
            lines.append(f"\n{len(ok)} file(s) written to {out}")
            self.result_view.setPlainText("\n".join(lines))
            self.app.toast(f"Swapped {len(ok)} file(s)" + (f", {len(bad)} failed" if bad else ""),
                           "warn" if bad else "ok")
            if ok and not bad and len(ok) >= 2:
                motion.celebrate(self.app)
            self._update_retoc_note()

        anim_map = self.anim_map() if self.anim_refs_switch.isChecked() else {}
        jobs = self.anim_jobs()
        anim_skel = skel if self.anim_skel.isChecked() else None
        keep = self.keep_model.isChecked()

        def work():
            res = aw.build(sources, targets, out, skel, base, project, anim_map, keep_model=keep) if sources else []
            for r in aw.build_animations(jobs, out, anim_skel, project, keep_model=keep):
                res.append(aw.SwapResult(r.source, "animation", r.written, r.changes,
                                         r.error or ""))
                if r.warning:
                    res[-1].error = ""
                    res[-1].target = "animation (⚠ " + r.warning + ")"
            return res

        self.app.run_bg(work, done, status=f"Swapping {len(sources)} ABP(s) × {len(targets)} character(s)"
                                           + (f" and renaming {len(jobs)} animation(s)…" if jobs else "…"))

    # ------------------------------------------------------------------ animations
    def _add_anim_row(self, old: str, file=None, origin: str = "typed", new: str = "") -> bool:
        old = old.strip().split(".")[0]
        if not old:
            return False
        name = old.rsplit("/", 1)[-1]
        folder = old.rsplit("/", 1)[0] if old.startswith("/") else ""
        key = (old.lower(), str(file or "").lower())
        if any((r["old"].lower(), str(r.get("file") or "").lower()) == key for r in self.anim_rows):
            return False
        row = {"old": old, "name": name, "folder": folder, "new_name": name, "new_folder": folder,
               "file": str(file) if file else "", "origin": origin}
        if new:
            new = new.strip().split(".")[0]
            row["new_name"] = new.rsplit("/", 1)[-1]
            if new.startswith("/"):
                row["new_folder"] = new.rsplit("/", 1)[0]
        self.anim_rows.append(row)
        return True

    def add_anim_paths(self, paths) -> None:
        added, bad = 0, []
        for p in paths:
            try:
                a = UAsset.load(p)
                ref = aw.anim_ref_of_file(a)
            except (UAssetError, OSError) as e:
                bad.append(f"{Path(p).name}: {e}")
                continue
            added += self._add_anim_row(ref.path, p, "file")
        self._rule_hint()
        self.render_anims()
        if bad:
            QMessageBox.warning(self, "Some files weren't added", "\n".join(bad[:10]))
        elif added:
            self.app.toast(f"Added {added} animation(s)")

    def add_anim_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add animation files", "", "Unreal assets (*.uasset)")
        self.add_anim_paths([Path(p) for p in paths])

    def add_anim_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Find AS_*.uasset animations in…")
        if d:
            found = aw.find_anims([Path(d)])
            if not found:
                self.app.toast("No AS_*.uasset files there", "warn")
            self.add_anim_paths(found)

    def anims_from_abps(self) -> None:
        added = 0
        for src in self._checked_sources():
            try:
                for ref in aw.anim_refs(UAsset.load(src)):
                    added += self._add_anim_row(ref.path, None, "ABP")
            except (UAssetError, OSError):
                continue
        if not added:
            motion.shake(self.src_tree)
            self.app.toast("The ticked ABPs don't reference any (new) animations", "warn")
        self._rule_hint()
        self.render_anims()

    def type_anim(self) -> None:
        old, ok = QInputDialog.getText(self, "Animation", "Current animation name or /Game/… path:")
        if not ok or not old.strip():
            return
        new, ok = QInputDialog.getText(self, "Animation", "New name (or full /Game/… path):", text=old.strip())
        if not ok:
            return
        self._add_anim_row(old, None, "typed", new=new)
        self.render_anims()

    def remove_anims(self) -> None:
        rows = sorted({i.row() for i in self.anim_table.selectedItems()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self.anim_rows):
                self.anim_rows.pop(r)
        self.render_anims()

    def _rule_hint(self) -> None:
        if not self.rule_find.text().strip():
            self.rule_find.setText(aw.common_part([r["name"] for r in self.anim_rows]))

    def apply_rule(self) -> None:
        old, new = self.rule_find.text(), self.rule_repl.text().strip()
        if not old or not self.anim_rows:
            motion.shake(self.rule_find)
            return
        n = 0
        for r in self.anim_rows:
            nn = r["name"].replace(old, new)
            if nn != r["new_name"]:
                r["new_name"] = nn
                n += 1
        if not n:
            motion.shake(self.rule_find)
            self.app.toast(f"'{old}' isn't in any animation name", "warn")
        self.render_anims()

    def apply_folder(self) -> None:
        d = self.rule_folder.text().strip().rstrip("/")
        if d and not d.startswith("/Game/"):
            motion.shake(self.rule_folder)
            self.app.toast("The folder must start with /Game/", "warn")
            return
        for r in self.anim_rows:
            r["new_folder"] = d or r["folder"]
        self.render_anims()

    def reset_anims(self) -> None:
        for r in self.anim_rows:
            r["new_name"], r["new_folder"] = r["name"], r["folder"]
        self.render_anims()

    def render_anims(self) -> None:
        t = self.anim_table
        self._anim_filling = True
        t.setRowCount(len(self.anim_rows))
        for i, r in enumerate(self.anim_rows):
            changed = (r["new_name"], r["new_folder"]) != (r["name"], r["folder"])
            cells = [r["name"], r["new_name"], r["new_folder"],
                     {"file": "file", "ABP": "ABP reference", "typed": "typed", "preset": "preset"}.get(r["origin"],
                                                                                                    r["origin"])]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c in (0, 3):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(r["old"] if c == 0 else (r.get("file") or ""))
                if c == 1 and changed:
                    it.setIcon(icon("edit_note", "brand"))
                t.setItem(i, c, it)
        self._anim_filling = False
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(True)
        self._save_state()

    def _anim_edited(self, item) -> None:
        if self._anim_filling:
            return
        r, c = item.row(), item.column()
        if not 0 <= r < len(self.anim_rows):
            return
        text = item.text().strip()
        row = self.anim_rows[r]
        if c == 1:
            if not aw.valid_token(text):
                motion.shake(self.anim_table)
                self.app.toast("Animation names use letters, numbers and _ only", "warn")
            else:
                row["new_name"] = text
        elif c == 2:
            if text and not text.startswith("/Game/"):
                motion.shake(self.anim_table)
                self.app.toast("The folder must start with /Game/", "warn")
            else:
                row["new_folder"] = text.rstrip("/")
        QTimer.singleShot(0, self.render_anims)

    def _new_target(self, r: dict) -> str:
        return f"{r['new_folder']}/{r['new_name']}" if r["new_folder"] else r["new_name"]

    def anim_map(self) -> dict:
        return {r["old"]: self._new_target(r) for r in self.anim_rows
                if (r["new_name"], r["new_folder"]) != (r["name"], r["folder"])}

    def anim_jobs(self) -> list[tuple[Path, str]]:
        return [(Path(r["file"]), self._new_target(r)) for r in self.anim_rows
                if r.get("file") and (r["new_name"], r["new_folder"]) != (r["name"], r["folder"])]

    def anim_preset_rows(self) -> list[dict]:
        return [{"from": r["old"], "to": self._new_target(r), **({"file": r["file"]} if r.get("file") else {})}
                for r in self.anim_rows if (r["new_name"], r["new_folder"]) != (r["name"], r["folder"])]

    # ------------------------------------------------------------------ packing
    def _update_retoc_note(self) -> None:
        exe = retoc.find(self.core.settings.retoc_path)
        if exe:
            self.retoc_note.setText(f"retoc: {exe}. Packing turns the output into a ~mods-ready "
                                    "<Name>_P.utoc/.ucas/.pak and can add it to an instance.")
        else:
            self.retoc_note.setText("To make an installable mod, set retoc.exe in Settings → Unreal tools "
                                    "(https://github.com/trumank/retoc). Or pack the output folder yourself.")
        self.pack_btn.setEnabled(exe is not None)

    def pack(self) -> None:
        s = self.core.settings
        exe = retoc.find(s.retoc_path)
        out = Path(self.out_dir.text().strip())
        if not exe or not out.is_dir():
            motion.shake(self.pack_btn)
            return
        version = s.retoc_version
        if not version:
            engines = []
            for r in self.last_results:
                if r.written:
                    try:
                        engines = UAsset.load(r.written).layout.engines
                        break
                    except (UAssetError, OSError):
                        pass
            guess = retoc.version_from_engines(engines) or "UE5_4"
            version, ok = QInputDialog.getItem(self, "Engine version", "The game's Unreal Engine version for retoc:",
                                               retoc.VERSIONS, retoc.VERSIONS.index(guess), False)
            if not ok:
                return
        name, ok = QInputDialog.getText(self, "Mod name", "Name of the packed mod:", text="AnimSwap")
        if not ok or not name.strip():
            return
        name = aw.slug(name.strip())
        dest = self.core.dirs.settings_dir / "animswap_packed"

        def work():
            return retoc.pack(exe, out, dest, name, version, s.retoc_extra)

        def done(files):
            self.result_view.appendPlainText("\nPacked: " + ", ".join(f.name for f in files))
            target = self.core.settings.install_target_id or self.core.instances.applied_id
            if target and self.app.confirm("Add to instance",
                                           f"Add {name} to '{self.core.instances.get(target).name}'?"):
                self.app.mutate(lambda: self.core.instances.install_local_files(target, files, name),
                                lambda _i: self.app.toast(f"Added {name}"), status=f"Adding {name}…")
            else:
                open_path(dest)

        self.app.run_bg(work, done, status="Packing with retoc…")


def look_px(n: int) -> int:
    from ..look import look

    return look().px(n)
