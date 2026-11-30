"""Icons, coloured to the theme and sized to the UI scale (drawn through qt-material-icons' SVGIcon).

Four sets, picked in Settings -> Appearance -> Icons. Every set is stored under the same (Material) names,
so the code always asks for e.g. "download"; anything a set lacks falls back to Material Symbols.
    material   Material Symbols Rounded (Apache-2.0)          icons/*_24px.svg
    lucide     Lucide (ISC)                                  icons/lucide/*.svg
    tabler     Tabler Icons (MIT)                            icons/tabler/*.svg (+ *_fill.svg)
    phosphor   Phosphor Icons (MIT)                          icons/phosphor/*.svg (+ *_fill.svg)
Lucide, Tabler and Phosphor were picked from the icon-libraries list (github.com/luizov/icon-libraries).

    icon("download")                     -> QIcon in the theme's text colour
    icon("favorite", "#ff496e", True)    -> filled, red
    pixmap("search", 18)                 -> QPixmap, 18 px (scaled by the caller through look().px)
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPixmap

from qt_material_icons import SVGIcon

from .look import look

ICON_DIR = Path(__file__).resolve().with_name("icons")
_cache: dict[tuple, QIcon] = {}
SETS = {"Material Symbols (rounded)": "material", "Lucide": "lucide", "Tabler": "tabler", "Phosphor": "phosphor"}
_set = "material"


def set_icon_set(name: str) -> None:
    global _set
    _set = name if name in SETS.values() else "material"
    _cache.clear()


def icon_set() -> str:
    return _set


def icon_path(name: str, filled: bool = False) -> Path:
    if _set != "material":
        d = ICON_DIR / _set
        for cand in ((f"{name}_fill.svg", f"{name}.svg") if filled else (f"{name}.svg",)):
            if (d / cand).is_file():
                return d / cand
    p = ICON_DIR / f"{name}{'_fill1' if filled else ''}_24px.svg"
    if not p.exists() and filled:
        p = ICON_DIR / f"{name}_24px.svg"
    return p if p.exists() else ICON_DIR / "help_24px.svg"


def _color(color) -> QColor:
    if color is None:
        return look().color("contrast")
    if isinstance(color, QColor):
        return color
    c = look().c.get(color) if isinstance(color, str) and not color.startswith("#") else None
    return QColor(c or color)


def icon(name: str, color=None, filled: bool = False) -> QIcon:
    """A theme-coloured icon. `color` can be a QColor, '#hex', or a palette key like 'brand' / 'muted'."""
    c = _color(color)
    key = (_set, name, filled, c.name(QColor.HexArgb), look().c["muted"])
    ic = _cache.get(key)
    if ic is None:
        ic = SVGIcon(str(icon_path(name, filled)))
        ic.set_color(c)
        ic.set_color(look().color("muted"), QIcon.Mode.Disabled)
        _cache[key] = ic
    return ic


def pixmap(name: str, px: int, color=None, filled: bool = False) -> QPixmap:
    ic = icon(name, color, filled)
    return ic.pixmap(QSize(px, px), color=_color(color))


def clear_cache() -> None:
    _cache.clear()
