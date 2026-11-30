"""CSS order (CrossWorlds), built on Crossworld Skin & CSS Manager by NaruBag.

The Character Swapper tab is switched off for now (the focus is the CSS order); its code is kept below.
Portraits: racers your enabled mods replace show the mod's own select icon or its picture (Settings).

Tabs:
  Character Swapper  your mods on the left. Pick one and its characters appear in the middle. Drag a
                     character onto a racer slot on the right (Regular, AI Skin, AI Skin 1-3) to copy or
                     move it there. If "Show my mods' characters" is on, slots that one of your enabled mods
                     already fills show that mod's character, and you can swap the two in one go.
  CSS order          the character select grid. Drag icons to reorder them; the other icons slide out of the
                     way. You also get arrangements, an "edit as text" box and your own labels. Save builds a
                     "Custom CSS" mod and puts it at the top of the instance.
  Animations         how the tiles move: hover, drag, reorder, drop, swap effect, entrance, pulse, speed.

The engine and the CSS data come from your own copy of the tool (see bluestar/cw/cssmgr.py).
"""
from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QListWidget, QListWidgetItem, QPlainTextEdit, QTabWidget,
                               QVBoxLayout, QWidget)

from ... import games
from ...cw import cssmgr
from .. import motion, transitions
from ..app import Page
from ..controls import (Button, Card, Choice, IconLabel, OutlineButton, ResponsiveGrid, Scroll, SearchEdit, Switch,
                        hbox, label)
from ..look import look

MIME = "application/x-bm2-racer"

HOVERS = {"Lift": "lift", "Glow": "glow", "None": "none"}
DRAGS = {"Lift (grows, with a shadow)": "lift", "Ghost (see-through)": "ghost", "Plain": "plain"}
REORDERS = {"Spring": "spring", "Glide": "glide", "Fade": "fade", "None": "none"}
DROPS = {"Pop": "pop", "Ripple": "ripple", "None": "none"}
SWAPS = {"Beam": "beam", "Sparkle": "sparkle", "Beam + sparkle": "both", "None": "none"}
ENTRANCES = {"Cascade": "cascade", "Wave": "wave", "None": "none"}
SPEEDS = {"Slow (0.5×)": 0.5, "Relaxed (0.75×)": 0.75, "Normal": 1.0, "Quick (1.5×)": 1.5, "Fast (2×)": 2.0}
LAYOUTS = {"Full view (15)": 15, "9 column (9)": 9, "Scrollbar (8)": 8}
AI_COLORS = {"02": "#2d6bff", "yellow": "#ffc21a", "red": "#ff3b2f", "violet": "#a34dff", "turquoise": "#19d3c5",
             "blue": "#1f7bff", "pink": "#ff4fb8", "purple": "#7a3dff", "green": "#2fd34a"}


class Fx:
    hover = "lift"
    drag = "lift"
    reorder = "spring"
    drop = "pop"
    swap = "beam"
    entrance = "cascade"
    pulse = True
    speed = 1.0


fx = Fx()


def configure(s) -> None:
    fx.hover = s.css_hover if s.css_hover in HOVERS.values() else "lift"
    fx.drag = s.css_drag if s.css_drag in DRAGS.values() else "lift"
    fx.reorder = s.css_reorder if s.css_reorder in REORDERS.values() else "spring"
    fx.drop = s.css_drop if s.css_drop in DROPS.values() else "pop"
    fx.swap = s.css_swap_fx if s.css_swap_fx in SWAPS.values() else "beam"
    fx.entrance = s.css_entrance if s.css_entrance in ENTRANCES.values() else "cascade"
    fx.pulse = bool(s.css_select_pulse)
    try:
        fx.speed = max(0.25, min(3.0, float(s.css_anim_speed)))
    except (TypeError, ValueError):
        fx.speed = 1.0


def still() -> bool:
    return motion.reduced()


def pix_from(data: Optional[bytes]) -> Optional[QPixmap]:
    if not data:
        return None
    pm = QPixmap()
    if not pm.loadFromData(data) or pm.isNull():
        return None
    return pm


def spring_step(x: float, v: float, target: float, dt: float, k: float = 260.0, c: float = 24.0) -> tuple[float, float]:
    """One step of a damped spring (semi-implicit Euler): smooth at any frame rate."""
    a = k * (target - x) - c * v
    v += a * dt
    x += v * dt
    return x, v


def glide_step(x: float, target: float, dt: float, rate: float = 14.0) -> float:
    return x + (target - x) * (1 - math.exp(-rate * dt))


def insertion_index(pos: QPointF, origin: QPointF, cell_w: float, cell_h: float, cols: int, count: int) -> int:
    """Where a tile dropped at `pos` goes in a grid of `count` tiles (left / right half picks before / after)."""
    col = int((pos.x() - origin.x()) // cell_w)
    row = int((pos.y() - origin.y()) // cell_h)
    col = max(0, min(cols - 1, col))
    row = max(0, row)
    frac = ((pos.x() - origin.x()) - col * cell_w) / max(1.0, cell_w)
    idx = row * cols + col + (1 if frac > 0.5 else 0)
    return max(0, min(count, idx))


def place_relative(order: list[str], key: str, target: Optional[str], after: bool) -> list[str]:
    out = [k for k in order if k != key]
    if target is None or target not in out:
        return out + [key]
    i = out.index(target)
    out.insert(i + 1 if after else i, key)
    return out


# --------------------------------------------------------------------------- #
# painting one tile
# --------------------------------------------------------------------------- #
def paint_tile(p: QPainter, r: QRectF, pix: Optional[QPixmap], name: str, *, ai: str = "", ai_color: str = "",
               mod: str = "", mod_pix: Optional[QPixmap] = None, locked: bool = False, slot: int = 0,
               selected: float = 0.0, hover: float = 0.0, highlight: float = 0.0, dim: bool = False) -> None:
    lk = look()
    rad = r.width() * 0.12
    path = QPainterPath()
    path.addRoundedRect(r, rad, rad)
    p.save()
    if dim:
        p.setOpacity(p.opacity() * 0.2)
    p.setPen(Qt.NoPen)
    p.setBrush(lk.color("raised"))
    p.drawPath(path)
    p.setClipPath(path)
    show = mod_pix or pix
    if show is not None:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        sc = max(r.width() / show.width(), r.height() / show.height())
        w, h = show.width() * sc, show.height() * sc
        top = r.top() if show is pix else r.center().y() - h / 2     # mod pictures: centred crop
        p.drawPixmap(QRectF(r.center().x() - w / 2, top, w, h), show, QRectF(show.rect()))
    else:
        p.setPen(lk.color("text"))
        f = QFont(lk.font(8, bold=True))
        p.setFont(f)
        p.drawText(r.adjusted(3, 3, -3, -3), Qt.AlignCenter | Qt.TextWordWrap, name)
    if ai and show is pix and ai_color:                     # a plain AI tile: tinted like the game's
        tint = QColor(ai_color)
        tint.setAlphaF(0.22)
        p.fillRect(r, tint)
    if hover > 0.001 and fx.hover == "glow":
        g = QColor(lk.color("brand"))
        g.setAlphaF(0.18 * hover)
        p.fillRect(r, g)
    f = QFont(lk.font(7, bold=True))
    f.setPixelSize(max(7, int(r.width() * 0.15)))
    p.setFont(f)
    fm = QFontMetricsF(f)

    def badge(text: str, at: QPointF, bg: QColor, right: bool = False) -> None:
        w = fm.horizontalAdvance(text) + 6
        h = fm.height()
        x = at.x() - w if right else at.x()
        box = QRectF(x, at.y(), w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(box, h / 3, h / 3)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignCenter, text)

    if slot:
        badge(str(slot), QPointF(r.left() + 2, r.bottom() - fm.height() - 2), QColor(0, 0, 0, 150))
    if ai:
        badge(ai, QPointF(r.right() - 2, r.top() + 2), QColor(ai_color or "#2d6bff"), right=True)
    if mod:
        badge("MOD", QPointF(r.left() + 2, r.top() + 2), lk.color("brand"))
    if locked:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 140))
        lr = QRectF(r.right() - r.width() * 0.3, r.bottom() - r.width() * 0.3, r.width() * 0.26, r.width() * 0.26)
        p.drawRoundedRect(lr, 3, 3)
        p.setPen(QPen(QColor(255, 255, 255), max(1.0, lr.width() * 0.1)))
        p.setBrush(Qt.NoBrush)
        body = QRectF(lr.left() + lr.width() * 0.22, lr.top() + lr.height() * 0.45, lr.width() * 0.56,
                      lr.height() * 0.4)
        p.drawRect(body)
        p.drawArc(QRectF(lr.left() + lr.width() * 0.3, lr.top() + lr.height() * 0.15, lr.width() * 0.4,
                         lr.height() * 0.5), 0, 180 * 16)
    p.restore()
    edge = QColor(lk.color("divider"))
    width = 1.0
    if highlight > 0.001:
        edge = QColor(lk.color("brand"))
        edge.setAlphaF(0.4 + 0.6 * highlight)
        width = 1.0 + 2.0 * highlight
    if selected > 0.001:
        edge = QColor(lk.color("brand"))
        width = max(width, 2.0 + selected)
    p.setPen(QPen(edge, width))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)


