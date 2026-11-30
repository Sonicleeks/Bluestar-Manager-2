"""Instance page (port of pages/instance/layout.vue + content/index.vue)."""
from __future__ import annotations

import webbrowser
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QInputDialog, QMenu, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import event, games
from ...error import BluestarError
from ...state.instances import ADOPTED, GAMEBANANA, ContentItem
from ... import scanner
from ...util import fmt_ago, fmt_date, fmt_size, open_path
from ..app import Page
from ..controls import Button, Card, Check, Choice, IconTile, OutlineButton, PlayButton, SearchEdit, Switch, hbox, label
from .. import motion
from ..look import look
from ..dialogs import LinksDialog, show_links_report
from ..icons import icon
from .library import delete_instance, edit_instance, export_pack

FILTERS = ("All", "Enabled", "Disabled", "Updates available", "Frozen", "Edited locally", "Sounds & voice")
CONTENT_SORTS = {
    "Load order": lambda i: (-i.priority, i.title.lower()),
    "Name": lambda i: (i.title.lower(), i.version_name.lower()),
    "Recently added": lambda i: -i.added_at,
    "Newest file": lambda i: -(i.date_published or 0),
    "Author": lambda i: (i.owner.lower(), i.title.lower()),
    "On first": lambda i: (not i.enabled, i.title.lower()),
    "Updates first": lambda i: (not (i.has_update and i.updatable), i.title.lower()),
    "Source": lambda i: (i.source_kind, i.title.lower()),
}
KIND_LABEL = {"pak": ".pak set", "archive": "archive", "folder": "mod folder"}
def source_label(kind: str) -> str:
    return {GAMEBANANA: "GameBanana", ADOPTED: f"Added from {games.active().mods_label}",
            "local": "Local file"}.get(kind, kind)
C_ON, C_NAME, C_FILE, C_AUTHOR, C_SOURCE, C_STATUS, C_OPTS = range(7)


