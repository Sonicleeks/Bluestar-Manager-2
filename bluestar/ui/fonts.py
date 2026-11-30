"""Bundled fonts from Fontsource (https://github.com/fontsource/font-files, MIT), so the app looks the same
everywhere and Qt never has to go looking for a font folder.

  Inter 400 / 600 / 700          the interface font            (SIL OFL 1.1, The Inter Project Authors)
  JetBrains Mono 400             hex views, logs, the boot screen (SIL OFL 1.1, The JetBrains Mono Project Authors)
  Rubik, Nunito, Space Grotesk,  other interface fonts to pick in Settings -> Appearance (400 / 700, SIL OFL 1.1)
  Orbitron

Fontsource ships each font as per-script .woff subsets; they were merged back into one .ttf per weight
(Inter: latin, latin-ext, cyrillic, greek, vietnamese; the others: latin, latin-ext) with fontTools, because Qt loads TrueType reliably on every
platform. See NOTICE.md and the LICENSE-* files next to them.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

UI_FAMILY = "Inter"
MONO_FAMILY = "JetBrains Mono"
SYSTEM_UI = ["Segoe UI", "SF Pro Text", "Helvetica Neue", "Noto Sans", "DejaVu Sans"]
SYSTEM_MONO = ["Consolas", "Cascadia Mono", "Menlo", "DejaVu Sans Mono", "Courier New", "monospace"]
CHOICES = {
    "Inter (bundled, Fontsource)": "bundled",
    "Rubik (Fontsource)": "Rubik",
    "Nunito (Fontsource)": "Nunito",
    "Space Grotesk (Fontsource)": "Space Grotesk",
    "Orbitron (Fontsource)": "Orbitron",
    "System font": "system",
    "Your own font…": "custom",
}

_loaded: list[str] = []
_mode = "bundled"
_custom = ""                       # the family picked under "Your own font…"
_files: dict[str, str] = {}        # font files you loaded -> their family


def font_dir() -> Path:
    """bluestar/ui/fonts - also inside a PyInstaller one-file build (sys._MEIPASS)."""
    base = getattr(sys, "_MEIPASS", None)
    if base and (Path(base) / "bluestar" / "ui" / "fonts").is_dir():
        return Path(base) / "bluestar" / "ui" / "fonts"
    return Path(__file__).resolve().parent / "fonts"


def prepare_env() -> None:
    """Call BEFORE the QApplication exists: points Qt's own font lookup (used by the offscreen / minimal
    platforms, e.g. while the tests run) at the bundled fonts. That's what silences
    "QFontDatabase: Cannot find font directory ... Note that Qt no longer ships fonts"."""
    d = font_dir()
    if d.is_dir() and not os.environ.get("QT_QPA_FONTDIR"):
        os.environ["QT_QPA_FONTDIR"] = str(d)


def load() -> list[str]:
    """Register the bundled fonts with Qt (needs a QGuiApplication). Returns the families loaded."""
    if _loaded:
        return list(_loaded)
    from PySide6.QtGui import QFontDatabase

    for p in sorted(font_dir().glob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(p))
        if fid >= 0:
            for fam in QFontDatabase.applicationFontFamilies(fid):
                if fam not in _loaded:
                    _loaded.append(fam)
    return list(_loaded)


def load_file(path: str) -> str:
    """Register a .ttf / .otf / .ttc you picked. Returns its family name ("" if Qt can't read it)."""
    if not path:
        return ""
    if path in _files:
        return _files[path]
    try:
        from PySide6.QtGui import QFontDatabase

        fid = QFontDatabase.addApplicationFont(str(path))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    except Exception:  # noqa: BLE001
        fams = []
    fam = fams[0] if fams else ""
    if fam:
        _files[path] = fam
    return fam


def installed_families() -> list[str]:
    """Every font family Qt can use: the ones installed on this computer, the bundled ones and any you
    loaded, sorted, without the private / symbol ones Qt marks as such."""
    try:
        from PySide6.QtGui import QFontDatabase

        fams = [f for f in QFontDatabase.families() if not QFontDatabase.isPrivateFamily(f)]
    except Exception:  # noqa: BLE001
        fams = []
    return sorted(set(fams) | set(_loaded) | set(_files.values()), key=str.lower)


def set_mode(mode: str, family: str = "", file: str = "") -> None:
    """bundled | a Fontsource family | system | custom (family = any installed font, or file = a font file)."""
    global _mode, _custom
    _mode = mode if mode in CHOICES.values() else "bundled"
    if _mode == "custom":
        _custom = load_file(file) or family or ""
        if not _custom:
            _mode = "bundled"


def custom_family() -> str:
    return _custom


def ui_families() -> list[str]:
    if _mode == "bundled":
        return [UI_FAMILY] + SYSTEM_UI
    if _mode == "system":
        return SYSTEM_UI + [UI_FAMILY]
    if _mode == "custom":
        return [_custom, UI_FAMILY] + SYSTEM_UI     # your font, Inter for any letters it lacks
    return [_mode, UI_FAMILY] + SYSTEM_UI       # a picked Fontsource font, Inter for anything it lacks


def mono_families() -> list[str]:
    if _mode != "system":
        return [MONO_FAMILY] + SYSTEM_MONO
    return SYSTEM_MONO + [MONO_FAMILY]


def mono_font(pt: float = 0):
    from PySide6.QtGui import QFont

    f = QFont()
    f.setFamilies(mono_families())
    f.setStyleHint(QFont.Monospace)
    if pt:
        f.setPointSizeF(pt)
    return f
