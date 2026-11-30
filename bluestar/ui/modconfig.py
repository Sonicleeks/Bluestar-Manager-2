"""Configure a Blue Star style (mod.ini) mod, and edit its mod.ini.

The Configure window works like Blue Star Manager's: the mod's option groups are listed on the left, the
selected group's options on the right - radio buttons for SelectOne, check boxes for SelectMultiple - with
Save and Cancel. Groups start on their first option until something is saved.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QRadioButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..cw import modini
from . import magic, motion, transitions
from .controls import Button, hbox, label
from .look import look


class ModConfigDialog(QDialog):
    """entries: [(entry name, ModIni)] of one content item; saved: {entry name: {group: value}}."""

    def __init__(self, parent, title: str, entries: list, saved: dict):
        super().__init__(parent)
        p = look().px
        self.setWindowTitle(f"Configure '{title}'")
        self.resize(p(860), p(500))
        self.entries = [(n, ini) for n, ini in entries if ini.groups]
        self.inputs: dict[tuple[str, str], list] = {}   # (entry, group) -> option widgets
        self.result_value: Optional[dict] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(p(16), p(14), p(16), p(12))
        root.setSpacing(p(10))
        root.addLayout(self._header(title))

        body = QHBoxLayout()
        self.groups = QListWidget()
        self.groups.setFixedWidth(p(250))
        # long group names end in "…" (full name in the tooltip) instead of a sideways scroll bar
        self.groups.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.groups.setTextElideMode(Qt.ElideRight)
        self.groups.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.pages = QStackedWidget()
        body.addWidget(self.groups)
        body.addWidget(self.pages, 1)
        root.addLayout(body, 1)
        multi = len(self.entries) > 1
        for entry, ini in self.entries:
            current = ini.normalize(saved.get(entry))
            for g in ini.groups:
                it = QListWidgetItem(f"{entry} › {g.name}" if multi else g.name)
                it.setToolTip(it.text())
                self.groups.addItem(it)
                self.pages.addWidget(self._group_page(entry, g, current.get(g.name, "")))
        self.indicator = None
        if magic.fx.config and not motion.reduced():
            # Motion "layoutId" style: one highlight that springs between groups instead of jumping
            # the sliding highlight shows the selection: no second (white) outline, no focus box
            # every row (selected or not) gets the same padding, so the picked row's text doesn't jump left
            pad = f"padding: {p(6)}px {p(8)}px {p(6)}px {p(12)}px; margin: 0px; border: none;"
            self.groups.setStyleSheet("QListWidget { outline: 0; } "
                                      f"QListWidget::item {{ {pad} }} "
                                      "QListWidget::item:selected, QListWidget::item:focus, "
                                      "QListWidget::item:selected:active, QListWidget::item:selected:!active "
                                      f"{{ background: transparent; outline: 0; {pad} }}")
            self.indicator = magic.SlideIndicator(self.groups)
        motion.smooth_scroll(self.groups)
        self.groups.currentRowChanged.connect(self._show_group)
        if self.groups.count():
            self.groups.setCurrentRow(0)

        cancel = Button("Cancel", kind="ghost", icon="close")
        cancel.clicked.connect(self.reject)
        save = Button("Save", kind="brand", icon="save")
        save.clicked.connect(self._save)
        root.addLayout(hbox(None, cancel, save))

    def _show_group(self, row: int) -> None:
        """Slide to the group's options, then let them arrive one after another (blur fade)."""
        old = self.pages.currentIndex()
        if row < 0 or row == old:
            self.pages.setCurrentIndex(max(row, 0))
            return
        animate = magic.fx.config and not motion.reduced() and self.isVisible()
        tr = None
        if animate:
            style = "slide" if transitions.config.page in ("none", "slide") else transitions.config.page
            tr = transitions.PageTransition(self.pages, style, 1 if row > old else -1)
            tr.begin(self.pages.currentWidget())
        self.pages.setCurrentIndex(row)
        if tr is not None:
            tr.end(self.pages.currentWidget())
            self._stagger(row, delay=160)

    def _stagger(self, row: int, delay: int = 0) -> None:
        page = self.pages.widget(row)
        ws = getattr(page, "_option_widgets", [])
        for i, w in enumerate(ws[:24]):
            magic.entrance(w, "blurfade", delay=delay + i * max(20, magic.fx.stagger))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if magic.fx.config and not motion.reduced() and not getattr(self, "_shown_once", False):
            self._shown_once = True
            self._stagger(self.pages.currentIndex(), delay=120)

    def _header(self, title: str):
        ini = self.entries[0][1] if self.entries else None
        thumb = QLabel()
        p = look().px
        if ini and ini.thumbnail():
            pix = QPixmap(str(ini.thumbnail()))
            if not pix.isNull():
                thumb.setPixmap(pix.scaled(p(128), p(72), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        info = label(f"<b>{(ini.name if ini else title)}</b>"
                     + (f"  ·  {ini.author}  ·  v{ini.version}" if ini and ini.has_ini else "")
                     + (f"<br><span style='font-size:9pt'>{ini.description}</span>" if ini and ini.has_ini else ""),
                     wrap=True)
        info.setTextFormat(Qt.RichText)
        return hbox(thumb, info, None)

    def _group_page(self, entry: str, g: modini.ConfigGroup, current: str) -> QWidget:
        # long option lists scroll (smoothly); the options and their animations live inside the scrolled
        # content, so picking one while scrolling never leaves an animation behind
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.NoFrame)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        w = QWidget()
        w.setObjectName("page")
        page.setWidget(w)
        motion.smooth_scroll(page)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(look().px(14), 0, 0, 0)
        lay.addWidget(label(g.name, "h2"))
        lay.addWidget(label(g.description, "muted", wrap=True))
        chosen = {c.strip() for c in current.split(",") if c.strip()}
        widgets = []
        group = QButtonGroup(w) if not g.multiple else None
        for opt in g.options:
            b = QCheckBox(opt) if g.multiple else QRadioButton(opt)
            b.setChecked(opt in chosen)
            if group is not None:
                group.addButton(b)
            b.toggled.connect(lambda on, b=b: on and magic.pop(b))   # picked options pop on a spring
            lay.addWidget(b)
            widgets.append(b)
        if not g.multiple and widgets and not any(opt in chosen for opt in g.options):
            widgets[0].setChecked(True)
        lay.addStretch(1)
        if magic.fx.hover_glow and magic.fx.config and not motion.reduced():
            for b in widgets:                   # shimmer inside, glow outside under the mouse (Settings)
                magic.hover_glow(b)
        self.inputs[(entry, g.name)] = widgets
        page._option_widgets = widgets
        return page

    def values(self) -> dict:
        out: dict[str, dict[str, str]] = {}
        for entry, ini in self.entries:
            sel = {}
            for g in ini.groups:
                ws = self.inputs.get((entry, g.name), [])
                picked = [opt for opt, b in zip(g.options, ws) if b.isChecked()]
                sel[g.name] = ",".join(picked) if g.multiple else (picked[0] if picked else (g.options or [""])[0])
            out[entry] = sel
        return out

    def _save(self) -> None:
        self.result_value = self.values()
        self.accept()


class ModIniEditor(QDialog):
    """Edit a mod's mod.ini as text, with a live summary of what Blue Star (and this app) will read from it."""

    def __init__(self, parent, title: str, text: str):
        super().__init__(parent)
        p = look().px
        self.setWindowTitle(f"mod.ini - {title}")
        self.resize(p(760), p(560))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(p(16), p(14), p(16), p(12))
        lay.addWidget(label("[Main] Name / Author / Version / Description / Type=LogicMod · "
                            "[Config:Group] Type=SelectOne|SelectMultiple, Description, Options=a,b · "
                            "[Files] path/base = Group.Option", "muted", wrap=True))
        self.edit = QPlainTextEdit()
        self.edit.setObjectName("plain")
        self.edit.setPlainText(text)
        self.edit.textChanged.connect(self._preview)
        lay.addWidget(self.edit, 1)
        self.summary = label("", "muted", wrap=True)
        lay.addWidget(self.summary)
        cancel = Button("Cancel", kind="ghost", icon="close")
        cancel.clicked.connect(self.reject)
        save = Button("Save mod.ini", kind="brand", icon="save")
        save.clicked.connect(self._save)
        lay.addLayout(hbox(None, cancel, save))
        self.result_value: Optional[str] = None
        self._preview()

    def _preview(self) -> None:
        mi = modini.from_text(self.edit.toPlainText())
        groups = "; ".join(f"{g.name} ({'pick any' if g.multiple else 'pick one'}: {', '.join(g.options)})"
                           for g in mi.groups) or "no option groups"
        unknown = sorted({v for v in mi.files.values()
                          if not any(v.lower() == f"{g.name}.{o}".lower() for g in mi.groups for o in g.options)})
        self.summary.setText(f"<b>{mi.name if mi.has_ini else '(no [Main] section)'}</b> · {groups} · "
                             f"{len(mi.files)} file mapping(s)"
                             + (f"<br><span style='color:#ffa347'>Not an option: {', '.join(unknown)}</span>"
                                if unknown else ""))
        self.summary.setTextFormat(Qt.RichText)

    def _save(self) -> None:
        self.result_value = self.edit.toPlainText()
        self.accept()
