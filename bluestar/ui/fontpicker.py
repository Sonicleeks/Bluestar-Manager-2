"""Settings -> Appearance -> Interface font -> "Your own font…": pick any font installed on this computer
(search the list, see a live preview), or load a font file (.ttf / .otf / .ttc)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QDialog, QFileDialog, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from . import fonts
from .controls import Button, OutlineButton, SearchEdit, hbox, label
from .look import look

SAMPLE = "Bluestar Manager 2 · The quick brown fox jumps over the lazy dog · 0123456789"


def filter_families(families: list[str], query: str) -> list[str]:
    """Families whose name contains every word of the query (case ignored)."""
    words = [w for w in query.lower().split() if w]
    return [f for f in families if all(w in f.lower() for w in words)]


class FontPicker(QDialog):
    def __init__(self, parent=None, current: str = "", file: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Choose your font")
        self.family = current
        self.file = file
        lay = QVBoxLayout(self)
        lay.addWidget(label("Pick any font on this computer, or load a font file. Letters your font doesn't have "
                            "fall back to Inter.", "muted", wrap=True))
        self.search = SearchEdit("Search fonts")
        self.search.textChanged.connect(lambda t: self.fill(t))
        load_file = OutlineButton("Load a font file…", icon="upload_file")
        load_file.clicked.connect(self.load_file)
        lay.addLayout(hbox(self.search, load_file))
        self.list = QListWidget()
        self.list.setMinimumHeight(look().px(280))
        self.list.currentItemChanged.connect(lambda cur, _p: self.preview_item(cur))
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        lay.addWidget(self.list, 1)
        self.count = label("", "muted")
        lay.addWidget(self.count)
        self.preview = QLabel(SAMPLE)
        self.preview.setWordWrap(True)
        self.preview.setMinimumHeight(look().px(70))
        self.preview.setObjectName("card")
        lay.addWidget(self.preview)
        ok = Button("Use this font", kind="brand", icon="check")
        ok.clicked.connect(self.accept)
        cancel = Button("Cancel", kind="ghost")
        cancel.clicked.connect(self.reject)
        lay.addLayout(hbox(None, cancel, ok))
        self.all = fonts.installed_families()
        self.fill("")
        self.resize(look().px(560), look().px(560))

    def fill(self, query: str) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        shown = filter_families(self.all, query)
        for fam in shown[:2000]:
            it = QListWidgetItem(fam)
            f = QFont(fam)
            f.setPointSizeF(look().font(10).pointSizeF())
            it.setFont(f)                               # each name in its own font
            self.list.addItem(it)
            if fam == self.family:
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        self.count.setText(f"{len(shown)} of {len(self.all)} fonts")

    def preview_item(self, it: Optional[QListWidgetItem]) -> None:
        if it is None:
            return
        self.family = it.text()
        self.file = ""                                  # an installed font, not a file
        self.show_preview(self.family)

    def show_preview(self, fam: str) -> None:
        f = QFont(fam)
        f.setPointSizeF(look().font(13).pointSizeF())
        self.preview.setFont(f)
        self.preview.setText(f"<b>{fam}</b><br>{SAMPLE}")

    def load_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Font file", "", "Fonts (*.ttf *.otf *.ttc);;All files (*)")
        if not path:
            return
        fam = fonts.load_file(path)
        if not fam:
            self.count.setText("That file couldn't be read as a font.")
            return
        self.file, self.family = path, fam
        self.all = fonts.installed_families()
        self.search.setText(fam)
        self.fill(fam)
        self.show_preview(fam)


__all__ = ["FontPicker", "filter_families"]