# --------------------------------------------------------------------------- #
# the CSS grid: all tiles painted here, so moving 150 of them stays smooth
# --------------------------------------------------------------------------- #
class _Tile:
    __slots__ = ("x", "y", "vx", "vy", "alpha", "hover", "pop", "born")

    def __init__(self, x: float, y: float, born: float):
        self.x, self.y, self.vx, self.vy = x, y, 0.0, 0.0
        self.alpha, self.hover, self.pop, self.born = 1.0, 0.0, 0.0, born


class CssGrid(QWidget):
    orderChanged = Signal(list)        # the visible order after a drag or a key press
    selectedChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.keys: list[str] = []
        self.names: dict[str, str] = {}
        self.info: dict[str, dict] = {}
        self.pix: dict[str, Optional[QPixmap]] = {}
        self.mods: dict[str, tuple[Optional[QPixmap], str]] = {}
        self.cols = 15
        self.selected = ""
        self.query = ""
        self.tiles: dict[str, _Tile] = {}
        self.hovered = ""
        self.press: Optional[tuple[str, QPointF]] = None
        self.dragging = ""
        self.drag_pos = QPointF()
        self.drag_off = QPointF()
        self.preview: list[str] = []
        self.ripples: list[tuple[QPointF, float]] = []
        self.t0 = time.monotonic()
        self.last = self.t0
        self._timer = motion.frame_timer(self, self._tick)
        self.setMinimumHeight(look().px(200))

    # ---- geometry -------------------------------------------------------------------------------- #
    def cell(self) -> tuple[float, float, float]:
        gap = look().px(6)
        w = max(24.0, (self.width() - gap * (self.cols + 1)) / self.cols)
        return w, w * 1.18, gap

    def origin(self) -> QPointF:
        _w, _h, gap = self.cell()
        return QPointF(gap, gap)

    def slot_pos(self, i: int) -> QPointF:
        w, h, gap = self.cell()
        o = self.origin()
        return QPointF(o.x() + (i % self.cols) * (w + gap), o.y() + (i // self.cols) * (h + gap))

    def heightForWidth(self, width: int) -> int:
        return self._needed(width)

    def _needed(self, width: Optional[int] = None) -> int:
        gap = look().px(6)
        w = max(24.0, ((width or self.width()) - gap * (self.cols + 1)) / self.cols)
        rows = max(1, math.ceil(len(self.keys) / self.cols))
        return int(rows * (w * 1.18 + gap) + gap)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.setMinimumHeight(self._needed())
        self._retarget(jump=True)

    # ---- data ------------------------------------------------------------------------------------ #
    def set_data(self, keys: list[str], names: dict, info: dict, pix: dict, entrance: bool = True) -> None:
        self.keys = list(keys)
        self.names, self.info, self.pix = names, info, pix
        now = time.monotonic()
        self.tiles = {}
        for i, k in enumerate(self.keys):
            pt = self.slot_pos(i)
            t = _Tile(pt.x(), pt.y(), now)
            if entrance and not still() and fx.entrance != "none":
                col, row = i % self.cols, i // self.cols
                delay = (i * 0.008) if fx.entrance == "cascade" else (col + row) * 0.03
                t.born = now + delay / fx.speed
                t.alpha = 0.0
            self.tiles[k] = t
        self.setMinimumHeight(self._needed())
        self._kick()

    def set_keys(self, keys: list[str]) -> None:
        """New visible order (after an arrangement or text): tiles slide to their new places."""
        now = time.monotonic()
        for k in keys:
            if k not in self.tiles:
                pt = self.slot_pos(len(self.tiles))
                self.tiles[k] = _Tile(pt.x(), pt.y(), now)
        self.keys = list(keys)
        self.setMinimumHeight(self._needed())
        self._retarget()

    def set_mods(self, mods: dict) -> None:
        self.mods = mods
        self.update()

    def set_cols(self, cols: int) -> None:
        self.cols = cols
        self.setMinimumHeight(self._needed())
        self._retarget()

    def set_query(self, q: str) -> None:
        self.query = q.strip().lower()
        self.update()

    def select(self, k: str) -> None:
        self.selected = k
        self.selectedChanged.emit(k)
        self._kick()

    # ---- animation ------------------------------------------------------------------------------- #
    def _shown(self) -> list[str]:
        return self.preview if self.dragging else self.keys

    def _retarget(self, jump: bool = False) -> None:
        if jump or still() or fx.reorder == "none":
            for i, k in enumerate(self._shown()):
                pt = self.slot_pos(i)
                t = self.tiles.get(k)
                if t:
                    t.x, t.y, t.vx, t.vy = pt.x(), pt.y(), 0.0, 0.0
            self.update()
            return
        if fx.reorder == "fade":
            for i, k in enumerate(self._shown()):
                pt = self.slot_pos(i)
                t = self.tiles.get(k)
                if t and (abs(t.x - pt.x()) > 1 or abs(t.y - pt.y()) > 1):
                    t.x, t.y = pt.x(), pt.y()
                    t.alpha = 0.0
        self._kick()

    def _kick(self) -> None:
        if not self._timer.isActive():
            self.last = time.monotonic()
            self._timer.setInterval(motion.frame_ms())
            self._timer.start()
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, now - self.last) * fx.speed
        self.last = now
        busy = False
        for i, k in enumerate(self._shown()):
            t = self.tiles.get(k)
            if t is None or k == self.dragging:
                continue
            pt = self.slot_pos(i)
            if now < t.born:
                busy = True
                continue
            if fx.reorder == "spring" and not still():
                t.x, t.vx = spring_step(t.x, t.vx, pt.x(), dt)
                t.y, t.vy = spring_step(t.y, t.vy, pt.y(), dt)
            elif fx.reorder == "glide" and not still():
                t.x = glide_step(t.x, pt.x(), dt)
                t.y = glide_step(t.y, pt.y(), dt)
            else:
                t.x, t.y = pt.x(), pt.y()
            if abs(t.x - pt.x()) + abs(t.y - pt.y()) > 0.3 or abs(t.vx) + abs(t.vy) > 2:
                busy = True
            else:
                t.x, t.y, t.vx, t.vy = pt.x(), pt.y(), 0.0, 0.0
            if t.alpha < 1:
                t.alpha = min(1.0, t.alpha + dt * 4.5)
                busy = True
            goal = 1.0 if (k == self.hovered and fx.hover != "none") else 0.0
            if abs(t.hover - goal) > 0.01:
                t.hover = glide_step(t.hover, goal, dt, 16)
                busy = True
            if t.pop > 0.001:
                t.pop = max(0.0, t.pop - dt * 2.8)
                busy = True
        self.ripples = [(c, s) for c, s in self.ripples if now - s < 0.6 / fx.speed]
        busy = busy or bool(self.ripples) or bool(self.dragging) or (bool(self.selected) and fx.pulse)
        if not busy or still():
            self._timer.stop()
        self.update()

    def land(self, k: str) -> None:
        t = self.tiles.get(k)
        if t is None or still():
            return
        if fx.drop == "pop":
            t.pop = 1.0
        elif fx.drop == "ripple":
            w, h, _g = self.cell()
            self.ripples.append((QPointF(t.x + w / 2, t.y + h / 2), time.monotonic()))
        self._kick()

    # ---- painting -------------------------------------------------------------------------------- #
    def tile_args(self, k: str) -> dict:
        r = self.info.get(k, {})
        m = self.mods.get(k)
        ai = ""
        if r.get("kind") == "ai":
            num = k[-1] if k[-2:-1] == "0" and k[-1].isdigit() else ""
            ai = "AI " + num if num else "AI"
        return dict(ai=ai.strip(), ai_color=AI_COLORS.get(r.get("color") or "", "#2d6bff"),
                    mod=m[1] if m else "", mod_pix=m[0] if m else None, locked=bool(r.get("locked")))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, _gap = self.cell()
        now = time.monotonic()
        order = self._shown()
        for i, k in enumerate(order):
            if k == self.dragging:
                continue
            t = self.tiles.get(k)
            if t is None or now < t.born:
                continue
            self._paint_one(p, k, QRectF(t.x, t.y, w, h), i + 1, t, now)
        for c, start in self.ripples:
            q = min(1.0, (now - start) * fx.speed / 0.6)
            col = QColor(look().color("brand"))
            col.setAlphaF(0.6 * (1 - q))
            p.setPen(QPen(col, 2.5))
            p.setBrush(Qt.NoBrush)
            rad = w * (0.3 + 0.9 * q)
            p.drawEllipse(c, rad, rad)
        if self.dragging:
            k = self.dragging
            r = QRectF(self.drag_pos.x() - self.drag_off.x(), self.drag_pos.y() - self.drag_off.y(), w, h)
            p.save()
            if fx.drag == "lift":
                for i in range(4):
                    sh = QColor(0, 0, 0)
                    sh.setAlphaF(0.08)
                    d = 2 + i * 3
                    p.setPen(Qt.NoPen)
                    p.setBrush(sh)
                    p.drawRoundedRect(r.adjusted(-d, -d + 6, d, d + 6), w * 0.12 + d, w * 0.12 + d)
                p.translate(r.center())
                p.scale(1.1, 1.1)
                p.rotate(-2.5)
                p.translate(-r.center())
            elif fx.drag == "ghost":
                p.setOpacity(0.6)
            idx = order.index(k) + 1 if k in order else 0
            paint_tile(p, r, self.pix.get(k), self.names.get(k, k), slot=idx, selected=1.0, **self.tile_args(k))
            p.restore()
        p.end()

    def _paint_one(self, p: QPainter, k: str, r: QRectF, slot: int, t: _Tile, now: float) -> None:
        p.save()
        a = t.alpha
        if now - t.born < 0.35 and fx.entrance != "none" and not still():
            e = motion.ease_out(min(1.0, (now - t.born) * fx.speed / 0.35))
            a = min(a, e)
            if fx.entrance == "cascade":
                r = r.translated(0, (1 - e) * r.height() * 0.25)
            else:
                p.translate(r.center())
                p.scale(0.6 + 0.4 * e, 0.6 + 0.4 * e)
                p.translate(-r.center())
        p.setOpacity(max(0.0, min(1.0, a)))
        lift = t.hover if fx.hover == "lift" else 0.0
        if lift > 0.001:
            r = r.translated(0, -look().px(3) * lift)
        if t.pop > 0.001:
            s = 1 + 0.12 * math.sin(t.pop * math.pi) * t.pop
            p.translate(r.center())
            p.scale(s, s)
            p.translate(-r.center())
        sel = 0.0
        if k == self.selected:
            sel = 1.0
            if fx.pulse and not still():
                sel = 0.5 + 0.5 * math.sin((now - self.t0) * 4.0)
        name = self.names.get(k, k)
        dim = bool(self.query) and self.query not in name.lower() and self.query not in k.lower()
        paint_tile(p, r, self.pix.get(k), name, slot=slot, selected=sel, hover=t.hover, dim=dim,
                   **self.tile_args(k))
        p.restore()

    # ---- mouse and keys -------------------------------------------------------------------------- #
    def key_at(self, pos: QPointF) -> str:
        w, h, _g = self.cell()
        for k in self._shown():
            t = self.tiles.get(k)
            if t and QRectF(t.x, t.y, w, h).contains(pos):
                return k
        return ""

    def mouseMoveEvent(self, e) -> None:
        pos = QPointF(e.position())
        if self.dragging:
            self.drag_pos = pos
            w, h, gap = self.cell()
            rest = [k for k in self.keys if k != self.dragging]
            centre = QPointF(pos.x() - self.drag_off.x() + w / 2, pos.y() - self.drag_off.y() + h / 2)
            idx = insertion_index(centre, self.origin(), w + gap, h + gap, self.cols, len(rest))
            new = rest[:idx] + [self.dragging] + rest[idx:]
            if new != self.preview:
                self.preview = new
                self._retarget()
            self._kick()
            return
        if self.press and (pos - self.press[1]).manhattanLength() > look().px(6):
            k = self.press[0]
            t = self.tiles[k]
            self.dragging = k
            self.drag_off = QPointF(self.press[1].x() - t.x, self.press[1].y() - t.y)
            self.drag_pos = pos
            self.preview = list(self.keys)
            self.setCursor(Qt.ClosedHandCursor)
            self._kick()
            return
        k = self.key_at(pos)
        if k != self.hovered:
            self.hovered = k
            self.setCursor(Qt.OpenHandCursor if k else Qt.ArrowCursor)
            self._kick()

    def leaveEvent(self, e) -> None:
        self.hovered = ""
        self._kick()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        pos = QPointF(e.position())
        k = self.key_at(pos)
        self.setFocus()
        if k:
            self.press = (k, pos)
            self.select(k)

    def mouseReleaseEvent(self, e) -> None:
        if self.dragging:
            k = self.dragging
            t = self.tiles.get(k)
            if t is not None:              # start the landing from where it was let go
                t.x, t.y = self.drag_pos.x() - self.drag_off.x(), self.drag_pos.y() - self.drag_off.y()
                t.vx = t.vy = 0.0
            self.keys = list(self.preview)
            self.dragging = ""
            self.preview = []
            self.setCursor(Qt.OpenHandCursor)
            self._retarget()
            self.land(k)
            self.orderChanged.emit(list(self.keys))
        self.press = None

    def keyPressEvent(self, e) -> None:
        d = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -self.cols, Qt.Key_Down: self.cols}.get(e.key())
        if not d or not self.selected or self.selected not in self.keys:
            return super().keyPressEvent(e)
        i = self.keys.index(self.selected)
        j = max(0, min(len(self.keys) - 1, i + d))
        if i == j:
            return
        new = list(self.keys)
        new.pop(i)
        new.insert(j, self.selected)
        self.keys = new
        self._retarget()
        self.land(self.selected)
        self.orderChanged.emit(list(self.keys))


