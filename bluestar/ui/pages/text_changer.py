"""Text Changer (CrossWorlds): change in-game text, Blue Star Manager style.

Left: the game's text for a language (search by namespace, key or text). Right: your changes - pick rows on
the left and "Add to mod", then double-click a New text cell to edit it. Find/Replace works across your
changes. Save writes a Blue Star text .json ([{Language, Namespace, Key, Value}, …]); "Save as a mod" makes a
small mod (mod.ini + mod.json) and adds it to an instance, so the change is merged into the game's text the
next time the instance is applied.
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QInputDialog, QMessageBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ...cw import locres, text
from .. import motion
from ..app import Page
from ..controls import Button, Check, Choice, OutlineButton, SearchEdit, hbox, label
from ..look import look

LIMIT = 2000


class TextChangerPage(Page):
    title = "Text Changer"
    nav = "text"

    def __init__(self, app, **kw):
        super().__init__(app, **kw)
        st = getattr(app, "text_state", None) or {}
        self.rows: list[tuple[str, str, str]] = []       # base text (namespace, key, value)
        self.base_lang = st.get("lang", "en")
        self.changes: list[text.TextEntry] = [text.TextEntry(**e) for e in st.get("changes", [])]
        self.file_path: str = st.get("file", "")
        self._filling = False

        # ---- source ---------------------------------------------------- #
        self.src_lbl = label("", "muted", wrap=True)
        langs = text.LANGUAGES
        self.lang = Choice(self, langs, self.base_lang if self.base_lang in langs else "en", width=110)
        self.lang.changed.connect(lambda _t: self.load_base())
        pick = OutlineButton("Base text folder…", icon="folder_open")
        pick.clicked.connect(self.pick_base)
        open_file = OutlineButton("Open .locres / .json…", icon="file_open")
        open_file.clicked.connect(self.open_base_file)
        self.lay.addLayout(hbox(label("Game text"), self.lang, pick, open_file, None))
        self.lay.addWidget(self.src_lbl)

        split = QSplitter(Qt.Horizontal)
        # left: game text
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, look().px(6), 0)
        self.search = SearchEdit("Search namespace, key or text…")
        self.search.textChanged.connect(lambda _t: self._search_later())
        self.case = Check("Case sensitive")
        ll.addLayout(hbox(self.search, self.case))
        self.src = self._table(["Namespace", "Key", "Current text"])
        self.src.itemDoubleClicked.connect(lambda _i: self.add_selected())
        ll.addWidget(self.src, 1)
        self.target_lang = Choice(left, langs, self.lang.value(), width=110)
        add = Button("Add to mod  »", kind="brand", icon="add")
        add.clicked.connect(self.add_selected)
        ll.addLayout(hbox(label("Target language", "muted"), self.target_lang, None, add))
        split.addWidget(left)

        # right: changes
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(look().px(6), 0, 0, 0)
        self.find = SearchEdit("Find…", width=150, icon="search")
        self.repl = SearchEdit("Replace with…", width=150, icon="find_replace")
        self.rcase = Check("Case sensitive")
        rep = OutlineButton("Replace all", icon="find_replace")
        rep.clicked.connect(self.replace_all)
        rl.addLayout(hbox(self.find, self.repl, self.rcase, rep, None))
        self.mod = self._table(["Lang", "Namespace", "Key", "New text (double-click)"])
        self.mod.itemChanged.connect(self._mod_edited)
        rl.addWidget(self.mod, 1)
        remove = Button("Remove selected", kind="danger", icon="delete")
        remove.clicked.connect(self.remove_selected)
        load = OutlineButton("Open .json…", icon="file_open")
        load.clicked.connect(self.open_changes)
        save = Button("Save .json", kind="brand", icon="save")
        save.clicked.connect(self.save_changes)
        as_mod = Button("Save as a mod…", kind="brand", icon="library_add")
        as_mod.clicked.connect(self.save_as_mod)
        rl.addLayout(hbox(remove, None, load, save, as_mod))
        split.addWidget(right)
        split.setSizes([look().px(560), look().px(560)])
        self.lay.addWidget(split, 1)
        self.status = label("", "muted")
        self.lay.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.render_source)
        self.render_changes()
        self.load_base()

    # ------------------------------------------------------------------ helpers
    def _table(self, headers) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.horizontalHeader().setStretchLastSection(True)
        return t

    def _remember(self) -> None:
        self.app.text_state = {"lang": self.lang.value(), "file": self.file_path,
                               "changes": [e.as_dict() for e in self.changes]}

    def _search_later(self) -> None:
        self._timer.start()

    # ------------------------------------------------------------------ base text
    def base_dir(self):
        return self.core.instances.text_base()

    def load_base(self, path=None) -> None:
        lang = self.lang.value()
        self.target_lang.set_value(lang)
        src = Path(path) if path else text.base_locres(self.base_dir(), lang)
        self.rows = []
        if src is None:
            self.src_lbl.setText("The game's text wasn't found. Choose the folder that holds <language>/Game.locres "
                                 "(e.g. extracted with FModel, or Blue Star Manager's Tools/Locres), or open a "
                                 ".locres / exported .json file.")
            self.render_source()
            return
        try:
            if src.suffix.lower() == ".json":
                self.rows = locres.rows_from_export_json(json.loads(src.read_text("utf-8-sig")))
            else:
                self.rows = list(locres.Locres.load(src).rows())
        except (OSError, ValueError, locres.LocresError) as e:
            motion.shake(self.src_lbl)
            self.src_lbl.setText(f"Couldn't read {src.name}: {e}")
            self.render_source()
            return
        self.src_lbl.setText(f"{len(self.rows):,} text entries from {src}")
        self._remember()
        self.render_source()

    def pick_base(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Folder with the game's text (<language>/Game.locres)")
        if not d:
            return
        langs = text.available_languages(Path(d))
        if not langs:
            motion.shake(self.src_lbl)
            QMessageBox.warning(self, "No text found", "That folder has no <language>/Game.locres files.")
            return
        self.core.settings.text_base_dir = d
        self.core.save_settings()
        self.app.toast(f"Game text found for: {', '.join(langs)}")
        self.load_base()

    def open_base_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open the game's text", "",
                                              "Game text (*.locres *.json);;All files (*)")
        if path:
            self.load_base(path)

    def render_source(self) -> None:
        q = self.search.text()
        case = self.case.checked()
        if q:
            ql = q if case else q.lower()
            hits = [r for r in self.rows if any(ql in (x if case else x.lower()) for x in r)]
        else:
            hits = self.rows
        t = self.src
        shown = hits[:LIMIT]
        t.setRowCount(len(shown))
        for i, (ns, key, val) in enumerate(shown):
            for c, v in enumerate((ns, key, val)):
                it = QTableWidgetItem(v)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, c, it)
        self.status.setText(f"Showing the first {LIMIT:,} of {len(hits):,} - refine the search." if len(hits) > LIMIT
                            else f"{len(hits):,} shown")

    # ------------------------------------------------------------------ changes
    def add_selected(self) -> None:
        lang = self.target_lang.value()
        rows = sorted({i.row() for i in self.src.selectedItems()})
        added = 0
        for r in rows:
            ns, key, val = (self.src.item(r, c).text() for c in range(3))
            if any(e.Language == lang and e.Namespace == ns and e.Key == key for e in self.changes):
                continue
            self.changes.append(text.TextEntry(lang, ns, key, val))
            added += 1
        if not added:
            motion.shake(self.src)
            return
        self.render_changes()

    def render_changes(self) -> None:
        self._filling = True
        t = self.mod
        t.setRowCount(len(self.changes))
        for i, e in enumerate(self.changes):
            for c, v in enumerate((e.Language, e.Namespace, e.Key, e.Value)):
                it = QTableWidgetItem(v)
                if c in (1, 2):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, c, it)
        self._filling = False
        self._remember()

    def _mod_edited(self, item) -> None:
        if self._filling:
            return
        r, c = item.row(), item.column()
        if 0 <= r < len(self.changes):
            if c == 0:
                self.changes[r].Language = item.text().strip() or self.changes[r].Language
            elif c == 3:
                self.changes[r].Value = item.text()
            self._remember()

    def remove_selected(self) -> None:
        rows = sorted({i.row() for i in self.mod.selectedItems()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self.changes):
                self.changes.pop(r)
        self.render_changes()

    def replace_all(self) -> None:
        old, new = self.find.text(), self.repl.text()
        if not old:
            motion.shake(self.find)
            return
        pat = re.compile(re.escape(old), 0 if self.rcase.checked() else re.IGNORECASE)
        n = 0
        for e in self.changes:
            nv = pat.sub(lambda _m: new, e.Value)
            if nv != e.Value:
                e.Value = nv
                n += 1
        if not n:
            motion.shake(self.find)
        self.render_changes()
        self.app.toast(f"Replaced in {n} entr{'y' if n == 1 else 'ies'}")

    def _changed_only(self) -> list[text.TextEntry]:
        """Like Blue Star: drop entries identical to the game's text (other languages always count)."""
        base = {(ns, k): v for ns, k, v in self.rows}
        lang = self.lang.value()
        return [e for e in self.changes if e.Language != lang or base.get((e.Namespace, e.Key)) != e.Value]

    def open_changes(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open text changes", "", "Text changes (*.json)")
        if not path:
            return
        entries = text.read_changes_file(Path(path))
        if not entries:
            QMessageBox.warning(self, "No text changes", "That file has no text changes in a known layout.")
            return
        self.changes, self.file_path = entries, path
        self.render_changes()
        self.app.toast(f"Loaded {len(entries)} change(s)")

    def save_changes(self) -> None:
        out = self._changed_only()
        if not out:
            motion.shake(self.mod)
            QMessageBox.information(self, "No changes", "Nothing differs from the game's text yet. Add entries on "
                                                        "the left and edit their text on the right.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save text changes", self.file_path or "mod.json",
                                              "JSON (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        text.write_changes_file(out, Path(path))
        self.file_path = path
        self._remember()
        self.app.toast(f"Saved {len(out)} change(s) to {Path(path).name}")

    def save_as_mod(self) -> None:
        out = self._changed_only()
        if not out:
            motion.shake(self.mod)
            return
        name, ok = QInputDialog.getText(self, "Text mod", "Name of the mod:", text="My text changes")
        if not ok or not name.strip():
            return
        target = self.core.settings.install_target_id or self.core.instances.applied_id
        if not target:
            insts = self.core.instances.list()
            target = insts[0].id if insts else ""
        if not target:
            QMessageBox.information(self, "No instance", "Create an instance first.")
            return
        work = Path(tempfile.mkdtemp(prefix="textmod_"))
        (work / "mod.ini").write_text(f"[Main]\nName = {name.strip()}\nAuthor = \nVersion = 1.0\n"
                                      "Description = Text changes made with the Text Changer.\n", "utf-8")
        text.write_changes_file(out, work / "mod.json")
        files = [work / "mod.ini", work / "mod.json"]

        def done(_item):
            problems = list(self.core.instances.last_text_problems)
            self.app.toast(f"Added '{name.strip()}' to {self.core.instances.get(target).name}")
            self.app.show_problems(problems, "Text changes")

        self.app.mutate(lambda: self.core.instances.install_local_files(target, files, name.strip()), done,
                        status="Adding the text mod…")
