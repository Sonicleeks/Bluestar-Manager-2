"""Theme + scale ("look") shared by every widget.

* Colours follow the Modrinth App's dark / light / OLED surfaces, with the game's accent
  colour (CrossWorlds blue).
* Everything is sized through `px()`: the UI scale setting (Ctrl +/-) times, when
  "scale with window" is on, a factor from the window size. When either changes,
  every registered widget is told to `restyle()` itself, so buttons, switches,
  checkboxes, inputs and fonts all grow and shrink together.
"""
from __future__ import annotations

import weakref
from typing import Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont

PALETTES = {
    "dark": dict(bg="#16181c", bg2="#1d1f23", raised="#27292e", button="#34363c", hover="#42444a",
                 contrast="#ffffff", text="#b0bac5", muted="#96a2b0", divider="#2e3036",
                 brand="#e5843f", brand_hover="#f09553", brand_fg="#16181c",
                 red="#ff496e", green="#1bd96a", orange="#ffa347"),
    "light": dict(bg="#ebebeb", bg2="#f5f5f5", raised="#ffffff", button="#e2e2e2", hover="#d4d4d4",
                  contrast="#1a202c", text="#2c2e31", muted="#5e6572", divider="#d6d6d6",
                  brand="#c4621f", brand_hover="#d4722f", brand_fg="#ffffff",
                  red="#cb2245", green="#00a35c", orange="#d97706"),
    "oled": dict(bg="#000000", bg2="#09090a", raised="#101013", button="#1b1b20", hover="#25262b",
                 contrast="#ffffff", text="#b0bac5", muted="#96a2b0", divider="#1b1b20",
                 brand="#e5843f", brand_hover="#f09553", brand_fg="#000000",
                 red="#ff496e", green="#1bd96a", orange="#ffa347"),
}
TILE_COLORS = ["#e5843f", "#4f9cf9", "#1bd96a", "#c77dff", "#ff496e", "#ffb547", "#2dd4bf", "#f472b6"]
BASE_W, BASE_H = 1280, 800
FONT_FAMILIES = ["Segoe UI", "Inter", "SF Pro Text", "Helvetica Neue", "Noto Sans", "DejaVu Sans"]  # system order


def families() -> list[str]:
    from . import fonts

    return fonts.ui_families()


