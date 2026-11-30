"""Little animations for icons, played when you hover or click a button.

Each icon moves in a way that fits what it does, like the animated icon sets for Lucide:
a gear spins, a download arrow drops, a trash can wiggles, a heart or star pops, a magnifier tilts,
a play arrow nudges forward. Settings -> Appearance -> Icon animations picks "Fits the icon",
"Pop" (every icon pops) or "Off"; Reduce motion turns them off too.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QObject, QRectF
from PySide6.QtGui import QPainter

from . import motion

STYLES = {"Fits the icon": "semantic", "Pop": "pop", "Off": "none"}
DURATION = 0.55        # seconds


class Config:
    style = "semantic"
    on_hover = True


config = Config()


def configure(style: str = "semantic", on_hover: bool = True) -> None:
    config.style = style if style in STYLES.values() else "semantic"
    config.on_hover = bool(on_hover)


KINDS = {
    "spin": {"settings", "refresh", "sync", "replay", "restart_alt", "progress_activity", "auto_fix_high"},
    "spin_back": {"history", "restore"},
    "drop": {"download", "cloud_download", "system_update", "vertical_align_bottom", "arrow_downward", "save",
             "save_as", "file_open"},
    "rise": {"upload", "upload_file", "vertical_align_top", "arrow_upward", "rocket_launch", "north_east"},
    "nudge": {"play_arrow", "open_in_new", "swap_horiz", "drive_file_move", "explore", "travel_explore"},
    "nudge_back": {"arrow_back"},
    "wiggle": {"delete", "warning", "bolt", "block", "close", "cleaning_services", "lock"},
    "pop": {"favorite", "star", "check", "check_circle", "check_box", "add", "add_circle", "celebration",
            "auto_awesome", "new_releases", "library_add", "create_new_folder", "home", "person", "extension"},
    "tilt": {"search", "zoom_in", "find_replace", "edit", "edit_note", "translate", "title", "touch_app",
             "gesture", "palette", "tune", "label", "link"},
    "squash": {"swap_vert", "sort", "sort_by_alpha", "low_priority", "filter_list", "menu", "table_rows",
               "list_alt", "layers", "storage"},
    "pulse": {"graphic_eq", "music_note", "speed", "animation", "sports_esports", "terminal", "code"},
}
_KIND_OF = {name: kind for kind, names in KINDS.items() for name in names}


def kind_of(name: str) -> str:
    if config.style == "pop":
        return "pop"
    return _KIND_OF.get(name or "", "pop")


def transform(kind: str, t: float, size: float) -> tuple[float, float, float, float, float]:
    """(dx, dy, rotation degrees, scale x, scale y) at t in 0..1 (back to rest at 1)."""
    if t <= 0 or t >= 1:
        return 0.0, 0.0, 0.0, 1.0, 1.0
    s = math.sin(math.pi * t)
    damp = 1 - t
    a = size * 0.18
    if kind == "spin":
        return 0, 0, 360 * motion.ease_in_out(t), 1, 1
    if kind == "spin_back":
        return 0, 0, -360 * motion.ease_in_out(t), 1, 1
    if kind == "drop":
        return 0, a * 1.3 * s - a * 0.35 * math.sin(3 * math.pi * t) * t, 0, 1, 1   # drop, little bounce
    if kind == "rise":
        return 0, -a * s * 1.2, 0, 1, 1
    if kind == "nudge":
        return a * math.sin(2 * math.pi * t) * damp * 1.5, 0, 0, 1, 1
    if kind == "nudge_back":
        return -a * math.sin(2 * math.pi * t) * damp * 1.5, 0, 0, 1, 1
    if kind == "wiggle":
        return 0, 0, 16 * math.sin(4 * math.pi * t) * damp, 1, 1
    if kind == "tilt":
        return 0, 0, -18 * s, 1 + 0.08 * s, 1 + 0.08 * s
    if kind == "squash":
        return 0, 0, 0, 1 + 0.12 * s, 1 - 0.35 * s
    if kind == "pulse":
        k = 1 + 0.14 * abs(math.sin(2 * math.pi * t)) * damp * 1.4
        return 0, 0, 0, k, k
    # pop: dip a touch, then overshoot and settle
    k = 1 - 0.12 * s if t < 0.25 else 1 + 0.28 * math.sin(math.pi * (t - 0.25) / 0.75) * (1.2 - t)
    return 0, 0, 0, k, k


def play(widget) -> None:
    """Start (or restart) the widget's icon animation."""
    if config.style == "none" or motion.reduced() or not getattr(widget, "icon_name", None):
        return
    widget._icon_t0 = time.monotonic()
    timer = getattr(widget, "_icon_timer", None)
    if timer is None:
        timer = motion.frame_timer(widget)

        def tick():
            try:
                if progress(widget) >= 1:
                    timer.stop()
                widget.update()
            except RuntimeError:
                timer.stop()

        timer.timeout.connect(tick)
        widget._icon_timer = timer
    timer.start()


def progress(widget) -> float:
    t0 = getattr(widget, "_icon_t0", None)
    if t0 is None:
        return 1.0
    return min(1.0, (time.monotonic() - t0) / DURATION)


def draw(painter: QPainter, widget, name: str, rect: QRectF, pix) -> None:
    """Draw `pix` into `rect`, moved by the widget's running icon animation (if any)."""
    t = progress(widget)
    if t >= 1 or config.style == "none" or motion.reduced():
        painter.drawPixmap(QRectF(rect).toRect(), pix)
        return
    dx, dy, rot, sx, sy = transform(kind_of(name), t, rect.width())
    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    c = rect.center()
    painter.translate(c.x() + dx, c.y() + dy)
    if rot:
        painter.rotate(rot)
    painter.scale(sx, sy)
    painter.drawPixmap(QRectF(-rect.width() / 2, -rect.height() / 2, rect.width(), rect.height()), pix,
                       QRectF(pix.rect()))
    painter.restore()


class Hooks(QObject):
    """App-wide: hovering or pressing a button with an icon plays its animation."""

    def eventFilter(self, obj, ev) -> bool:
        try:
            t = ev.type()
            if getattr(obj, "icon_name", None) and getattr(obj, "_press_scale", None) is not None:
                if (t == QEvent.HoverEnter and config.on_hover) or t == QEvent.MouseButtonPress:
                    if progress(obj) >= 1 or t == QEvent.MouseButtonPress:
                        play(obj)
        except (RuntimeError, AttributeError):
            pass
        return False


def install(app) -> Hooks:
    h = Hooks(app)
    app.installEventFilter(h)
    return h

