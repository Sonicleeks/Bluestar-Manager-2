""".uasset editor - a port of UAssetGUI's main window (https://github.com/atenfyr/UAssetGUI, MIT).

Left: the same sections UAssetGUI shows (General Information, Name Map, Import Data, Export Information,
Export Data). Right: an editable table for the selected section. Drop a .uasset (or the app's .json) on
the page to open it. Export data is shown as hex and can be saved or replaced as raw bytes; property-level
editing would need the game's .usmap mappings and isn't offered.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QMessageBox, QPlainTextEdit, QSplitter, QTableWidget,
                               QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ...uasset.package import UAsset, UAssetError
from .. import motion
from ..app import Page
from ..controls import Button, Check, OutlineButton, SearchEdit, hbox, label
from ..icons import icon
from ..look import look

FILTER = "Unreal assets (*.uasset *.umap);;Mod manager JSON (*.json);;All files (*)"
SECTIONS = [("general", "General Information", "info"), ("names", "Name Map", "label"),
            ("imports", "Import Data", "north_east"), ("exports", "Export Information", "list_alt"),
            ("data", "Export Data", "data_array")]


def hexdump(b: bytes, limit: int = 32768) -> str:
    rows = []
    for off in range(0, min(len(b), limit), 16):
        chunk = b[off:off + 16]
        hx = " ".join(f"{x:02X}" for x in chunk)
        asc = "".join(chr(x) if 32 <= x < 127 else "." for x in chunk)
        rows.append(f"{off:08X}  {hx:<47}  {asc}")
    if len(b) > limit:
        rows.append(f"… {len(b) - limit:,} more bytes (save the raw data to see everything)")
    return "\n".join(rows) or "(empty)"


class UAssetEditorPage(Page):
    title = "UAsset Editor"
    nav = "uasset"

    def __init__(self, app, path: Optional[str] = None, **kw):
        super().__init__(app, **kw)
        self.setAcceptDrops(True)
        doc = getattr(app, "uasset_doc", None) or {}
        self.asset: Optional[UAsset] = doc.get("asset")
        self.dirty: bool = doc.get("dirty", False)
        self.section = doc.get("section", "general")
        self._filling = False

        open_btn = Button("Open…", kind="brand", icon="file_open")
        open_btn.clicked.connect(self.open_dialog)
        self.save_btn = Button("Save", icon="save")
        self.save_btn.clicked.connect(self.save)
        self.save_as_btn = OutlineButton("Save as…", icon="save_as")
        self.save_as_btn.clicked.connect(self.save_as)
        self.json_btn = OutlineButton("Save JSON…", icon="data_object")
        self.json_btn.clicked.connect(self.save_json)
        self.swap_btn = OutlineButton("Animation Swapper", icon="swap_horiz")
        self.swap_btn.clicked.connect(self.to_swapper)
        self.file_lbl = label("", "muted")
        self.lay.addLayout(hbox(open_btn, self.save_btn, self.save_as_btn, self.json_btn, self.swap_btn, None))
        self.lay.addWidget(self.file_lbl)

        # find / replace (Name Map + package name), like UAssetGUI's Find + a batch replace
        self.find = SearchEdit("Find in names…", width=260)
        self.find.textChanged.connect(lambda _t: self._apply_filter())
        self.repl = SearchEdit("Replace with…", width=220, icon="find_replace")
        self.case = Check("Match case", checked=True)
        rep = OutlineButton("Replace all", icon="find_replace")
        rep.clicked.connect(self.replace_all)
        self.lay.addLayout(hbox(self.find, self.repl, self.case, rep, None))

        split = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self._section_changed)
        split.addWidget(self.tree)
        self.right = QWidget()
        self.right_lay = QVBoxLayout(self.right)
        self.right_lay.setContentsMargins(0, 0, 0, 0)
        split.addWidget(self.right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([look().px(240), look().px(900)])
        self.lay.addWidget(split, 1)

        if path:
            self.open_path(path)
        else:
            self.render()

    # ------------------------------------------------------------------ files
    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile()]
        if urls:
            self.open_path(urls[0])

    def _confirm_discard(self) -> bool:
        return not self.dirty or self.app.confirm("Unsaved changes", "Discard the changes to the open file?")

    def open_dialog(self) -> None:
        if not self._confirm_discard():
            return
        start = str(self.asset.path.parent) if self.asset and self.asset.path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Open .uasset", start, FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        p = Path(path)
        try:
            if p.suffix.lower() == ".json":
                a = UAsset.from_json(p.read_text("utf-8"))
                a.path = p.with_suffix(".uasset")
            else:
                a = UAsset.load(p if p.suffix.lower() != ".uexp" else p.with_suffix(".uasset"))
        except (OSError, UAssetError, ValueError) as e:
            motion.shake(self.file_lbl)
            QMessageBox.warning(self, "Couldn't open", f"{p.name}: {e}")
            return
        self.asset, self.dirty, self.section = a, False, "general"
        self._remember()
        self.render()
        self.app.toast(f"Opened {p.name}")

    def save(self) -> None:
        if not self.asset:
            return
        if not self.asset.path or self.asset.path.suffix.lower() != ".uasset":
            self.save_as()
            return
        self._write(self.asset.path)

    def save_as(self) -> None:
        if not self.asset:
            return
        start = str(self.asset.path or (self.asset.asset_name + ".uasset"))
        path, _ = QFileDialog.getSaveFileName(self, "Save .uasset", start, "Unreal assets (*.uasset)")
        if path:
            if not path.lower().endswith(".uasset"):
                path += ".uasset"
            self._write(Path(path))

    def _write(self, path: Path) -> None:
        try:
            out = self.asset.save(path)
            fresh = UAsset.load(out)  # continue from what's on disk, like UAssetGUI after a save
        except (OSError, UAssetError) as e:
            self.app.show_error(e)
            return
        self.asset, self.dirty = fresh, False
        self._remember()
        self.render()
        self.app.toast(f"Saved {out.name}" + (" + .uexp" if fresh.split else ""))

    def save_json(self) -> None:
        if not self.asset:
            return
        start = str((self.asset.path or Path(self.asset.asset_name)).with_suffix(".json"))
        path, _ = QFileDialog.getSaveFileName(self, "Save JSON", start, "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(self.asset.to_json(), indent=1), "utf-8")
            self.app.toast(f"Saved {Path(path).name}")

    def to_swapper(self) -> None:
        src = [str(self.asset.path)] if self.asset and self.asset.path and not self.dirty else []
        self.app.navigate("animswap", add_sources=src)

    def _remember(self) -> None:
        self.app.uasset_doc = {"asset": self.asset, "dirty": self.dirty, "section": self.section}

    def _mark_dirty(self) -> None:
        self.dirty = True
        self._remember()
        self._update_title()

    def _update_title(self) -> None:
        a = self.asset
        if not a:
            self.file_lbl.setText("Open a .uasset (or drop one here). Cooked, unversioned UE4/UE5 assets work "
                                  "without mappings; export data is shown raw.")
        else:
            self.file_lbl.setText(f"{'● ' if self.dirty else ''}{a.path or a.asset_name}  ·  "
                                  f"{', '.join(a.layout.engines) or 'engine unknown'}")
        for b in (self.save_btn, self.save_as_btn, self.json_btn):
            b.setEnabled(a is not None)

    # ------------------------------------------------------------------ rendering
    def render(self) -> None:
        self._update_title()
        self.tree.blockSignals(True)
        self.tree.clear()
        if self.asset:
            for key, text, ic in SECTIONS:
                it = QTreeWidgetItem([text])
                it.setData(0, Qt.UserRole, key)
                it.setIcon(0, icon(ic, "muted"))
                self.tree.addTopLevelItem(it)
                if key == "data":
                    for i, e in enumerate(self.asset.exports):
                        child = QTreeWidgetItem([f"Export {i + 1}: {self.asset.name_of(e.object_name)}"])
                        child.setData(0, Qt.UserRole, f"data:{i}")
                        it.addChild(child)
                if key == self.section:
                    it.setSelected(True)
        self.tree.blockSignals(False)
        self._show()

    def _section_changed(self) -> None:
        items = self.tree.selectedItems()
        if items:
            self.section = items[0].data(0, Qt.UserRole) or "general"
            self._remember()
            self._show()

    def _clear_right(self) -> None:
        while self.right_lay.count():
            w = self.right_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()

    def _table(self, headers: list[str], rows: list[list], editable_cols: set[int]) -> QTableWidget:
        t = QTableWidget(len(rows), len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setAlternatingRowColors(False)
        self._filling = True
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                it = QTableWidgetItem("" if val is None else str(val))
                if c not in editable_cols:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(r, c, it)
        self._filling = False
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(True)
        t.itemChanged.connect(self._edited)
        return t

    def _show(self) -> None:
        self._clear_right()
        a = self.asset
        if a is None:
            self.right_lay.addWidget(label("No file open.", "muted"))
            self.right_lay.addStretch(1)
            self.table = None
            return
        sec = self.section
        if sec == "general":
            rows = [[k, v] for k, v in a.general_info()]
            self.table = self._table(["Property", "Value"], rows, set())
            self.table.item(0, 1).setFlags(self.table.item(0, 1).flags() | Qt.ItemIsEditable)
            note = label("PackageName is editable. Renaming a character ABP by hand? The Animation Swapper does "
                         "every name that has to change in one go.", "muted", wrap=True)
            self.right_lay.addWidget(note)
        elif sec == "names":
            rows = [[i, n] for i, n in enumerate(a.names)]
            self.table = self._table(["#", "Name"], rows, {1})
            add = OutlineButton("Add name", icon="add")
            add.clicked.connect(self.add_name)
            self.right_lay.addLayout(hbox(label(f"{len(rows)} names", "muted"), None, add))
        elif sec == "imports":
            rows = [[-(i + 1), a.name_of(imp.class_package), a.name_of(imp.class_name), imp.outer_index,
                     a.name_of(imp.object_name), a.import_path(i)] for i, imp in enumerate(a.imports)]
            self.table = self._table(["#", "ClassPackage", "ClassName", "OuterIndex", "ObjectName", "Full path"],
                                     rows, {1, 2, 3, 4})
        elif sec == "exports":
            rows = [[i + 1, e.class_index, e.super_index, e.template_index, e.outer_index, a.name_of(e.object_name),
                     hex(e.object_flags), e.serial_size, e.serial_offset, a.resolve(e.class_index)]
                    for i, e in enumerate(a.exports)]
            self.table = self._table(["#", "ClassIndex", "SuperIndex", "TemplateIndex", "OuterIndex", "ObjectName",
                                      "ObjectFlags", "SerialSize", "SerialOffset", "Class"], rows, {1, 2, 3, 4, 5, 6})
        elif sec == "data" or sec.startswith("data:"):
            idx = int(sec.split(":")[1]) if ":" in sec else 0
            self._show_data(idx)
            return
        self.right_lay.addWidget(self.table, 1)
        self._apply_filter()

    def _show_data(self, i: int) -> None:
        a = self.asset
        self.table = None
        if not a.exports:
            self.right_lay.addWidget(label("This package has no exports.", "muted"))
            return
        i = max(0, min(i, len(a.exports) - 1))
        e = a.exports[i]
        blob = a.export_data(i)
        self.right_lay.addWidget(label(f"Export {i + 1}: {a.name_of(e.object_name)}  ·  class {a.resolve(e.class_index)}"
                                       f"  ·  {len(blob):,} bytes" + ("  ·  replaced" if e.data is not None else ""),
                                       "title"))
        self.right_lay.addWidget(label("Properties are stored without type info (unversioned), so they're shown as "
                                       "raw bytes. Save them, edit with a hex editor, and replace them here." if
                                       a.unversioned_properties else "Raw export data.", "muted", wrap=True))
        save = OutlineButton("Save raw data…", icon="download")
        save.clicked.connect(lambda: self.save_raw(i))
        rep = OutlineButton("Replace raw data…", icon="upload_file")
        rep.clicked.connect(lambda: self.replace_raw(i))
        self.right_lay.addLayout(hbox(save, rep, None))
        view = QPlainTextEdit()
        view.setObjectName("plain")
        view.setReadOnly(True)
        from ..fonts import mono_font

        view.setFont(mono_font())
        view.setPlainText(hexdump(blob))
        self.right_lay.addWidget(view, 1)

    # ------------------------------------------------------------------ edits
    def _edited(self, item) -> None:
        if self._filling or self.asset is None:
            return
        a, r, c, text = self.asset, item.row(), item.column(), item.text().strip()
        try:
            if self.section == "general":
                a.folder_name = text or None
            elif self.section == "names":
                if not text:
                    raise ValueError("A name can't be empty")
                a.set_name(r, text)
            elif self.section == "imports":
                imp = a.imports[r]
                if c == 3:
                    imp.outer_index = int(text)
                else:
                    if not text:
                        raise ValueError("Pick a name")
                    attr = {1: "class_package", 2: "class_name", 4: "object_name"}[c]
                    setattr(imp, attr, a.fname(text))
            elif self.section == "exports":
                ex = a.exports[r]
                if c == 5:
                    ex.object_name = a.fname(text)
                elif c == 6:
                    ex.object_flags = int(text, 0)
                else:
                    attr = {1: "class_index", 2: "super_index", 3: "template_index", 4: "outer_index"}[c]
                    setattr(ex, attr, int(text))
        except (ValueError, KeyError) as e:
            motion.shake(self.table)
            self.app.set_status(f"Not changed: {e}")
            QTimerLater(self._show)
            return
        self._mark_dirty()
        if self.section in ("imports", "exports"):  # names may have been added / paths changed
            QTimerLater(self._show)

    def add_name(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(self, "Add name", "New name-map entry:")
        if ok and text.strip():
            self.asset.add_name(text.strip())
            self._mark_dirty()
            self._show()

    def replace_all(self) -> None:
        a = self.asset
        old, new = self.find.text(), self.repl.text()
        if not a or not old:
            motion.shake(self.find)
            return
        import re

        flags = 0 if self.case.checked() else re.IGNORECASE
        pat = re.compile(re.escape(old), flags)
        n = 0
        for i, t in enumerate(a.names):
            nt = pat.sub(new, t)
            if nt != t:
                a.set_name(i, nt)
                n += 1
        if a.folder_name and pat.search(a.folder_name):
            a.folder_name = pat.sub(new, a.folder_name)
            n += 1
        if n:
            self._mark_dirty()
            self.find.setText(new)
            self._show()
            self.app.toast(f"Replaced in {n} place(s)")
        else:
            motion.shake(self.find)
            self.app.set_status(f"'{old}' wasn't found")

    def _apply_filter(self) -> None:
        t = getattr(self, "table", None)
        if t is None or self.section != "names":
            return
        q = self.find.text()
        case = self.case.checked()
        for r in range(t.rowCount()):
            it = t.item(r, 1)
            txt = it.text() if it is not None else ""
            hit = not q or (q in txt if case else q.lower() in txt.lower())
            t.setRowHidden(r, not hit)

    def save_raw(self, i: int) -> None:
        a = self.asset
        name = f"{a.asset_name}_export{i + 1}.bin"
        path, _ = QFileDialog.getSaveFileName(self, "Save raw export data", name, "Binary (*.bin);;All files (*)")
        if path:
            Path(path).write_bytes(a.export_data(i))
            self.app.toast(f"Saved {Path(path).name}")

    def replace_raw(self, i: int) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Replace export data", "", "Binary (*.bin);;All files (*)")
        if not path:
            return
        data = Path(path).read_bytes()
        self.asset.exports[i].data = data
        self._mark_dirty()
        self._show()
        self.app.toast(f"Export {i + 1} now has {len(data):,} bytes (saved when you press Save)")


def QTimerLater(fn) -> None:  # noqa: N802 - re-render after Qt has finished the current edit
    from PySide6.QtCore import QTimer

    QTimer.singleShot(0, fn)