class InstancePage(Page):
    title = "Instance"
    nav = "library"

    def __init__(self, app, instance_id: str = "", tab: str = "content", **kw):
        super().__init__(app, **kw)
        self.instance_id = instance_id
        self.items: dict[str, ContentItem] = {}

        # ---- header ------------------------------------------------------ #
        head = Card(vertical=False, padding=16)
        self.icon_box = QVBoxLayout()
        head.lay.addLayout(self.icon_box)
        info = QVBoxLayout()
        self.name_lbl = label("", "h1")
        self.meta_lbl = label("", "muted")
        self.applied_lbl = label("", "brand")
        for w in (self.name_lbl, self.meta_lbl, self.applied_lbl):
            info.addWidget(w)
        head.lay.addLayout(info, 1)
        play = PlayButton()
        play.clicked.connect(lambda: app.play(instance_id))
        self.apply_btn = OutlineButton("Apply", icon="check_circle")
        self.apply_btn.clicked.connect(lambda: app.apply_instance(instance_id))
        add = OutlineButton("Add content", icon="library_add")
        add.clicked.connect(lambda: app.navigate("browse", target_id=instance_id))
        add_sounds = OutlineButton("Sounds & voice", icon="graphic_eq")
        add_sounds.clicked.connect(lambda: app.navigate("browse", target_id=instance_id, section="Sound"))
        self.more = Button("", icon="more_horiz")
        self.more.clicked.connect(self._more_menu)
        head.lay.addLayout(hbox(play, self.apply_btn, add, add_sounds, self.more))
        self.lay.addWidget(head)

        self.tabs = QTabWidget()

        from .. import transitions

        transitions.attach_tabs(self.tabs)
        self.lay.addWidget(self.tabs, 1)
        self.local: dict[str, scanner.LocalMod] = {}
        self._scan_token = 0
        self._build_content()
        self._build_unmanaged()
        self._build_local()
        if tab == "unmanaged":
            self.tabs.setCurrentIndex(1)
        elif tab == "local":
            self.tabs.setCurrentIndex(2)
        self.tabs.currentChanged.connect(lambda i: i == 2 and not self.local and self.rescan())
        self.refresh()
        if tab == "local":
            self.rescan()

    # ================================================================== #
    def _build_content(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, look().px(10), 0, 0)
        lay.setSpacing(look().px(8))
        self.q = SearchEdit("Search this instance…", width=240)
        self.q.textChanged.connect(lambda _t: self.render_content())
        self.filter = Choice(self, FILTERS, width=190)
        self.filter.changed.connect(lambda _t: self.render_content())
        self.sort = Choice(self, list(CONTENT_SORTS), width=170)
        self.sort.changed.connect(lambda _t: self.render_content())
        links = OutlineButton("From links…", icon="link")
        links.clicked.connect(self.from_links)
        add_file = OutlineButton("Add from file…", icon="upload_file")
        add_file.clicked.connect(self.add_file)
        check = OutlineButton("Check for updates", icon="sync")
        check.clicked.connect(self.check_updates)
        self.update_all_btn = Button("Update all", kind="brand", icon="system_update")
        self.update_all_btn.clicked.connect(self.update_all)
        lay.addLayout(hbox(self.q, self.filter, label("Sort", "muted"), self.sort, None, links, add_file, check,
                           self.update_all_btn))

        acts = []
        for text, fn, kind, ic in (("Turn on", lambda: self.set_enabled(True), "neutral", "toggle_on"),
                                   ("Turn off", lambda: self.set_enabled(False), "neutral", "block"),
                                   ("Update", self.update_selected, "neutral", "system_update"),
                                   ("Freeze", lambda: self.set_frozen(True), "neutral", "ac_unit"),
                                   ("Unfreeze", lambda: self.set_frozen(False), "neutral", "lock"),
                                   ("Open page", self.open_page, "neutral", "open_in_new"),
                                   ("Remove", self.remove_selected, "danger", "delete")):
            b = Button(text, kind=kind, height=32, font_pt=9.5, icon=ic)
            b.clicked.connect(fn)
            acts.append(b)
        order = []
        for tip, where, ic in (("Move up (higher priority) - Ctrl+Up", -1, "arrow_upward"),
                               ("Move down (lower priority) - Ctrl+Down", +1, "arrow_downward"),
                               ("Move to the top (wins every conflict)", "top", "vertical_align_top"),
                               ("Move to the bottom", "bottom", "vertical_align_bottom")):
            b = Button("", height=32, icon=ic)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, w=where: self.move_selected(w))
            order.append(b)
        self.count_lbl = label("", "muted")
        lay.addLayout(hbox(label("Selected:", "muted"), *acts, label("Priority", "muted"), *order, None,
                           self.count_lbl))

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["On", "Name", "File", "Author", "Source", "Status", "Options"])
        self.tree.header().moveSection(C_OPTS, C_NAME + 1)   # "Configure" sits right next to the mod's name
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._row_menu)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._toggle_item(item))
        lay.addWidget(self.tree, 1)
        lay.addWidget(label("Use the switch (or double-click / Space) to turn a mod on or off. Ctrl/Shift-click to "
                            "select several. Frozen mods are never updated.", "muted"))
        self.tabs.addTab(w, icon("extension"), "Content")

    def _build_unmanaged(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, look().px(10), 0, 0)
        g = games.active()
        lay.addWidget(label(f"These are in {g.mods_label} but don't belong to any instance, so {g.short} loads them whichever "
                            "instance is applied. Add them to this instance to switch them with it.", "muted", wrap=True))
        adopt = Button("Add to this instance", kind="brand", icon="library_add")
        adopt.clicked.connect(self.adopt)
        delete = OutlineButton("Delete", danger=True, icon="delete")
        delete.clicked.connect(self.delete_unmanaged)
        opn = OutlineButton(f"Open {g.mods_label}", icon="folder_open")
        opn.clicked.connect(self.open_custom)
        lay.addLayout(hbox(adopt, delete, None, opn))
        self.loose = QTreeWidget()
        self.loose.setHeaderLabels(["Name", "Type"])
        self.loose.setRootIsDecorated(False)
        self.loose.setSelectionMode(QAbstractItemView.ExtendedSelection)
        lay.addWidget(self.loose, 1)
        self.tabs.addTab(w, icon("folder"), "Not managed")

    def _build_local(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, look().px(10), 0, 0)
        lay.setSpacing(look().px(8))
        what = ".pak sets (.pak + .ucas + .utoc)"
        self.local_hint = label(f"Reads your chosen folders for {what} and mod archives you've already downloaded. "
                                "Adding one copies it into this instance; the original stays where it is. Turn on "
                                "'Mod folders' to add each mod's whole folder (mod.ini and options included) "
                                "instead of its separate files.",
                                "muted", wrap=True)
        lay.addWidget(self.local_hint)
        self.local_q = SearchEdit("Filter…", width=200)
        self.local_q.textChanged.connect(lambda _t: self.render_local())
        self.local_sort = Choice(self, list(scanner.SORTS), width=170)
        self.local_sort.changed.connect(lambda _t: self.render_local())
        self.local_archives = Check("Archives too", checked=True)
        self.local_archives.clicked.connect(self.rescan)
        # whole mod folders (mod.ini, options and all) instead of the separate .pak sets in them
        self.local_folders = Switch(checked=self.core.settings.local_by_folder)
        self.local_folders.clicked.connect(self.toggle_local_folders)
        sets = ".pak sets"
        self.local_folders.setToolTip(f"On: list each mod's folder. Off: list the {sets} one by one.")
        add_folder = OutlineButton("Add folder…", icon="create_new_folder")
        add_folder.clicked.connect(self.add_scan_folder)
        rescan = OutlineButton("Rescan", icon="refresh")
        rescan.clicked.connect(self.rescan)
        add = Button("Add selected", kind="brand", icon="library_add")
        add.clicked.connect(self.add_local)
        lay.addLayout(hbox(self.local_q, label("Sort", "muted"), self.local_sort, self.local_archives,
                           label(f"Mod folders instead of {sets}", "muted"), self.local_folders, None,
                           add_folder, rescan, add))
        self.local_tree = QTreeWidget()
        self.local_tree.setHeaderLabels(["Name", "Type", "Files", "Size", "Modified", "Folder", "Status"])
        self.local_tree.setRootIsDecorated(False)
        self.local_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.local_tree.itemDoubleClicked.connect(lambda _i, _c: self.add_local())
        lay.addWidget(self.local_tree, 1)
        self.local_status = label("", "muted")
        lay.addWidget(self.local_status)
        self.tabs.addTab(w, icon("inventory_2"), "Local files")

    def _scan_folders(self) -> list:
        folders = [Path(f) for f in self.core.settings.scan_dirs]
        try:
            folders.append(self.core.mods_dir())
        except BluestarError:
            pass
        return folders

    def rescan(self) -> None:
        self._scan_token += 1
        token = self._scan_token
        folders = self._scan_folders()
        try:
            mods = self.core.mods_dir()
        except BluestarError:
            mods = None
        archives = self.local_archives.checked()
        by_folder = self.core.settings.local_by_folder
        store = self.core.store.root
        self.local_status.setText("Reading folders…")
        self.app.run_bg(lambda: scanner.scan(folders, mods, skip=[store], include_archives=archives,
                                             by_folder=by_folder),
                        lambda found: token == self._scan_token and self._got_scan(found), quiet=True,
                        on_error=lambda e: self.local_status.setText(f"Couldn't read folders: {e}"))

    def toggle_local_folders(self, *_a) -> None:
        self.core.settings.local_by_folder = self.local_folders.isChecked()
        self.core.save_settings()
        self.rescan()

    def _got_scan(self, found) -> None:
        self.local = {m.key: m for m in found}
        self.render_local()

    def render_local(self) -> None:
        self.local_tree.clear()
        q = self.local_q.text().strip().lower()
        key = scanner.SORTS.get(self.local_sort.value(), scanner.SORTS["Name"])
        shown = 0
        for m in sorted(self.local.values(), key=key):
            if q and q not in m.name.lower() and q not in str(m.folder).lower():
                continue
            status = "In mods folder" if m.in_mods_dir else (
                ("Has an incomplete set" if m.kind == "folder" else "Incomplete set") if not m.complete else "")
            parts = " · ".join(m.parts)
            if m.kind == "folder":
                parts = (f"{m.sets} set(s) · " if m.sets else "") + f"{len(m.files)} files" + \
                    (f" · {parts}" if parts else "")
            row = QTreeWidgetItem([m.name, KIND_LABEL.get(m.kind, m.kind), parts, fmt_size(m.size),
                                   fmt_date(m.mtime), str(m.folder), status])
            row.setData(0, Qt.UserRole, m.key)
            row.setIcon(0, icon({"pak": "layers", "folder": "folder",
                                 "archive": "inventory_2"}.get(m.kind, "layers"), "muted"))
            if m.in_mods_dir:
                row.setIcon(6, icon("folder", "muted"))
            if not m.complete:
                row.setIcon(6, icon("warning", "orange"))
                row.setForeground(6, QBrush(look().color("orange")))
            self.local_tree.addTopLevelItem(row)
            shown += 1
        for col, w in ((0, 260), (1, 90), (2, 140), (3, 80), (4, 100), (5, 320)):
            self.local_tree.setColumnWidth(col, look().px(w))
        dirs = len(self.core.settings.scan_dirs)
        self.local_status.setText(f"{shown} found in {dirs} folder(s) + the mods folder" if dirs else
                                  f"{shown} found in the mods folder. Use 'Add folder…' to read your Downloads "
                                  "or other mod folders too.")
        self.tabs.setTabText(2, f"Local files ({len(self.local)})" if self.local else "Local files")

    def add_scan_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to read for mod files")
        if path and path not in self.core.settings.scan_dirs:
            self.core.settings.scan_dirs.append(path)
            self.core.save_settings()
            self.rescan()

    def add_local(self) -> None:
        picks = [self.local[it.data(0, Qt.UserRole)] for it in self.local_tree.selectedItems()
                 if it.data(0, Qt.UserRole) in self.local]
        if not picks:
            self.app.toast("Select one or more files first.", "warn")
            return
        if not self.app.ensure_game():
            return
        try:
            mods = self.core.mods_dir().resolve()
        except (BluestarError, OSError):
            mods = None

        def work():
            errs, added = [], 0
            loose_in_mods: list[str] = []
            for m in picks:
                try:
                    if m.in_mods_dir and mods is not None:
                        rel = (m.folder if m.kind == "folder" else m.files[0]).resolve().relative_to(mods)
                        if m.kind == "folder":
                            loose_in_mods.append(rel.parts[0])
                        elif len(rel.parts) == 1:
                            loose_in_mods += [f.name for f in m.files]
                        else:
                            loose_in_mods.append(rel.parts[0])
                        continue
                    if m.kind == "archive":
                        self.core.instances.install_local(self.instance_id, m.files[0], m.name)
                    elif m.kind == "folder":
                        self.core.instances.install_local_folder(self.instance_id, m.folder, m.name)
                    else:
                        self.core.instances.install_local_files(self.instance_id, m.files, m.name)
                    added += 1
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{m.name}: {e}")
            if loose_in_mods:
                try:
                    added += len(self.core.instances.adopt_many(sorted(set(loose_in_mods)), self.instance_id))
                except Exception as e:  # noqa: BLE001
                    errs.append(str(e))
            return added, errs

        def done(res):
            added, errs = res
            self.app.toast(f"Added {added} mod(s) to this instance", "warn" if errs else "ok")
            self.app.show_problems(errs)
            self.rescan()

        self.app.mutate(work, done, status=f"Adding {len(picks)} local mod(s)…")

    def from_links(self) -> None:
        inst = self.core.instances.get(self.instance_id)
        dlg = LinksDialog(self.app, inst.name)
        if not dlg.exec() or not dlg.result_value:
            return
        text, install_new = dlg.result_value
        self.app.mutate(lambda: self.core.instances.apply_links(self.instance_id, text, install_new,
                                                                self.app.step_cb()),
                        lambda rep: show_links_report(self.app, rep), status="Installing & updating from links…")

    def keyPressEvent(self, e) -> None:
        if self.tabs.currentIndex() == 0 and e.modifiers() & Qt.ControlModifier and e.key() in (Qt.Key_Up,
                                                                                                 Qt.Key_Down):
            self.move_selected(-1 if e.key() == Qt.Key_Up else +1)
        elif self.tabs.currentIndex() == 0 and e.key() == Qt.Key_Space:
            self.toggle_selected()
        elif self.tabs.currentIndex() == 0 and e.key() == Qt.Key_Delete:
            self.remove_selected()
        else:
            super().keyPressEvent(e)

    # ================================================================== #
    def refresh(self) -> None:
        try:
            inst = self.core.instances.get(self.instance_id)
        except BluestarError:
            return
        self.app.title_lbl.setText(inst.name)
        while self.icon_box.count():
            old = self.icon_box.takeAt(0).widget()
            if old:
                old.deleteLater()
        self.icon_box.addWidget(IconTile(inst.name, 76))
        self.name_lbl.setText(inst.name)
        played = f"played {fmt_ago(inst.last_played)}" if inst.last_played else "never played"
        groups = f"  ·  {', '.join(inst.groups)}" if inst.groups else ""
        self.meta_lbl.setText(f"{inst.content_count} mods ({inst.enabled_count} on)  ·  {played}  ·  "
                              f"created {fmt_date(inst.created)}{groups}")
        ml = games.active().mods_label
        self.applied_lbl.setText(f"● Applied - this is what's in {ml} now" if inst.applied else
                                 f"Not applied - press Play or Apply to put these mods in {ml}")
        self.apply_btn.setText("Applied ✓" if inst.applied else "Apply")
        self.apply_btn.setEnabled(not inst.applied)
        content = self.core.instances.content(self.instance_id)
        self.items = {i.id: i for i in content}
        self.rank = {i.id: n for n, i in enumerate(content, 1)}   # 1 = highest priority
        self.modinis = {}
        if games.active().ue_project:
            for i in self.items.values():
                found = self.core.instances.mod_inis(i)
                if found:
                    self.modinis[i.id] = found
        n_upd = sum(1 for i in self.items.values() if i.has_update and i.updatable)
        self.update_all_btn.setText(f"Update all ({n_upd})" if n_upd else "Update all")
        self.update_all_btn.setEnabled(n_upd > 0)
        self.render_content()
        self.render_unmanaged()

    def render_content(self) -> None:
        selected = {it.data(C_NAME, Qt.UserRole) for it in self.tree.selectedItems()}
        self.tree.clear()
        q = self.q.text().strip().lower()
        flt = self.filter.value()
        shown = 0
        for it in sorted(self.items.values(), key=CONTENT_SORTS.get(self.sort.value(), CONTENT_SORTS["Name"])):
            if q and q not in it.title.lower() and q not in it.owner.lower() and q not in it.version_name.lower():
                continue
            if (flt == "Enabled" and not it.enabled) or (flt == "Disabled" and it.enabled) or \
                    (flt == "Updates available" and not (it.has_update and it.updatable)) or \
                    (flt == "Frozen" and not it.frozen) or (flt == "Edited locally" and not it.modified_locally) or \
                    (flt == "Sounds & voice" and it.project_model != "Sound"):
                continue
            status = []
            if it.has_update and it.updatable:
                status.append("Update available")
            if it.frozen:
                status.append("Frozen")
            if it.modified_locally:
                status.append("Edited")
            source = source_label(it.source_kind)
            if it.project_model == "Sound":
                source += " · Sound"
            title = it.title
            if self.sort.value() == "Load order":
                title = f"{self.rank.get(it.id, 0)}.  {it.title}"
            row = QTreeWidgetItem(["", title, it.version_name, it.owner, source, "  ·  ".join(status)])
            row.setData(C_NAME, Qt.UserRole, it.id)
            row.setIcon(C_SOURCE, icon({GAMEBANANA: "public", ADOPTED: "folder", "local": "upload_file"}.get(
                it.source_kind, "extension") if it.project_model != "Sound" else "graphic_eq", "muted"))
            if status:
                first = status[0]
                row.setIcon(C_STATUS, icon({"Update available": "system_update", "Frozen": "ac_unit",
                                            "Edited": "edit_note"}[first],
                                           "green" if first == "Update available" else "muted"))
            if not it.enabled:
                for col in range(1, 6):
                    row.setForeground(col, QBrush(look().color("muted")))
            elif it.has_update and it.updatable:
                row.setForeground(C_STATUS, QBrush(look().color("green")))
            self.tree.addTopLevelItem(row)
            sw = Switch(checked=it.enabled)
            sw.clicked.connect(lambda _c=False, sw=sw, eid=it.id: self.set_enabled(sw.isChecked(), [self.items[eid]]))
            holder = QWidget()
            hl = hbox(sw)
            hl.setContentsMargins(look().px(6), 0, 0, 0)
            holder.setLayout(hl)
            self.tree.setItemWidget(row, C_ON, holder)
            inis = self.modinis.get(it.id) if hasattr(self, "modinis") else None
            if inis and any(ini.groups for _n, ini in inis):
                cfg = Button("Configure", kind="brand" if it.enabled else "neutral", height=28, font_pt=9,
                             icon="tune")
                cfg.setToolTip("; ".join(ini.summary(it.mod_config.get(n)) for n, ini in inis if ini.groups))
                cfg.clicked.connect(lambda _c=False, eid=it.id: self.configure(eid))
                box = QWidget()
                bl = hbox(cfg, None)
                bl.setContentsMargins(look().px(4), look().px(2), look().px(4), look().px(2))
                box.setLayout(bl)
                self.tree.setItemWidget(row, C_OPTS, box)
            elif inis:
                row.setText(C_OPTS, "mod.ini")
            if it.id in selected:
                row.setSelected(True)
            shown += 1
        for col, w in ((C_ON, 70), (C_NAME, 300), (C_OPTS, 130), (C_FILE, 250), (C_AUTHOR, 130), (C_SOURCE, 190)):
            self.tree.setColumnWidth(col, look().px(w))
        self.tree.setIconSize(QSize(look().px(18), look().px(18)))
        on = sum(1 for i in self.items.values() if i.enabled)
        self.count_lbl.setText(f"{shown} shown · {on} of {len(self.items)} on")

    def render_unmanaged(self) -> None:
        self.loose.clear()
        loose = self.core.instances.unmanaged()
        for u in loose:
            self.loose.addTopLevelItem(QTreeWidgetItem([u["name"], "Folder" if u["is_dir"] else "File"]))
        self.loose.setColumnWidth(0, look().px(520))
        self.tabs.setTabText(1, f"Not managed ({len(loose)})" if loose else "Not managed")

    # ================================================================== #
    # content actions
    # ================================================================== #
    def _selected(self, quiet: bool = False) -> list[ContentItem]:
        out = [self.items[i] for i in (it.data(C_NAME, Qt.UserRole) for it in self.tree.selectedItems())
               if i in self.items]
        if not out and not quiet:
            self.app.toast("Select one or more mods first.", "warn")
        return out

    def _batch(self, items, fn, status, kind: str = "") -> None:
        def work():
            errs = []
            for it in items:
                try:
                    fn(it)
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{it.title}: {e}")
            return errs

        self.app.mutate(work, lambda errs: (self.app.show_problems(errs, kind=kind), self.refresh()), status=status)

    def set_enabled(self, enabled: bool, items=None) -> None:
        items = items or self._selected()
        if items:
            self._batch(items, lambda it: self.core.instances.set_enabled(it.id, enabled),
                        "Turning on…" if enabled else "Turning off…")

    def _toggle_item(self, row) -> None:
        eid = row.data(C_NAME, Qt.UserRole)
        if eid in self.items:
            self.set_enabled(not self.items[eid].enabled, [self.items[eid]])

    def toggle_selected(self) -> None:
        items = self._selected()
        if items:
            self.set_enabled(not all(i.enabled for i in items), items)

    def set_frozen(self, frozen: bool) -> None:
        for it in self._selected():
            self.core.instances.set_frozen(it.id, frozen)

    def remove_selected(self) -> None:
        items = self._selected()
        if not items:
            return
        names = "\n".join(f"  • {i.title} ({i.version_name})" for i in items[:12]) + \
            (f"\n  …and {len(items) - 12} more" if len(items) > 12 else "")
        if self.app.confirm("Remove", f"Remove from this instance?\n\n{names}"):
            self._batch(items, lambda it: self.core.instances.remove_content(it.id), "Removing…")

    def update_selected(self) -> None:
        items = [i for i in self._selected() if i.project_key]
        frozen = [i for i in items if i.frozen]
        if frozen:
            self.app.toast("Frozen mods were skipped: " + ", ".join(i.title for i in frozen), "warn")
        items = [i for i in items if not i.frozen]
        if items:
            self._batch(items, lambda it: self.core.instances.update(it.id, self.app.progress_cb()), "Updating…",
                        kind="download")

    def update_all(self) -> None:
        def done(errs):
            self.app.toast("Updates installed." if not errs else "Some updates failed.", "warn" if errs else "ok")
            if not errs:
                motion.celebrate(self.app)
            self.app.show_problems(errs, kind="download")

        self.app.mutate(lambda: self.core.instances.update_all(self.instance_id, self.app.step_cb()), done,
                        status="Updating…")

    def check_updates(self) -> None:
        def done(res):
            updates, errors = res
            self.app.toast(f"{len(updates)} update(s) available." if updates else "Everything is up to date.")
            if updates:  # invite the next step, a few rings then it stops
                QTimer.singleShot(250, lambda: motion.pulse(self.update_all_btn))
            self.app.show_problems(errors, "Couldn't check some mods")

        self.app.mutate(lambda: self.core.instances.check_updates(self.instance_id, on_step=self.app.step_cb()),
                        done, status="Checking for updates…")

    def add_file(self) -> None:
        if not self.app.ensure_game():
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose mod archives (you can pick several)", "",
                                                "Mod files (*.zip *.7z *.rar *.pak *.ucas *.utoc);;All files (*)")
        if not paths:
            return
        if len(paths) == 1:
            name, ok = QInputDialog.getText(self, "Name", "Name for this mod:", text=Path(paths[0]).stem)
            if not ok:
                return
            names = [name]
        else:
            names = [Path(p).stem for p in paths]

        def work():
            errs = []
            for p, n in zip(paths, names):
                try:
                    self.core.instances.install_local(self.instance_id, Path(p), n)
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{Path(p).name}: {e}")
            return errs

        self.app.mutate(work, lambda errs: (self.app.show_problems(errs, kind="download"),
                                            self.app.toast(f"Added {len(paths) - len(errs)} file(s)")),
                        status="Installing…")

    def open_page(self) -> None:
        for it in self._selected():
            if it.project_key:
                self.app.navigate("project", model=it.project_model or "Mod", mod_id=it.project_id,
                                  target_id=self.instance_id)
                return
            if it.url:
                webbrowser.open(it.url)
                return

    def _row_menu(self, pos) -> None:
        row = self.tree.itemAt(pos)
        if not row:
            return
        if not row.isSelected():
            self.tree.clearSelection()
            row.setSelected(True)
        it = self.items.get(row.data(C_NAME, Qt.UserRole))
        if not it:
            return
        m = QMenu(self)
        m.addAction(icon("block" if it.enabled else "toggle_on"), "Turn off" if it.enabled else "Turn on",
                    self.toggle_selected)
        m.addAction(icon("vertical_align_top"), "Move to top (highest priority)", lambda: self.move_selected("top"))
        m.addAction(icon("vertical_align_bottom"), "Move to bottom", lambda: self.move_selected("bottom"))
        inis = getattr(self, "modinis", {}).get(it.id)
        if inis:
            if any(ini.groups for _n, ini in inis):
                m.addAction(icon("tune"), "Configure…", lambda: self.configure(it.id))
            m.addAction(icon("edit_note"), "Edit mod.ini…", lambda: self.edit_modini(it.id))
            m.addAction(icon("folder_open"), "Open mod folder", lambda: self.open_mod_folder(it.id))
        if it.project_key:
            a = m.addAction(icon("system_update"), "Update", self.update_selected)
            a.setEnabled(it.has_update and not it.frozen)
            m.addAction(icon("lock" if it.frozen else "ac_unit"), "Unfreeze" if it.frozen else "Freeze version",
                        lambda: self.set_frozen(not it.frozen))
            m.addAction(icon("open_in_new"), "Open project page", self.open_page)
        m.addSeparator()
        m.addAction(icon("delete", "red"), "Remove", self.remove_selected)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ---- priority / load order --------------------------------------------- #
    def move_selected(self, where) -> None:
        items = self._selected()
        if not items:
            return
        ids = [i.id for i in items]
        if self.sort.value() != "Load order":
            self.sort.set_value("Load order")   # moving only makes sense in load order
            self.render_content()

        def done(problems):
            self.refresh()
            for i in range(self.tree.topLevelItemCount()):
                row = self.tree.topLevelItem(i)
                if row.data(C_NAME, Qt.UserRole) in ids:
                    row.setSelected(True)
            self.app.show_problems(problems)

        self.app.mutate(lambda: self.core.instances.move(ids, where), done, status="Changing load order…")

    # ---- Blue Star style mods --------------------------------------------- #
    def configure(self, entry_id: str) -> None:
        from ..modconfig import ModConfigDialog

        it = self.items.get(entry_id)
        inis = getattr(self, "modinis", {}).get(entry_id)
        if not it or not inis:
            return
        dlg = ModConfigDialog(self.app, it.title, inis, it.mod_config)
        if not dlg.exec() or not dlg.result_value:
            return
        values = dlg.result_value

        def work():
            for entry_name, sel in values.items():
                self.core.instances.set_mod_config(entry_id, entry_name, sel)
            return list(self.core.instances.last_text_problems)

        from .. import magic, motion

        overlay = None
        if magic.fx.config and not motion.reduced():
            # Magic UI: a beam from the mod to the game with a progress ring, then a check that draws itself
            overlay = magic.SaveOverlay(self.app, f"Applying options for {it.title}…")

        def done(problems):
            if overlay is not None:
                overlay.finish(True, f"Options saved for {it.title}")
            else:
                self.app.toast(f"Options saved for {it.title}")
            self.app.show_problems(problems, "Text changes")
            self.refresh()

        def failed(_e):
            if overlay is not None:
                overlay.finish(False)

        self.app.mutate(work, done, status=f"Applying options for {it.title}…", failed=failed)

    def edit_modini(self, entry_id: str) -> None:
        from ..modconfig import ModIniEditor

        it = self.items.get(entry_id)
        inis = getattr(self, "modinis", {}).get(entry_id)
        if not it or not inis:
            return
        name, ini = inis[0]
        path = ini.root / "mod.ini"
        from ...cw import modini as mi

        current = mi.read_text(path) if path.is_file() else ini.to_ini()
        dlg = ModIniEditor(self.app, it.title, current)
        if not dlg.exec() or dlg.result_value is None:
            return
        try:
            path.write_text(dlg.result_value, "utf-8")
        except OSError as e:
            self.app.show_error(e)
            return
        self.app.mutate(lambda: self.core.instances.set_mod_config(entry_id, name, it.mod_config.get(name) or {}),
                        lambda _i: (self.app.toast("mod.ini saved"), self.refresh()), status="Re-applying…")

    def open_mod_folder(self, entry_id: str) -> None:
        inis = getattr(self, "modinis", {}).get(entry_id)
        if inis:
            open_path(inis[0][1].root)

    # ================================================================== #
    # not managed
    # ================================================================== #
    def adopt(self) -> None:
        names = [it.text(0) for it in self.loose.selectedItems()]
        if not names:
            self.app.toast("Select items first.", "warn")
            return
        inst = self.core.instances.get(self.instance_id)
        note = "" if inst.applied else (f"\n\nThis instance isn't applied, so they'll leave {games.active().mods_label} "
                                        "until you apply it.")
        if not self.app.confirm("Add to instance", f"Add {len(names)} item(s) to '{inst.name}'?{note}"):
            return

        def work():
            try:
                self.core.instances.adopt_many(names, self.instance_id)  # keeps .pak/.ucas/.utoc sets together
                return []
            except Exception as e:  # noqa: BLE001
                return [str(e)]

        self.app.mutate(work, lambda errs: (self.app.show_problems(errs), self.refresh()), status="Adding…")

    def delete_unmanaged(self) -> None:
        names = [it.text(0) for it in self.loose.selectedItems()]
        if not names:
            return
        if not self.app.confirm("Delete", f"Permanently delete these from {games.active().mods_label}?\n\n" +
                                "\n".join(f"  • {n}" for n in names[:12]) + "\n\nThis can't be undone.", danger=True):
            return

        def work():
            for n in names:
                self.core.instances.delete_unmanaged(n)

        self.app.mutate(work, lambda _r: self.refresh(), status="Deleting…")

    def open_custom(self) -> None:
        try:
            d = self.core.mods_dir()
            d.mkdir(parents=True, exist_ok=True)
            open_path(d)
        except (BluestarError, OSError) as e:
            self.app.show_error(e)

    def _more_menu(self) -> None:
        m = QMenu(self)
        m.addAction(icon("edit"), "Edit…", lambda: edit_instance(self.app, self.instance_id))
        m.addAction(icon("content_copy"), "Duplicate", lambda: self.app.navigate(
            "instance", instance_id=self.core.instances.duplicate(self.instance_id).id))
        m.addAction(icon("upload"), "Export pack…", lambda: export_pack(self.app, self.instance_id))
        m.addAction(icon("folder_open"), f"Open {games.active().mods_label}", self.open_custom)
        m.addSeparator()
        m.addAction(icon("delete", "red"), "Delete instance", lambda: delete_instance(self.app, self.instance_id))
        m.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))

    def on_event(self, kind, payload):
        if kind in (event.CONTENT_CHANGED, event.INSTANCE_EDITED, event.INSTANCE_APPLIED):
            self.refresh()