# --------------------------------------------------------------------------- #
# Character Swapper widgets
# --------------------------------------------------------------------------- #
class CharChip(QWidget):
    """One of your mod's characters: click to see where it can go, drag it onto a slot."""

    picked = Signal(int)

    def __init__(self, index: int, title: str, sub: str, pix: Optional[QPixmap], parent=None):
        super().__init__(parent)
        self.index, self.title, self.sub, self.pix = index, title, sub, pix
        self.hover = 0.0
        self.selected = False
        self.press: Optional[QPointF] = None
        self.setCursor(Qt.OpenHandCursor)
        self.setFixedSize(look().px(118), look().px(150))
        self._timer = motion.frame_timer(self, self._tick)

    def _tick(self) -> None:
        goal = 1.0 if self.underMouse() and fx.hover != "none" else 0.0
        self.hover = glide_step(self.hover, goal, motion.frame_ms() / 1000 * fx.speed, 16)
        if abs(self.hover - goal) < 0.01:
            self.hover = goal
            self._timer.stop()
        self.update()

    def enterEvent(self, e) -> None:
        self._timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._timer.start()
        super().leaveEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lk = look()
        tile = QRectF(lk.px(9), lk.px(6) - (lk.px(3) * self.hover if fx.hover == "lift" else 0),
                      self.width() - lk.px(18), self.width() - lk.px(18))
        paint_tile(p, tile, self.pix, self.title, selected=1.0 if self.selected else 0.0, hover=self.hover)
        p.setPen(lk.color("contrast"))
        p.setFont(lk.font(9, bold=True))
        txt = QRectF(0, tile.bottom() + lk.px(4), self.width(), lk.px(16))
        p.drawText(txt, Qt.AlignHCenter | Qt.AlignTop, QFontMetricsF(p.font()).elidedText(self.title, Qt.ElideRight,
                                                                                          self.width()))
        p.setPen(lk.color("muted"))
        p.setFont(lk.font(8))
        p.drawText(txt.translated(0, lk.px(15)), Qt.AlignHCenter | Qt.AlignTop, self.sub)
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.press = QPointF(e.position())
            self.picked.emit(self.index)

    def mouseMoveEvent(self, e) -> None:
        if self.press is None or (QPointF(e.position()) - self.press).manhattanLength() < look().px(6):
            return
        self.press = None
        self.picked.emit(self.index)
        drag = QDrag(self)
        md = QMimeData()
        md.setData(MIME, str(self.index).encode())
        drag.setMimeData(md)
        pm = self.grab()
        if fx.drag != "plain":
            out = QPixmap(pm.size())
            out.setDevicePixelRatio(pm.devicePixelRatio())
            out.fill(Qt.transparent)
            q = QPainter(out)
            q.setOpacity(0.6 if fx.drag == "ghost" else 0.92)
            q.drawPixmap(0, 0, pm)
            q.end()
            pm = out
        drag.setPixmap(pm)
        drag.setHotSpot(QPointF(e.position()).toPoint())
        self.setCursor(Qt.ClosedHandCursor)
        drag.exec(Qt.CopyAction)
        self.setCursor(Qt.OpenHandCursor)

    def mouseReleaseEvent(self, e) -> None:
        self.press = None