class Look(QObject):
    changed = Signal()

    def __init__(self, theme: str = "dark", user_scale: float = 1.0, auto_scale: bool = True,
                 accent: Optional[dict] = None, color_theme: str = "classic"):
        super().__init__()
        self.accent = dict(accent or {})
        self.color_theme = color_theme          # one of themes.THEMES (theme = the dark / light / OLED mode)
        self.see_through = False                # an animated backdrop shows behind the pages
        self.theme = theme if theme in PALETTES else "dark"
        self.c = self._palette(self.theme)
        self.user_scale = user_scale
        self.auto_scale = auto_scale
        self.window_factor = 1.0
        self.factor = self._compute()
        self._widgets: "weakref.WeakSet" = weakref.WeakSet()

    # ---- numbers ------------------------------------------------------- #
    def _compute(self) -> float:
        f = self.user_scale * (self.window_factor if self.auto_scale else 1.0)
        return round(max(0.6, min(3.0, f)) * 20) / 20

    def px(self, v: float) -> int:
        return max(1, int(round(v * self.factor)))

    def font(self, pt: float = 10, bold: bool = False) -> QFont:
        f = QFont()
        f.setFamilies(families())
        f.setPointSizeF(max(6.0, pt * self.factor))
        f.setBold(bold)
        return f

    def color(self, key: str) -> QColor:
        return QColor(self.c[key])

    def tile_color(self, name: str) -> str:
        return TILE_COLORS[sum(map(ord, name or "?")) % len(TILE_COLORS)]

    # ---- registry -------------------------------------------------------- #
    def register(self, widget) -> None:
        self._widgets.add(widget)
        widget.restyle(self)

    def _restyle_all(self) -> None:
        for w in list(self._widgets):
            try:
                w.restyle(self)
            except RuntimeError:  # the C++ widget is already gone
                self._widgets.discard(w)
        self.changed.emit()

    def _palette(self, theme: str) -> dict:
        """Theme surfaces + the game's accent colour (CrossWorlds blue)."""
        from . import themes

        return themes.palette(getattr(self, "color_theme", "classic"), theme, PALETTES[theme], self.accent)

    def set_color_theme(self, key: str, see_through: Optional[bool] = None) -> None:
        from . import themes

        self.color_theme = themes.get(key).key
        if see_through is not None:
            self.see_through = see_through
        self.c = self._palette(self.theme)
        self._restyle_all()

    def refresh(self) -> None:
        """Re-style everything (e.g. after the interface font changed)."""
        self._restyle_all()

    def set_theme(self, theme: str) -> None:
        self.theme = theme if theme in PALETTES else "dark"
        self.c = self._palette(self.theme)
        self._restyle_all()

    def set_scale(self, user_scale: Optional[float] = None, auto_scale: Optional[bool] = None) -> None:
        if user_scale is not None:
            self.user_scale = max(0.6, min(2.5, user_scale))
        if auto_scale is not None:
            self.auto_scale = auto_scale
        self._update()

    def window_resized(self, w: int, h: int) -> None:
        self.window_factor = max(0.85, min(1.6, min(w / BASE_W, h / BASE_H)))
        if self.auto_scale:
            self._update()

    def _update(self) -> None:
        f = self._compute()
        if f != self.factor:
            self.factor = f
            self._restyle_all()

    # ---- stylesheet for plain Qt widgets --------------------------------- #
    def qss(self) -> str:
        c, p = self.c, self.px
        fam = ", ".join(f'"{x}"' for x in families())
        see = "#page, #root { background: transparent; }" if self.see_through else ""
        return f"""
QWidget {{ background: transparent; color: {c['text']}; }}
QLabel, QTreeWidget, QTabBar, QComboBox, QLineEdit#plain, QMenu, QTextBrowser, QMessageBox {{ font-family: {fam}; }}
QMainWindow, QDialog, #page, #root {{ background: {c['bg']}; }}
{see}
#rail {{ background: {c['bg2']}; }}
QFrame#card {{ background: {c['raised']}; border-radius: {p(12)}px; }}
QFrame#banner {{ background: {c['raised']}; border-radius: {p(10)}px; border: 1px solid {c['brand']}; }}
QLabel#h1 {{ font-size: {p(26)}px; font-weight: 700; color: {c['contrast']}; }}
QLabel#h2 {{ font-size: {p(18)}px; font-weight: 700; color: {c['contrast']}; }}
QLabel#title {{ font-size: {p(14)}px; font-weight: 700; color: {c['contrast']}; }}
QLabel#muted {{ color: {c['muted']}; font-size: {p(12)}px; }}
QLabel#brand {{ color: {c['brand']}; font-weight: 700; }}
QLabel#green {{ color: {c['green']}; font-weight: 700; }}
QLabel#orange {{ color: {c['orange']}; font-weight: 700; }}
QLabel#thumb {{ background: {c['bg2']}; border-radius: {p(8)}px; color: {c['muted']}; font-size: {p(11)}px; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: {p(10)}px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c['button']}; border-radius: {p(5)}px; min-height: {p(30)}px; }}
QScrollBar::handle:vertical:hover {{ background: {c['hover']}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QTreeWidget {{ background: {c['raised']}; border: none; border-radius: {p(10)}px; padding: {p(4)}px;
               selection-background-color: {c['button']}; selection-color: {c['contrast']}; outline: 0; }}
QTreeWidget::item {{ min-height: {p(36)}px; padding: 0 {p(4)}px; }}
QTreeWidget::item:selected {{ background: {c['button']}; color: {c['contrast']}; border-radius: {p(6)}px; }}
QTreeWidget::indicator {{ width: {p(16)}px; height: {p(16)}px; border-radius: {p(4)}px; border: 1px solid {c['muted']}; }}
QTreeWidget::indicator:checked {{ background: {c['brand']}; border-color: {c['brand']}; }}
QTableWidget {{ background: {c['raised']}; border: none; border-radius: {p(10)}px; gridline-color: {c['divider']};
                selection-background-color: {c['button']}; selection-color: {c['contrast']}; color: {c['text']}; }}
QTableWidget QLineEdit {{ background: {c['bg']}; color: {c['contrast']}; border: 1px solid {c['brand']}; }}
QSplitter::handle {{ background: transparent; width: {p(8)}px; }}
QHeaderView::section {{ background: {c['bg2']}; color: {c['muted']}; border: none; padding: {p(6)}px {p(8)}px;
                        font-size: {p(12)}px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {c['muted']}; padding: {p(8)}px {p(18)}px; margin-right: {p(4)}px;
                font-weight: 700; border-radius: {p(8)}px; }}
QTabBar::tab:selected {{ background: {c['raised']}; color: {c['contrast']}; }}
QTabBar::tab:hover {{ color: {c['contrast']}; }}
QProgressBar {{ background: {c['bg2']}; border: none; border-radius: {p(3)}px; max-height: {p(6)}px; min-height: {p(6)}px; }}
QProgressBar::chunk {{ background: {c['brand']}; border-radius: {p(3)}px; }}
QListWidget {{ background: {c['raised']}; border: 1px solid {c['divider']}; border-radius: {p(8)}px; padding: {p(4)}px;
               color: {c['contrast']}; }}
QListWidget::item:selected {{ background: {c['button']}; }}
QPlainTextEdit#plain {{ background: {c['raised']}; color: {c['contrast']}; border: 1px solid {c['divider']};
                        border-radius: {p(8)}px; padding: {p(8)}px; }}
QPlainTextEdit#plain:focus {{ border-color: {c['brand']}; }}
QTextBrowser {{ background: {c['raised']}; border: none; border-radius: {p(10)}px; padding: {p(12)}px; color: {c['text']}; }}
QLineEdit#plain {{ background: {c['raised']}; color: {c['contrast']}; border: 1px solid {c['divider']};
                   border-radius: {p(8)}px; padding: {p(6)}px {p(10)}px; min-height: {p(22)}px; }}
QLineEdit#plain:focus {{ border-color: {c['brand']}; }}
QComboBox {{ background: {c['raised']}; color: {c['contrast']}; border: 1px solid {c['divider']}; border-radius: {p(8)}px;
             padding: {p(6)}px {p(10)}px; min-height: {p(22)}px; }}
QComboBox QAbstractItemView {{ background: {c['raised']}; color: {c['contrast']}; selection-background-color: {c['brand']};
                               selection-color: {c['brand_fg']}; border: 1px solid {c['divider']}; }}
QComboBox::drop-down {{ border: none; width: {p(22)}px; }}
QMenu {{ background: {c['raised']}; color: {c['contrast']}; border: 1px solid {c['divider']}; padding: {p(4)}px; }}
QMenu::item {{ padding: {p(6)}px {p(18)}px; border-radius: {p(6)}px; }}
QMenu::item:selected {{ background: {c['button']}; }}
QMenu::item:disabled {{ color: {c['muted']}; }}
QToolTip {{ background: {c['raised']}; color: {c['contrast']}; border: 1px solid {c['divider']}; }}
QMessageBox QLabel {{ color: {c['contrast']}; }}
QMessageBox QPushButton, QDialogButtonBox QPushButton, QInputDialog QPushButton, QFileDialog QPushButton {{
    background: {c['button']}; color: {c['contrast']}; border: none; border-radius: {p(6)}px;
    padding: {p(6)}px {p(16)}px; min-width: {p(70)}px; }}
QMessageBox QPushButton:hover, QDialogButtonBox QPushButton:hover {{ background: {c['hover']}; }}
"""


_LOOK: Optional[Look] = None


def look() -> Look:
    global _LOOK
    if _LOOK is None:
        _LOOK = Look()
    return _LOOK


def set_look(lk: Look) -> None:
    global _LOOK
    _LOOK = lk