class SlotTile(QWidget):
    """A racer slot you can drop a character on."""

    dropped = Signal(int, int)          # source index, target index

    def __init__(self, index: int, target: dict, pix: Optional[QPixmap], occupant: Optional[tuple], parent=None):
        super().__init__(parent)
        self.index, self.target, self.pix = index, target, pix
        self.occupant = occupant          # (QPixmap or None, mod name) - an enabled mod already fills it
        self.hover = 0.0
        self.over = 0.0
        self.over_goal = 0.0
        self.pop = 0.0
        self.ripple = -1.0
        self.born = time.monotonic()
        self.setAcceptDrops(True)
        self.setFixedSize(look().px(104), look().px(140))
        self.setToolTip(target.get("label", "") + (f"\nNow: {occupant[1]}" if occupant else ""))
        self._timer = motion.frame_timer(self, self._tick)
        if not still() and fx.entrance != "none":
            self._timer.start()

    def _tick(self) -> None:
        dt = motion.frame_ms() / 1000 * fx.speed
        busy = False
        goal = 1.0 if self.underMouse() and fx.hover != "none" else 0.0
        for attr, g in (("hover", goal), ("over", self.over_goal)):
            v = getattr(self, attr)
            nv = glide_step(v, g, dt, 18)
            if abs(nv - g) < 0.01:
                nv = g
            else:
                busy = True
            setattr(self, attr, nv)
        if self.pop > 0:
            self.pop = max(0.0, self.pop - dt * 2.8)
            busy = True
        if self.ripple >= 0:
            self.ripple += dt / 0.6
            if self.ripple > 1:
                self.ripple = -1.0
            busy = True
        if time.monotonic() - self.born < 0.5:
            busy = True
        if not busy:
            self._timer.stop()
        self.update()

    def enterEvent(self, e) -> None:
        self._timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._timer.start()
        super().leaveEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
            self.over_goal = 1.0
            self._timer.start()

    def dragLeaveEvent(self, e) -> None:
        self.over_goal = 0.0
        self._timer.start()

    def dropEvent(self, e) -> None:
        self.over_goal = 0.0
        try:
            src = int(bytes(e.mimeData().data(MIME)).decode())
        except ValueError:
            return
        e.acceptProposedAction()
        self.landed()
        self.dropped.emit(src, self.index)

    def landed(self) -> None:
        if still():
            return
        if fx.drop == "pop":
            self.pop = 1.0
        elif fx.drop == "ripple":
            self.ripple = 0.0
        self._timer.start()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lk = look()
        age = (time.monotonic() - self.born) * fx.speed
        if fx.entrance != "none" and not still() and age < 0.4:
            e = motion.ease_out(age / 0.4)
            p.setOpacity(e)
            p.translate(0, (1 - e) * lk.px(10))
        tile = QRectF(lk.px(6), lk.px(6), self.width() - lk.px(12), self.width() - lk.px(12))
        if fx.hover == "lift":
            tile = tile.translated(0, -lk.px(3) * self.hover)
        if self.pop > 0:
            s = 1 + 0.14 * math.sin(self.pop * math.pi) * self.pop
            p.translate(tile.center())
            p.scale(s, s)
            p.translate(-tile.center())
        mod_pix, mod = (self.occupant if self.occupant else (None, ""))
        slot = self.target.get("slot", "")
        ai = "" if slot == "regular" else ("AI" if slot == "ai" else "AI " + slot[2:])
        paint_tile(p, tile, self.pix, self.target.get("label", ""), ai=ai,
                   ai_color=AI_COLORS.get(self.target.get("color") or "", "#2d6bff"), mod=mod, mod_pix=mod_pix,
                   hover=self.hover, highlight=self.over)
        if self.ripple >= 0:
            col = QColor(lk.color("brand"))
            col.setAlphaF(0.7 * (1 - self.ripple))
            p.setPen(QPen(col, 2.5))
            p.setBrush(Qt.NoBrush)
            rad = tile.width() * (0.3 + 0.7 * self.ripple)
            p.drawEllipse(tile.center(), rad, rad)
        p.resetTransform()
        p.setPen(lk.color("contrast"))
        p.setFont(lk.font(8, bold=True))
        txt = QRectF(0, tile.bottom() + lk.px(4), self.width(), lk.px(30))
        p.drawText(txt, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, self.target.get("label", ""))
        p.end()


class SwapFx(QWidget):
    """After a swap: a beam from the character to its new slot and/or sparkles there."""

    def __init__(self, host: QWidget, a: QPointF, b: QPointF):
        super().__init__(host)
        self.a, self.b = a, b
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(host.rect())
        self.t0 = time.monotonic()
        rnd = random.Random()
        self.sparks = [(rnd.uniform(0, 2 * math.pi), rnd.uniform(0.4, 1.0), rnd.uniform(2, 4)) for _ in range(22)]
        self._timer = motion.frame_timer(self, self._tick, start=True)
        self.show()
        self.raise_()

    def _tick(self) -> None:
        if (time.monotonic() - self.t0) * fx.speed > 1.3:
            self._timer.stop()
            self.hide()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = (time.monotonic() - self.t0) * fx.speed
        brand = look().color("brand")
        if fx.swap in ("beam", "both"):
            path = QPainterPath(self.a)
            mid = QPointF((self.a.x() + self.b.x()) / 2, min(self.a.y(), self.b.y()) - look().px(60))
            path.quadTo(mid, self.b)
            head = min(1.0, t / 0.6)
            tail = max(0.0, (t - 0.35) / 0.6)
            for i in range(36):
                f = tail + (head - tail) * i / 35
                c = QColor(brand)
                c.setAlphaF(max(0.0, 0.25 + 0.75 * i / 35) * (1 - max(0.0, t - 0.9) / 0.4))
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawEllipse(path.pointAtPercent(max(0.0, min(1.0, f))), 3.0, 3.0)
        if fx.swap in ("sparkle", "both") and t > 0.45:
            q = min(1.0, (t - 0.45) / 0.8)
            for ang, sp, size in self.sparks:
                d = look().px(70) * sp * motion.ease_out(q)
                c = QColor(brand).lighter(140)
                c.setAlphaF(1 - q)
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawEllipse(QPointF(self.b.x() + math.cos(ang) * d, self.b.y() + math.sin(ang) * d),
                              size * (1 - q * 0.5), size * (1 - q * 0.5))
        p.end()


class SwapDialog(QDialog):
    def __init__(self, parent, mod_name: str, src: dict, tgt: dict, occupant: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Swap character")
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"<b>{src.get('label')}</b> from <b>{mod_name}</b> → <b>{tgt.get('label')}</b>",
                            wrap=True))
        self.mode = Choice(self, ["Copy into a new mod", "Move (turns the original off)"],
                           "Copy into a new mod", width=280)
        lay.addLayout(hbox(label("How"), None, self.mode))
        self.swap_back = Switch(checked=bool(occupant))
        self.swap_back.setVisible(bool(occupant))
        if occupant:
            lay.addLayout(hbox(label(f"Also move <b>{occupant}</b> (now in that slot) into "
                                     f"{src.get('label')} - a full swap", wrap=True), None, self.swap_back))
        self.icons = Switch(checked=True)
        lay.addLayout(hbox(label("Bring the mod's select-screen icons"), None, self.icons))
        pretty = tgt.get("label", "").replace(" (", " - ").replace(")", "")
        self.out_name = SearchEdit("Name of the new mod")
        self.out_name.setText(f"{mod_name} ({pretty})")
        lay.addWidget(label("New mod name", "muted"))
        lay.addWidget(self.out_name)
        self.game_name = SearchEdit("Name shown in game (empty = leave it)")
        lay.addWidget(label("Name in game (optional)", "muted"))
        lay.addWidget(self.game_name)
        ok = Button("Swap", kind="brand", icon="swap_horiz")
        ok.clicked.connect(self.accept)
        cancel = Button("Cancel", kind="ghost")
        cancel.clicked.connect(self.reject)
        lay.addLayout(hbox(None, cancel, ok))
        self.resize(look().px(520), self.sizeHint().height())

    def values(self) -> dict:
        return {"move": self.mode.value().startswith("Move"), "swap_back": self.swap_back.isChecked(),
                "icons": self.icons.isChecked(), "out_name": self.out_name.text().strip(),
                "game_name": self.game_name.text().strip()}


# --------------------------------------------------------------------------- #
# the page
# --------------------------------------------------------------------------- #
class CssPage(Page):
    title = "CSS order"
    nav = "css"

    def __init__(self, app, **kw):
        super().__init__(app, **kw)
        s = self.core.settings
        configure(s)
        self.inst: Optional[cssmgr.Install] = None
        self.mods: list[cssmgr.ModInfo] = []
        self.inspect: Optional[dict] = None
        self.current_mod: Optional[cssmgr.ModInfo] = None
        self.source = 0
        self.mod_icons: dict[str, tuple[Optional[QPixmap], str, int]] = {}   # row id -> (icon, mod, rank)
        self.data: Optional[cssmgr.CssData] = None
        self.classified: dict[str, list[str]] = {}
        self.not_skin: set[str] = set()                 # containers the engine says touch no racer model

        top = Card(padding=12)
        self.inst_lbl = label("Looking for Crossworld Skin & CSS Manager…", "muted", wrap=True)
        find = OutlineButton("Find again", icon="travel_explore")
        find.clicked.connect(lambda: self.find_install(force=True))
        browse = OutlineButton("Choose its folder…", icon="folder_open")
        browse.clicked.connect(self.browse_install)
        dl = Button("Get it", kind="ghost", icon="download")
        dl.clicked.connect(lambda: self._open_url(cssmgr.RELEASES_URL))
        top.lay.addLayout(hbox(IconLabel("dashboard", "Crossworld Skin & CSS Manager", "title", color="brand"),
                               None, dl, browse, find))
        top.lay.addWidget(self.inst_lbl)
        names = {i.name: i.id for i in self.core.instances.list()}
        self.instances = names
        cur = s.css_instance_id or self.core.instances.applied_id
        cur_name = next((n for n, i in names.items() if i == cur), next(iter(names), ""))
        self.inst_box = Choice(top, list(names) or ["(no instances)"], cur_name, width=260)
        self.inst_box.changed.connect(lambda _t: self.instance_changed())
        top.lay.addLayout(hbox(label("Mods from instance"), self.inst_box, None,
                               label("Enabled mods count as on; the top of the list wins.", "muted")))
        self.lay.addWidget(top)

        self.tabs = QTabWidget()
        self.lay.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_css(), "CSS order")
        self.tabs.addTab(self._build_anims(), "Animations")
        transitions.attach_tabs(self.tabs)
        QTimer.singleShot(0, self.find_install)

    # ================================================================== #
    # setup
    # ================================================================== #
    def _open_url(self, url: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(url))

    def instance_id(self) -> str:
        return self.instances.get(self.inst_box.value(), "")

    def instance_changed(self) -> None:
        self.core.settings.css_instance_id = self.instance_id()
        self.core.save_settings()
        self.reload_mods()

    def find_install(self, force: bool = False) -> None:
        s = self.core.settings
        hints = []
        try:
            root = Path(s.game_path) if s.game_path else None
            if root:
                hints += [root, root.parent]
        except (TypeError, ValueError):
            pass

        def work():
            return cssmgr.find_install("" if force else s.css_install_dir, hints)

        self.app.run_bg(work, self._found, status="Looking for Crossworld Skin & CSS Manager…", quiet=True)

    def browse_install(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Crossworld Skin & CSS Manager folder",
                                                self.core.settings.css_install_dir)
        if path:
            got = cssmgr.install_at(Path(path))
            if not got:
                self.app.toast("No engine or CSS data in that folder", "warn")
                return
            self._found(got)

    def _found(self, inst: Optional[cssmgr.Install]) -> None:
        self.inst = inst
        if inst is None:
            self.inst_lbl.setText("Not found. Download Crossworld Skin & CSS Manager (NaruBag), unzip it anywhere, "
                                  "then press “Choose its folder…”. Its engine does the character swaps and its "
                                  "data gives the CSS grid.")
            self.css_status.setText("Needs Crossworld Skin & CSS Manager (see above).")
            return
        s = self.core.settings
        if str(inst.root) != s.css_install_dir:
            s.css_install_dir = str(inst.root)
            self.core.save_settings()
        self.inst_lbl.setText("Using " + inst.describe())
        self.reload_mods()
        self.load_css()

    def engine(self) -> Optional[cssmgr.Engine]:
        if not self.inst or not self.inst.engine:
            self.app.toast("Crossworld Skin & CSS Manager's engine wasn't found", "warn")
            return None
        return cssmgr.Engine(self.inst.engine)

    def game_args(self) -> list[str]:
        g = self.core.settings.game_path
        return ["--game-dir", g] if g else []

    # ================================================================== #
    # Character Swapper
    # ================================================================== #
    def _build_swapper(self) -> QWidget:
        page = QWidget()
        L = QVBoxLayout(page)
        L.setContentsMargins(0, look().px(8), 0, 0)
        s = self.core.settings
        self.only_on = Switch(checked=s.css_only_enabled)
        self.only_on.clicked.connect(lambda *_: self._save_switch("css_only_enabled", self.only_on))
        self.show_mods = Switch(checked=s.css_show_mod_chars)
        self.show_mods.clicked.connect(lambda *_: self._save_switch("css_show_mod_chars", self.show_mods,
                                                                     self.show_targets))
        refresh = OutlineButton("Refresh", icon="refresh")
        refresh.clicked.connect(self.reload_mods)
        L.addLayout(hbox(label("Only enabled mods"), self.only_on, label("Show my mods' characters on the slots"),
                         self.show_mods, None, refresh))
        row = hbox()
        left = Card(padding=10)
        left.lay.addWidget(label("<b>Your skin mods</b>"))
        self.mod_list = QListWidget()
        self.mod_list.currentRowChanged.connect(self.mod_picked)
        left.lay.addWidget(self.mod_list, 1)
        self.mod_note = label("", "muted", wrap=True)
        left.lay.addWidget(self.mod_note)
        left.setMinimumWidth(look().px(250))
        row.addWidget(left, 2)
        mid = Card(padding=10)
        mid.lay.addWidget(label("<b>Its characters</b> - drag one onto a slot"))
        self.chars = ResponsiveGrid(min_col=124, max_cols=3)
        mid.lay.addWidget(self.chars, 1)
        self.chars_note = label("Pick a mod.", "muted", wrap=True)
        mid.lay.addWidget(self.chars_note)
        row.addWidget(mid, 2)
        right = Card(padding=10)
        right.lay.addWidget(label("<b>Slots</b> - drop a character here"))
        self.slot_scroll = Scroll(spacing=6)
        self.slots = ResponsiveGrid(min_col=110, max_cols=8)
        self.slot_scroll.lay.addWidget(self.slots)
        self.slot_scroll.lay.addStretch(1)
        right.lay.addWidget(self.slot_scroll, 1)
        row.addWidget(right, 4)
        L.addLayout(row, 1)
        self.log = label("", "muted", wrap=True)
        L.addWidget(self.log)
        return page

    def _save_switch(self, key: str, sw, then=None) -> None:
        setattr(self.core.settings, key, sw.isChecked())
        self.core.save_settings()
        if then is not None:
            then()
        else:
            self.fill_mod_list()

    def mods_args(self) -> list[str]:
        """--game-dir and --mods-dir: the engine looks for BlueStar's Mods folder otherwise."""
        args = self.game_args()
        try:
            args += ["--mods-dir", str(self.core.mods_dir())]
        except Exception:  # noqa: BLE001 - game folder not set yet
            pass
        return args

    def reload_mods(self) -> None:
        """Read the instance's mods and ask the engine which racers your enabled mods replace, with their
        select icons; with the mods' own pictures, those become the tiles' portraits."""
        iid = self.instance_id()
        if not iid:
            return
        state = self.core
        args = self.mods_args()

        def work():
            mods = cssmgr.instance_mods(state, iid)
            eng = cssmgr.Engine(self.inst.engine) if self.inst and self.inst.engine else None
            kind, tables = cssmgr.tables_for(mods)
            found: dict = {}
            note = ""
            pm = cssmgr.portrait_mods(mods)
            if not eng:
                note = "Your mods' portraits need Crossworld Skin & CSS Manager's engine (see above)."
            elif not tables:
                note = "Turn on True CSSE in this instance to see your mods' portraits on the grid."
            elif pm:
                files, owner = [], []
                for m in pm:
                    for u in m.utocs:
                        files.append(str(u))
                        owner.append(m)
                msgs = eng.run(["gui-mod-icons", *args, *files], tables=tables)
                done = cssmgr.first(msgs, "done")
                if done is None:
                    note = "Couldn't read your mods' portraits: " + cssmgr.error_of(msgs)
                for rid, v in ((done or {}).get("icons") or {}).items():
                    src = int(v.get("src") or 0)
                    m = owner[src] if 0 <= src < len(owner) else None
                    preview = None
                    if m is not None and m.thumb:
                        try:
                            preview = Path(m.thumb).read_bytes()
                        except OSError:
                            preview = None
                    found[rid] = {"icon": cssmgr.data_url_bytes(v.get("icon")), "preview": preview,
                                  "name": m.name if m else "a mod", "rank": m.rank if m else 0,
                                  "url": m.icon_url if m else ""}
            return mods, kind, found, note

        def done(res):
            mods, kind, found, note = res
            self.mods = mods
            self.tables_kind = kind
            self.portraits = {rid: {"icon": pix_from(e["icon"]), "preview": pix_from(e["preview"]),
                                    "name": e["name"], "rank": e["rank"], "url": e["url"]}
                              for rid, e in found.items()}
            self.mod_icons = {rid: (e["icon"] or e["preview"], e["name"], e["rank"])
                              for rid, e in self.portraits.items()}
            self.portrait_note = note
            for rid, e in self.portraits.items():      # no picture in the folder: its GameBanana one
                if e["preview"] is None and e["url"]:
                    self.app.images.load(e["url"], lambda pm, rid=rid: self._got_preview(rid, pm))
            if "mod_list" in vars(self):           # only when the Character Swapper tab is built
                self.fill_mod_list()
            self.css_mod_icons()

        self.app.run_bg(work, done, status="Reading your mods' portraits…")

    def _got_preview(self, rid: str, pm) -> None:
        e = getattr(self, "portraits", {}).get(rid)
        if e is None or pm is None or pm.isNull():
            return
        e["preview"] = pm
        try:
            self.css_mod_icons()
        except RuntimeError:
            pass

    def fill_mod_list(self) -> None:
        self.mod_list.blockSignals(True)
        self.mod_list.clear()
        shown = [m for m in cssmgr.skin_mods(self.mods) if (m.enabled or not self.only_on.isChecked())
                 and not all(str(u) in self.not_skin for u in m.utocs)]
        clash = cssmgr.conflicts(self.mods)
        self.shown_mods = shown
        for m in shown:
            slots = ", ".join(cssmgr.slot_label(s) for s in m.slots[:3]) + ("…" if len(m.slots) > 3 else "")
            it = QListWidgetItem(("" if m.enabled else "(off) ") + m.name + (f"\n   {slots}" if slots else ""))
            it.setData(Qt.UserRole, m.item_id)
            mine = [k for k in clash if any(cssmgr.slot_label(s) == k for s in m.slots)]
            if mine:
                it.setToolTip("Also replaced by another enabled mod: " + ", ".join(mine) +
                              " - only the one higher in the list shows.")
            self.mod_list.addItem(it)
        self.mod_list.blockSignals(False)
        kind = getattr(self, "tables_kind", "")
        self.mod_note.setText({"": "Turn on True CSSE or Separate, Ai Skins! in this instance: AI Skin 1-3 only "
                                   "get their own slots with one of them.",
                               "csse": "Racer table: True CSSE.", "separate": "Racer table: Separate, Ai Skins!.",
                               "combo": "Racer table: Separate AI Skins + CSSE Icons."}.get(kind, ""))
        if not shown:
            self.chars_note.setText("No skin mods here yet - install some, or turn off “Only enabled mods”.")

    def mod_picked(self, row: int) -> None:
        shown = getattr(self, "shown_mods", [])
        mod = shown[row] if 0 <= row < len(shown) else None
        eng = self.engine()
        if mod is None or eng is None:
            return
        self.current_mod = mod
        _kind, tables = cssmgr.tables_for(self.mods)
        extras = cssmgr.table_extras(self.mods, mod.item_id)

        def work():
            msgs = eng.run(["gui-inspect", *self.mods_args(), *extras, *[str(u) for u in mod.utocs]],
                           tables=tables or "")
            r = cssmgr.first(msgs, "inspect")
            if not r:
                raise cssmgr.CssError(cssmgr.error_of(msgs))
            return r["data"]

        def done(data):
            self.inspect = data
            self.show_sources()

        self.chars_note.setText("Reading the mod…")
        self.app.run_bg(work, done, status=f"Reading {mod.name}…",
                        on_error=lambda e: self.chars_note.setText(f"Couldn't read it: {e}"))

    def show_sources(self) -> None:
        srcs = (self.inspect or {}).get("sources") or []
        chips = []
        for s in srcs:
            pm = pix_from(cssmgr.data_url_bytes(s.get("icon"))) or pix_from(cssmgr.data_url_bytes(s.get("game_icon")))
            chip = CharChip(int(s.get("index", 0)), s.get("racer") or s.get("label", "?"), s.get("label", ""), pm)
            chip.picked.connect(self.source_picked)
            chips.append(chip)
        self.chars.set_widgets(chips)
        self.chip_widgets = chips
        self.chars_note.setText("" if srcs else "This mod doesn't change a racer model, so there's nothing to swap.")
        if srcs:
            self.source_picked(int(srcs[0].get("index", 0)))

    def source_picked(self, index: int) -> None:
        self.source = index
        for c in getattr(self, "chip_widgets", []):
            try:
                c.selected = c.index == index
                c.update()
            except RuntimeError:
                pass
        self.show_targets()

    def show_targets(self) -> None:
        srcs = (self.inspect or {}).get("sources") or []
        src = next((s for s in srcs if int(s.get("index", -1)) == self.source), None)
        tiles = []
        show = self.show_mods.isChecked()
        for t in (src or {}).get("targets") or []:
            occ = None
            if show and t.get("id") in self.mod_icons:
                pm, name, _rank = self.mod_icons[t["id"]]
                if not self.current_mod or name != self.current_mod.name:
                    occ = (pm, name)
            tile = SlotTile(int(t.get("index", 0)), t, pix_from(cssmgr.data_url_bytes(t.get("icon"))), occ)
            tile.dropped.connect(self.dropped)
            tiles.append(tile)
        self.slots.set_widgets(tiles)
        self.slot_widgets = tiles

    def dropped(self, src_index: int, tgt_index: int) -> None:
        srcs = (self.inspect or {}).get("sources") or []
        src = next((s for s in srcs if int(s.get("index", -1)) == src_index), None)
        if src is None or self.current_mod is None:
            return
        tgt = next((t for t in src.get("targets") or [] if int(t.get("index", -1)) == tgt_index), None)
        if tgt is None:
            return
        occ = self.mod_icons.get(tgt.get("id")) if self.show_mods.isChecked() else None
        occ_name = occ[1] if occ and occ[1] != self.current_mod.name else ""
        dlg = SwapDialog(self, self.current_mod.name, src, tgt, occ_name)
        if not dlg.exec():
            return
        self.run_swap(self.current_mod, src, tgt, dlg.values(), occ_name)

    def _port(self, eng, mod: cssmgr.ModInfo, src: dict, tgt: dict, out_name: str, icons: bool,
              game_name: str, say) -> Path:
        _kind, tables = cssmgr.tables_for(self.mods)
        out_root = cssmgr.temp_dir("bm2_swap_")
        args = ["gui-port", *self.game_args(), "--mods-dir", str(out_root), *cssmgr.table_extras(self.mods, mod.item_id),
                "--src", str(src["index"]), "--tgt", str(tgt["index"]), "--name", out_name or mod.name,
                "--author", "", "--out-name", out_name]
        if not icons:
            args.append("--no-icons")
        if mod.thumb:
            args += ["--thumb", str(mod.thumb)]
        msgs = eng.run(args + [str(u) for u in mod.utocs], tables=tables or "",
                       on_msg=lambda m: m.get("type") == "log" and say(m.get("msg", "")))
        done = cssmgr.first(msgs, "done")
        if not done:
            raise cssmgr.CssError(cssmgr.error_of(msgs))
        out_dir = Path(done["out_dir"])
        key = tgt.get("name_key") or ""
        if game_name and key and not key.startswith("table:"):          # BlueStar text: the in-game name
            langs = ["de", "en", "es", "es-US", "fr", "it", "jp", "ko", "pt", "ru", "th", "zh-Hans", "zh-Hant"]
            rows = [{"Language": lg, "Namespace": "DB_CharacterName", "Key": key, "Value": game_name} for lg in langs]
            (out_dir / "Bluestar Text").mkdir(exist_ok=True)
            (out_dir / "Bluestar Text" / "Name.json").write_text(json.dumps(rows, indent=4), encoding="utf-8")
        return out_dir

    def run_swap(self, mod: cssmgr.ModInfo, src: dict, tgt: dict, opts: dict, occ_name: str) -> None:
        eng = self.engine()
        iid = self.instance_id()
        if eng is None or not iid:
            return
        im = self.core.instances
        lines: list[str] = []
        bridge = self.app.bridge

        def say(msg: str) -> None:
            lines.append(msg)
            bridge.call.emit(lambda: self.log.setText(" · ".join(lines[-3:])))

        def work():
            made = []
            out = self._port(eng, mod, src, tgt, opts["out_name"], opts["icons"], opts["game_name"], say)
            made.append((mod, im.install_local_folder(iid, out, opts["out_name"] or out.name)))
            if opts["swap_back"] and occ_name:                 # the other mod into this character's old slot
                other = next((m for m in self.mods if m.name == occ_name), None)
                if other:
                    msgs = eng.run(["gui-inspect", *self.mods_args(), *cssmgr.table_extras(self.mods, other.item_id),
                                    *[str(u) for u in other.utocs]], tables=cssmgr.tables_for(self.mods)[1] or "")
                    r = (cssmgr.first(msgs, "inspect") or {}).get("data") or {}
                    s2 = next((s for s in r.get("sources") or [] if s.get("id") == tgt.get("id")), None)
                    t2 = next((t for t in (s2 or {}).get("targets") or [] if t.get("id") == src.get("id")), None)
                    if s2 and t2:
                        name2 = f"{other.name} ({src.get('label', '').replace(' (', ' - ').replace(')', '')})"
                        out2 = self._port(eng, other, s2, t2, name2, opts["icons"], "", say)
                        made.append((other, im.install_local_folder(iid, out2, name2)))
                    else:
                        say(f"{other.name} can't go into {src.get('label')}")
            if opts["move"] or opts["swap_back"]:
                order = [i.id for i in im.content(iid)]
                for old, new in made:
                    order = [x for x in order if x != new.id]
                    at = order.index(old.item_id) if old.item_id in order else 0
                    order.insert(at, new.id)
                    if old.enabled:
                        im.set_enabled(old.item_id, False)
                im.set_order(iid, order)
            else:
                order = [i.id for i in im.content(iid)]
                for old, new in made:                       # skins load above the racer-table mods
                    order = [x for x in order if x != new.id]
                    order.insert(order.index(old.item_id) if old.item_id in order else 0, new.id)
                im.set_order(iid, order)
            return made

        def done(made):
            names = ", ".join(n.title for _o, n in made)
            self.app.toast(f"Swapped - {names}")
            self.fx_swap(tgt)
            self.reload_mods()

        self.app.run_bg(work, done, status=f"Swapping {src.get('label')} → {tgt.get('label')}…")

    def fx_swap(self, tgt: dict) -> None:
        if still() or fx.swap == "none":
            return
        chip = next((c for c in getattr(self, "chip_widgets", []) if getattr(c, "selected", False)), None)
        tile = next((t for t in getattr(self, "slot_widgets", []) if t.target.get("id") == tgt.get("id")), None)
        if chip is None or tile is None:
            return
        try:
            a = QPointF(chip.mapTo(self, chip.rect().center()))
            b = QPointF(tile.mapTo(self, tile.rect().center()))
        except RuntimeError:
            return
        tile.landed()
        SwapFx(self, a, b)

    # ================================================================== #
    # CSS order
    # ================================================================== #
    def _build_css(self) -> QWidget:
        page = QWidget()
        L = QVBoxLayout(page)
        L.setContentsMargins(0, look().px(8), 0, 0)
        s = self.core.settings
        save = Button("Save to the game", kind="brand", icon="save")
        save.clicked.connect(self.save_css)
        self.reset_btn = OutlineButton("Reset to default", icon="restart_alt")
        self.reset_btn.clicked.connect(self.reset_css)
        self.cols_box = Choice(page, list(LAYOUTS), next((k for k, v in LAYOUTS.items() if v == s.css_cols),
                                                         "Full view (15)"), width=170)
        self.cols_box.changed.connect(lambda _t: self.set_cols())
        self.search = SearchEdit("Find a character", icon="search")
        self.search.textChanged.connect(lambda t: self.grid.set_query(t))
        L.addLayout(hbox(save, self.reset_btn, None, self.search, label("Layout"), self.cols_box))
        self.portrait_box = Choice(page, list(cssmgr.PORTRAITS),
                                   next((k for k, v in cssmgr.PORTRAITS.items() if v == s.css_portraits),
                                        next(iter(cssmgr.PORTRAITS))), width=300)
        self.portrait_box.changed.connect(lambda _t: self.set_portraits())
        again = OutlineButton("Reload pictures", icon="refresh")
        again.clicked.connect(self.reload_mods)
        self.portrait_lbl = label("", "muted", wrap=True)
        L.addLayout(hbox(label("Portraits of your enabled mods"), self.portrait_box, again, None))
        L.addWidget(self.portrait_lbl)
        self.css_status = label("Click a character, then drag it or move it with the arrow keys.", "muted",
                                wrap=True)
        L.addWidget(self.css_status)
        row = hbox()
        sc = Scroll(spacing=6)
        self.grid = CssGrid()
        self.grid.cols = s.css_cols if s.css_cols in (15, 9, 8) else 15
        self.grid.orderChanged.connect(self.grid_moved)
        self.grid.selectedChanged.connect(self.css_selected)
        sc.lay.addWidget(self.grid)
        sc.lay.addStretch(1)
        row.addWidget(sc, 5)
        # the side panel scrolls on its own, so its cards never get squeezed into each other; every button
        # fills the panel's width, one row each, with short labels that fit
        side = Scroll(spacing=look().px(10))
        side.setFixedWidth(look().px(330))
        sl = side.lay
        sl.setContentsMargins(0, 0, look().px(6), 0)

        def panel(title: str) -> Card:
            c = Card(padding=12)
            c.lay.setSpacing(look().px(8))
            c.lay.addWidget(label(f"<b>{title}</b>", wrap=True))
            sl.addWidget(c)
            return c

        def wide(cls, text: str, icon: str, fn, **kw):
            b = cls(text, icon=icon, expand=True, **kw)
            b.setMinimumWidth(0)
            b.clicked.connect(lambda *_a: fn())
            return b

        card = panel("Selected")
        self.sel_lbl = label("-", "muted", wrap=True)
        card.lay.addWidget(self.sel_lbl)
        self.rename_box = SearchEdit("Your own label", icon="edit")
        self.rename_box.returnPressed.connect(self.rename_selected)
        card.lay.addWidget(self.rename_box)
        card.lay.addWidget(wide(OutlineButton, "Rename", "edit", self.rename_selected))
        card.lay.addLayout(hbox(wide(OutlineButton, "To start", "vertical_align_top", lambda: self.move_selected("top")),
                                wide(OutlineButton, "To end", "vertical_align_bottom",
                                     lambda: self.move_selected("end"))))
        self.popup_btn = wide(OutlineButton, "Pop-up / grid", "layers", self.toggle_popup)
        card.lay.addWidget(self.popup_btn)

        card = panel("Quick arrangements")
        for text, ic, fn in (("AI after their character", "sort", self.arr_ai_after),
                             ("All AI to the end", "vertical_align_bottom", self.arr_ai_end),
                             ("AI colour 3 to the end", "vertical_align_bottom", self.arr_c3_end)):
            card.lay.addWidget(wide(OutlineButton, text, ic, fn))
        self.pin_eva = Switch(checked=s.css_pin_eva)
        self.pin_eva.clicked.connect(lambda *_: self._save_switch("css_pin_eva", self.pin_eva, lambda: None))
        eva = hbox(label("Keep Rei & Asuka in the last two slots (try this if they show as locked)", "muted",
                         wrap=True), self.pin_eva)
        eva.setStretch(0, 1)
        card.lay.addLayout(eva)

        card = panel("Edit as text")
        card.lay.addWidget(label("One per line, top = first. Anything after ; is just a label.", "muted", wrap=True))
        self.txt = QPlainTextEdit()
        self.txt.setMinimumHeight(look().px(180))
        card.lay.addWidget(self.txt)
        card.lay.addLayout(hbox(wide(OutlineButton, "Copy order in", "content_copy", self.to_text),
                                wide(Button, "Apply", "check", self.from_text, kind="neutral")))
        sl.addStretch(1)
        row.addWidget(side, 0)
        L.addLayout(row, 1)
        return page

    # ---- data -------------------------------------------------------------------------------------- #
    def load_css(self) -> None:
        inst = self.inst
        if not inst or not inst.css_html:
            self.css_status.setText("The CSS grid needs Crossworld Skin & CSS Manager's data (see above).")
            return

        def work():
            return cssmgr.load_css_data(inst)

        def done(data: cssmgr.CssData):
            self.data = data
            s = self.core.settings
            keys = data.keys
            order = [k for k in s.css_order if k in keys]
            self.order = order + [k for k in keys if k not in order]
            self.hidden = set(s.css_hidden) if s.css_hidden_set else set(data.default_hidden())
            if not data.popup:              # this data has no pop-up switches: everyone is on the grid
                self.hidden = set()
            self.popup_btn.setVisible(bool(data.popup))
            self.names = {r["key"]: s.css_labels.get(r["key"]) or r["name"] for r in data.roster}
            self.info = data.by_key()
            pix = {}
            for r in data.roster:
                k = r["key"]
                url = data.icons.get(k) or (data.icons.get(r.get("base")) if r.get("base") else None)
                pix[k] = pix_from(cssmgr.data_url_bytes(url))
            self.grid.set_data(self.visible(), self.names, self.info, pix)
            self.css_mod_icons()
            self.to_text()
            self.css_status.setText(f"{len(self.visible())} on the grid · {len(self.order)} racers. "
                                    "Drag icons to move them; arrow keys move the selected one.")

        self.app.run_bg(work, done, status="Reading the CSS data…",
                        on_error=lambda e: self.css_status.setText(str(e)))

    def visible(self) -> list[str]:
        out = []
        for k in self.order:
            r = self.info.get(k, {})
            if k in self.hidden or r.get("bundled") or r.get("unreleased"):
                continue
            out.append(k)
        return out

    def css_mod_icons(self) -> None:
        """Your enabled mods' portraits on the racers they replace (Settings: which picture, or none)."""
        if not hasattr(self, "grid"):
            return
        mode = self.core.settings.css_portraits
        shown = {}
        n_pic = 0
        for rid, e in getattr(self, "portraits", {}).items():
            src = cssmgr.portrait_source(mode, e["icon"] is not None, e["preview"] is not None)
            pm = e["icon"] if src == "icon" else e["preview"] if src == "preview" else None
            n_pic += pm is not None
            shown[rid] = (pm, e["name"])
        self.grid.set_mods(shown)
        note = getattr(self, "portrait_note", "")
        if shown:
            note = (f"{len(shown)} racer(s) replaced by your enabled mods" +
                    (f" - {n_pic} showing the mod's picture." if mode != "game" else " (default pictures shown)."))
        self.portrait_lbl.setText(note or "None of your enabled mods replaces a racer.")

    def set_portraits(self) -> None:
        self.core.settings.css_portraits = cssmgr.PORTRAITS.get(self.portrait_box.value(), "auto")
        self.core.save_settings()
        self.css_mod_icons()

    def remember(self) -> None:
        s = self.core.settings
        s.css_order = list(self.order)
        s.css_hidden = sorted(self.hidden)
        s.css_hidden_set = True
        self.core.save_settings()

    # ---- editing ------------------------------------------------------------------------------------ #
    def grid_moved(self, vis: list[str]) -> None:
        """The grid shows only on-grid racers: put the moved one next to its new neighbour in the full order."""
        sel = self.grid.selected
        if sel in vis:
            i = vis.index(sel)
            after = i == len(vis) - 1
            target = vis[i - 1] if after else vis[i + 1]
            self.order = place_relative(self.order, sel, target, after)
        self.remember()
        self.css_selected(sel)
        self.to_text()

    def css_selected(self, k: str) -> None:
        if not k or not self.data:
            self.sel_lbl.setText("-")
            return
        vis = self.visible()
        r = self.info.get(k, {})
        bits = [f"slot {vis.index(k) + 1} of {len(vis)}" if k in vis else "not on the grid"]
        if r.get("locked"):
            bits.append("locked: shown at the end in game until you unlock it")
        m = self.mod_icons.get(k)
        if m:
            bits.append(f"your mod: {m[1]}")
        self.sel_lbl.setText(f"<b>{self.names.get(k, k)}</b> · " + " · ".join(bits))
        self.rename_box.setText(self.names.get(k, k))

    def refresh_grid(self) -> None:
        self.grid.set_keys(self.visible())
        self.remember()
        self.to_text()

    def move_selected(self, where: str) -> None:
        k = self.grid.selected
        if not k:
            self.css_status.setText("Click a character first.")
            return
        rest = [x for x in self.order if x != k]
        self.order = [k] + rest if where == "top" else rest + [k]
        self.refresh_grid()
        self.grid.land(k)

    def toggle_popup(self) -> None:
        k = self.grid.selected
        if not k or self.info.get(k, {}).get("kind") != "ai":
            self.css_status.setText("Only AI racers can go into a pop-up.")
            return
        self.hidden.symmetric_difference_update({k})
        self.refresh_grid()

    def rename_selected(self) -> None:
        k = self.grid.selected
        if not k or not self.data:
            return
        v = self.rename_box.text().strip()
        base = self.info.get(k, {}).get("name", k)
        labels = dict(self.core.settings.css_labels)
        if v and v != base:
            labels[k] = v
        else:
            labels.pop(k, None)
        self.core.settings.css_labels = labels
        self.core.save_settings()
        self.names[k] = labels.get(k, base)
        self.grid.update()
        self.to_text()

    def arr_ai_after(self) -> None:
        if self.data:
            self.order = cssmgr.ai_after_character(self.order, self.info)
            self.refresh_grid()

    def arr_ai_end(self) -> None:
        if self.data:
            self.order = cssmgr.ai_to_end(self.order, self.info)
            self.refresh_grid()

    def arr_c3_end(self) -> None:
        if self.data:
            self.order = cssmgr.color3_to_end(self.order)
            self.refresh_grid()

    def reset_css(self) -> None:
        if not self.data:
            return
        if not getattr(self, "_reset_armed", False):
            self._reset_armed = True
            self.reset_btn.setText("Click again to reset")
            QTimer.singleShot(4000, self._disarm_reset)
            return
        self._disarm_reset()
        self.order = list(self.data.keys)
        self.hidden = set(self.data.default_hidden()) if self.data.popup else set()
        self.refresh_grid()
        self.css_status.setText("Back to the default order. Press “Save to the game” to use it.")

    def _disarm_reset(self) -> None:
        self._reset_armed = False
        try:
            self.reset_btn.setText("Reset to default")
        except RuntimeError:
            pass

    def set_cols(self) -> None:
        cols = LAYOUTS.get(self.cols_box.value(), 15)
        self.core.settings.css_cols = cols
        self.core.save_settings()
        self.grid.set_cols(cols)

    def to_text(self) -> None:
        if self.data:
            self.txt.setPlainText(cssmgr.order_to_text(self.order, self.names))

    def from_text(self) -> None:
        if not self.data:
            return
        new, bad = cssmgr.order_from_text(self.txt.toPlainText(), self.order, self.names)
        if bad:
            self.css_status.setText("Not recognised: " + ", ".join(bad[:5]) + ("…" if len(bad) > 5 else ""))
            return
        self.order = new
        self.refresh_grid()
        self.css_status.setText("Order applied from the text.")

    # ---- save ------------------------------------------------------------------------------------- #
    def save_css(self) -> None:
        data, eng, iid = self.data, self.engine(), self.instance_id()
        if not data or eng is None or not iid:
            return
        mods = cssmgr.instance_mods(self.core, iid)
        csse = [m for m in mods if m.enabled and m.table_kind == "csse"]
        kind, _tables = cssmgr.tables_for(mods)
        if not csse:
            self.app.toast("Turn on True CSSE in this instance first", "warn")
            self.css_status.setText("The CSS order changes True CSSE's racer order, so True CSSE must be on.")
            return
        if kind == "separate":
            self.css_status.setText("Separate, Ai Skins! is above True CSSE: a custom order would replace its racer "
                                    "table and your AI skins would lose their names and animations. Use the "
                                    "“Separate AI Skins + CSSE Icons” mod (made by Crossworld Skin & CSS Manager).")
            return
        order, hidden, names = list(self.order), set(self.hidden), dict(self.names)
        pin = self.pin_eva.isChecked()
        im = self.core.instances
        labels = dict(self.core.settings.css_labels)

        def work():
            if data.hashes:                     # the data must match the True CSSE in use
                msgs = eng.run(["gui-css-tables", *self.mods_args()], tables=str(csse[0].utocs[0]))
                d = cssmgr.first(msgs, "done")
                if not d:
                    raise cssmgr.CssError("Couldn't check your True CSSE: " + cssmgr.error_of(msgs))
                if list(d.get("hashes") or []) != data.hashes:
                    raise cssmgr.CssError("Your True CSSE is a different version from the one this CSS data was made "
                                          "for. Saving stopped so it can't break your characters - update "
                                          "Crossworld Skin & CSS Manager.")
            files = cssmgr.build_css(data, order, hidden, pin)
            final = order if not pin else [k for k in order if k not in cssmgr.EVA] + list(cssmgr.EVA)
            tmp = cssmgr.temp_dir("bm2_css_")
            folder = cssmgr.write_css_mod(tmp, files, cssmgr.mod_ini_text(final, labels, hidden, names))
            if kind == "combo":                # move the order onto the combined racer table
                fixed = tmp / "fixed" / f"{cssmgr.CSS_FILE}.utoc"
                fixed.parent.mkdir()
                msgs = eng.run(["gui-css-retarget", *self.mods_args(), *cssmgr.table_extras(mods),
                                "--custom", str(folder / f"{cssmgr.CSS_FILE}.utoc"), "--out", str(fixed)])
                if cssmgr.first(msgs, "error"):
                    raise cssmgr.CssError(cssmgr.error_of(msgs))
                for ext in ("utoc", "ucas"):
                    (folder / f"{cssmgr.CSS_FILE}.{ext}").write_bytes(fixed.with_suffix("." + ext).read_bytes())
            old = [i for i in im.content(iid) if i.title == cssmgr.CUSTOM_CSS]
            for i in old:
                im.remove_content(i.id)
            item = im.install_local_folder(iid, folder, cssmgr.CUSTOM_CSS)
            if not item.enabled:
                im.set_enabled(item.id, True)
            im.move([item.id], "top")
            return item

        def done(_item):
            self.app.toast("Custom CSS saved - it's at the top of the instance")
            self.css_status.setText("Saved. Play (or apply the instance) to see it in game.")

        self.app.run_bg(work, done, status="Building your character select order…")

    # ================================================================== #
    # Animations
    # ================================================================== #
    def _build_anims(self) -> QWidget:
        sc = Scroll(spacing=8)
        L = sc.lay
        s = self.core.settings
        card = Card(padding=14)
        card.lay.addWidget(label("How the tiles move in the Character Swapper and the CSS grid. Reduce motion "
                                 "(Settings) turns them all off.", "muted", wrap=True))

        def key_for(d: dict, v):
            return next((k for k, x in d.items() if x == v), next(iter(d)))

        self.an = {}
        for key, title, d in (("css_hover", "Hovering a tile", HOVERS), ("css_drag", "Tile you're dragging", DRAGS),
                              ("css_reorder", "Tiles making room", REORDERS), ("css_drop", "Landing / dropping", DROPS),
                              ("css_swap_fx", "After a swap", SWAPS), ("css_entrance", "Tiles appearing", ENTRANCES),
                              ("css_anim_speed", "Speed", SPEEDS)):
            ch = Choice(card, list(d), key_for(d, getattr(s, key)), width=240)
            ch.changed.connect(lambda _t: self.save_anims())
            self.an[key] = (ch, d)
            card.lay.addLayout(hbox(label(title), None, ch))
        self.an_pulse = Switch(checked=s.css_select_pulse)
        self.an_pulse.clicked.connect(lambda *_: self.save_anims())
        card.lay.addLayout(hbox(label("The selected tile's ring breathes"), None, self.an_pulse))
        L.addWidget(card)
        prev = Card(padding=14)
        prev.lay.addWidget(label("<b>Try it</b> - drag the tiles", "muted"))
        self.preview_grid = CssGrid()
        self.preview_grid.cols = 8
        names = {f"p{i}": n for i, n in enumerate(("Sonic", "Tails", "Knuckles", "Amy", "Shadow", "Rouge",
                                                    "Silver", "Blaze", "Big", "Cream", "Vector", "Espio",
                                                    "Charmy", "Jet", "Wave", "Storm"))}
        info = {k: {"kind": "ai" if i % 5 == 4 else "main", "color": "red"} for i, k in enumerate(names)}
        self.preview_grid.set_data(list(names), names, info, {})
        prev.lay.addWidget(self.preview_grid)
        replay = OutlineButton("Replay entrance", icon="replay")
        replay.clicked.connect(lambda: self.preview_grid.set_data(list(names), names, info, {}))
        shuffle = OutlineButton("Shuffle", icon="swap_vert")
        shuffle.clicked.connect(lambda: self.preview_grid.set_keys(random.sample(self.preview_grid.keys,
                                                                                 len(self.preview_grid.keys))))
        prev.lay.addLayout(hbox(replay, shuffle, None))
        L.addWidget(prev)
        L.addStretch(1)
        return sc

    def save_anims(self) -> None:
        s = self.core.settings
        for key, (ch, d) in self.an.items():
            setattr(s, key, d.get(ch.value(), getattr(s, key)))
        s.css_select_pulse = self.an_pulse.isChecked()
        self.core.save_settings()
        configure(s)


def available() -> bool:
    return bool(games.active().ue_project)


__all__ = ["CssPage", "CssGrid", "configure", "fx", "spring_step", "glide_step", "insertion_index", "place_relative",
           "available"]
