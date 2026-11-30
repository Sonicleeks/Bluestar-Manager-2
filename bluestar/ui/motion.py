"""Purposeful motion for the mod manager.

The ideas come from GetStream's "purposeful-ios-animations" (SwiftUI). That repo
ships no licence, so none of its code is copied: every effect below is written
from scratch for Qt and only follows the *purpose* each example demonstrates:

  DurationSets            -> DUR: immediate / fast / slow / intentional timings
  EaseOut / EaseInOut     -> ease_out, ease_in_out, ease_out_back
  interpolatingSpring     -> spring(): an under-damped spring curve
  DisapprovingShake       -> shake(): "that didn't work" (bad game folder, empty name)
  AnimatedPlaceHolder     -> Skeleton: shimmering placeholder rows while GameBanana loads
  SpotifyNowPlaying       -> ActivityBars: little equaliser while downloads run
  TypingIndicatorsInChat  -> TypingDots: "something is happening" next to loading text
  HamburgerToClose        -> MorphMenuIcon painting for the rail's collapse button
  StepsCountingAnimation  -> count_to(): numbers count up instead of jumping
  CascadingTextAnimation  -> cascade(): cards fade in one after another
  TapThisButton           -> pulse(): a few expanding rings to invite a click
  ConfettiEffect          -> celebrate(): short confetti burst after a big install
  ReduceMotion            -> Settings.reduce_motion turns movement into simple fades/instant changes
  "Bad animation" examples -> nothing loops forever unasked, attention cues stop after a few repeats.
"""
from __future__ import annotations

import math
import random
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QAbstractAnimation, QObject, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

from .look import look

# --------------------------------------------------------------------------- #
# timing
# --------------------------------------------------------------------------- #
DUR = {"immediate": 100, "fast": 300, "slow": 400, "intentional": 600}

_reduce = False


# --------------------------------------------------------------------------- #
# frame rate: every frame-by-frame effect (backgrounds, beams, shimmer, spotlights, icon animations,
# the boot screen...) ticks on a precise timer at this rate. Settings -> Motion & effects -> Frame rate.
# (Qt's own animations - page slides, tweens - already run on Qt's ~60 fps animation clock.)
# --------------------------------------------------------------------------- #
FPS = 60
FPS_CHOICES = {"30 fps": 30, "60 fps (smooth)": 60, "90 fps": 90, "120 fps": 120, "144 fps": 144}
_frame_timers = None        # weakref.WeakSet of the frame timers, made on first use


def set_fps(fps: int) -> None:
    """Change the frame rate of every running frame timer too."""
    global FPS
    FPS = max(10, min(240, int(fps or 60)))
    for t in list(_timers()):
        try:
            t.setInterval(frame_ms())
        except RuntimeError:
            pass


def frame_ms() -> int:
    return max(4, int(round(1000 / FPS)))


def _timers():
    global _frame_timers
    if _frame_timers is None:
        import weakref

        _frame_timers = weakref.WeakSet()
    return _frame_timers


def frame_timer(parent, slot=None, start: bool = False) -> QTimer:
    """A QTimer that fires once per frame at the chosen frame rate, precisely (Qt's default timers can drift
    by 5%, which shows up as uneven motion at 60 fps)."""
    t = QTimer(parent)
    t.setTimerType(Qt.PreciseTimer)
    t.setInterval(frame_ms())
    if slot is not None:
        t.timeout.connect(slot)
    _timers().add(t)
    if start:
        t.start()
    return t


def set_reduce_motion(on: bool) -> None:
    global _reduce
    _reduce = bool(on)


def reduced() -> bool:
    return _reduce


# --------------------------------------------------------------------------- #
# easing curves (progress 0..1 -> value, may overshoot 1 for springs/back)
# --------------------------------------------------------------------------- #
def linear(p: float) -> float:
    return p


def ease_out(p: float) -> float:
    return 1 - (1 - p) ** 3


def ease_in(p: float) -> float:
    return p ** 3


def ease_in_out(p: float) -> float:
    return 4 * p ** 3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2


def ease_out_back(p: float, s: float = 1.70158) -> float:
    q = p - 1
    return 1 + (s + 1) * q ** 3 + s * q ** 2


def spring(damping: float = 0.45, bounces: float = 2.5) -> Callable[[float], float]:
    """An under-damped spring that settles at 1 when p reaches 1.

    `damping` is the damping fraction (lower = bouncier), `bounces` roughly how
    many oscillations fit in the animation."""
    damping = max(0.05, min(0.95, damping))
    wd = 2 * math.pi * bounces
    w = wd / math.sqrt(1 - damping ** 2)
    zw = damping * w

    def f(p: float) -> float:
        if p >= 1:
            return 1.0
        return 1 - math.exp(-zw * p) * (math.cos(wd * p) + zw / wd * math.sin(wd * p))

    return f


# --------------------------------------------------------------------------- #
# the one primitive everything uses
# --------------------------------------------------------------------------- #
def _keep(owner, anim) -> None:
    lst = owner.__dict__.setdefault("_motion_anims", [])
    lst[:] = [a for a in lst if _running(a)]
    lst.append(anim)


def _running(anim) -> bool:
    try:
        return anim.state() == QAbstractAnimation.State.Running
    except (RuntimeError, AttributeError):
        return False


def tween(owner: QWidget, ms: int, step: Callable[[float], None], ease: Callable[[float], float] = ease_out,
          done: Optional[Callable[[], None]] = None, delay: int = 0, loops: int = 1):
    """Run `step(ease(progress))` for `ms` milliseconds on the GUI thread. loops=-1 repeats until stopped."""
    anim = QVariantAnimation(owner)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setDuration(max(1, int(ms)))
    anim.setLoopCount(loops)

    def on_value(v):
        try:
            step(ease(float(v)))
        except RuntimeError:  # widget already deleted
            anim.stop()

    anim.valueChanged.connect(on_value)
    if done:
        anim.finished.connect(done)
    _keep(owner, anim)
    if delay > 0:
        QTimer.singleShot(int(delay), anim.start)
    else:
        anim.start()
    return anim


# --------------------------------------------------------------------------- #
# feedback
# --------------------------------------------------------------------------- #
def shake(widget: QWidget, amplitude: int = 10, ms: int = 420) -> None:
    """Disapproving shake: a quick decaying side-to-side wobble ("that wasn't right")."""
    if widget is None:
        return
    if _reduce:
        flash(widget, "red")
        return
    if getattr(widget, "_shaking", False):
        return
    widget._shaking = True
    origin = widget.pos()
    amp = look().px(amplitude)

    def step(p):
        dx = amp * math.exp(-4 * p) * math.sin(p * math.pi * 8)
        widget.move(origin + QPoint(int(dx), 0))

    def end():
        try:
            widget.move(origin)
            widget._shaking = False
        except RuntimeError:
            pass

    tween(widget, ms, step, linear, end)


def flash(widget: QWidget, color_key: str = "red", ms: int = 600) -> None:
    """Reduced-motion stand-in for shake: a brief coloured outline that fades away."""
    overlay = _Outline(widget, look().color(color_key))
    tween(overlay, ms, lambda p: overlay.set_alpha(1 - p), linear, overlay.deleteLater)


class _Outline(QWidget):
    def __init__(self, target: QWidget, color: QColor):
        super().__init__(target)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.color = color
        self.alpha = 1.0
        self.setGeometry(target.rect())
        self.show()
        self.raise_()

    def set_alpha(self, a: float) -> None:
        self.alpha = max(0.0, a)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.color)
        c.setAlphaF(self.alpha)
        p.setPen(QPen(c, look().px(2)))
        r = look().px(8)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), r, r)
        p.end()


def feel_tween(owner: QWidget, step: Callable[[float], None], done: Optional[Callable[[], None]] = None,
               max_ms: int = 1600, delay: int = 0):
    """Run `step(p)` on the app-wide feel spring (Settings -> Motion & effects -> Feel).

    p goes 0 -> 1 and may overshoot past 1 on bouncy feels; "instant" (or Reduce motion) jumps straight to 1."""
    from .physics import feel

    if _reduce or feel.instant:
        step(1.0)
        if done:
            done()
        return None
    ease, ms = feel.curve(max_ms)
    return tween(owner, ms, step, ease, done, delay=delay)


def count_to(lbl: QLabel, end: int, fmt: Callable[[int], str] = str, ms: int = DUR["intentional"]) -> None:
    """Staging: count a number up/down so the change is noticed instead of jumping."""
    from . import magic

    if magic.fx.ticker and not _reduce:
        magic.ticker(lbl, end, lambda v: fmt(int(round(v))))
        return
    start = int(getattr(lbl, "_count_value", 0) or 0)
    lbl._count_value = end
    if _reduce or start == end:
        lbl.setText(fmt(end))
        return
    tween(lbl, ms, lambda p: lbl.setText(fmt(round(start + (end - start) * p))), ease_out,
          lambda: lbl.setText(fmt(end)))


# --------------------------------------------------------------------------- #
# entrances
# --------------------------------------------------------------------------- #
def fade_in(widget: QWidget, ms: int = DUR["fast"], delay: int = 0) -> None:
    if _reduce or widget is None:
        return
    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)

    def end():
        try:
            widget.setGraphicsEffect(None)  # effects cost repaint time; drop it once visible
        except RuntimeError:
            pass

    tween(widget, ms, eff.setOpacity, ease_out, end, delay=delay)


def cascade(widgets: Iterable[QWidget], stagger: int = 40, ms: int = DUR["fast"], limit: int = 24) -> None:
    """Overlapping action: similar items arrive one after another, not all at once.

    Uses the entrance chosen in Settings -> Motion & effects (Magic UI blur fade, slide up, pop...)."""
    if _reduce:
        return
    from . import magic

    stagger = magic.fx.stagger if stagger == 40 else stagger
    for i, w in enumerate(list(widgets)[:limit]):
        if magic.fx.entrance == "fade":
            fade_in(w, ms, delay=i * stagger)
        else:
            magic.entrance(w, delay=i * stagger)


# --------------------------------------------------------------------------- #
# attention
# --------------------------------------------------------------------------- #
class _Rings(QWidget):
    """Expanding rounded rings drawn around a target button (TapThisButton)."""

    def __init__(self, target: QWidget, color: QColor):
        host = target.window()
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.target, self.color, self.p = target, color, 0.0
        self.grow = look().px(18)
        tl = target.mapTo(host, QPoint(0, 0))
        self.setGeometry(tl.x() - self.grow, tl.y() - self.grow,
                         target.width() + 2 * self.grow, target.height() + 2 * self.grow)
        self.show()
        self.raise_()

    def set_p(self, p: float) -> None:
        self.p = p
        self.update()

    def paintEvent(self, _e) -> None:
        if not self.target.isVisible():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        tw, th = self.target.width(), self.target.height()
        for lag, strength in ((0.0, 0.55), (0.25, 0.3)):
            q = max(0.0, min(1.0, (self.p - lag) / (1 - lag)))
            if q <= 0:
                continue
            g = self.grow * ease_out(q)
            c = QColor(self.color)
            c.setAlphaF(strength * (1 - q))
            painter.setPen(QPen(c, look().px(2)))
            painter.setBrush(Qt.NoBrush)
            r = QRectF(self.grow - g, self.grow - g, tw + 2 * g, th + 2 * g)
            rad = min(r.height() / 2, look().px(8) + g)
            painter.drawRoundedRect(r, rad, rad)
        painter.end()


def pulse(target: QWidget, times: int = 3, color_key: str = "brand") -> None:
    """Invitation to act: a few gentle rings around a button, then it stops (never hijacks attention)."""
    if target is None or _reduce or not target.isVisible():
        if target is not None and _reduce:
            flash(target, color_key, 900)
        return
    old = getattr(target, "_pulse_rings", None)
    if old is not None:
        try:
            old.deleteLater()
        except RuntimeError:
            pass
    rings = _Rings(target, look().color(color_key))
    target._pulse_rings = rings
    tween(rings, 1400, rings.set_p, linear, rings.deleteLater, loops=times)


# --------------------------------------------------------------------------- #
# activity
# --------------------------------------------------------------------------- #
class ActivityBars(QWidget):
    """A small equaliser (SpotifyNowPlaying): bars bob with different easings while work runs."""

    EASES = (ease_in_out, ease_out, ease_in, ease_out, ease_in_out)

    def __init__(self, parent: Optional[QWidget] = None, bars: int = 4):
        super().__init__(parent)
        self.n = bars
        self.levels = [0.3] * bars
        self.targets = [random.uniform(0.35, 1.0) for _ in range(bars)]
        self.starts = list(self.levels)
        self._anim = None
        self.setVisible(False)
        look().register(self)

    def restyle(self, lk) -> None:
        self.setFixedSize(lk.px(4 * self.n + 3 * (self.n - 1)), lk.px(16))
        self.update()

    def start(self) -> None:
        self.setVisible(True)
        if self._anim is not None or _reduce:
            return
        self._anim = tween(self, 520, self._step, linear, loops=-1)
        self._anim.currentLoopChanged.connect(lambda _n: self._retarget())

    def stop(self) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        self.setVisible(False)

    def _retarget(self) -> None:
        self.starts = list(self.levels)
        self.targets = [random.uniform(0.2, 1.0) for _ in range(self.n)]

    def _step(self, p: float) -> None:
        for i in range(self.n):
            e = self.EASES[i % len(self.EASES)](p)
            self.levels[i] = self.starts[i] + (self.targets[i] - self.starts[i]) * e
        self.update()

    def paintEvent(self, _e) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        lk = look()
        w, gap, h = lk.px(4), lk.px(3), self.height()
        top, base = lk.color("brand"), lk.color("brand")
        base.setAlphaF(0.55)
        for i, lv in enumerate(self.levels):
            bh = max(lk.px(3), h * (lv if not _reduce else 0.6))
            r = QRectF(i * (w + gap), h - bh, w, bh)
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, top)
            g.setColorAt(1, base)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(g))
            painter.drawRoundedRect(r, w / 2, w / 2)
        painter.end()


class TypingDots(QWidget):
    """Three dots that breathe in turn - 'still working on it'."""

    def __init__(self, parent: Optional[QWidget] = None, color_key: str = "muted"):
        super().__init__(parent)
        self.color_key, self.p = color_key, 0.0
        if not _reduce:
            tween(self, 1200, self._set, linear, loops=-1)
        look().register(self)

    def restyle(self, lk) -> None:
        self.setFixedSize(lk.px(26), lk.px(10))

    def _set(self, p: float) -> None:
        self.p = p
        self.update()

    def paintEvent(self, _e) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        lk = look()
        d = lk.px(6)
        for i in range(3):
            phase = (self.p - i * 0.18) % 1.0
            k = 0.5 - 0.5 * math.cos(phase * 2 * math.pi)  # 0..1..0
            s = d * (0.45 + 0.55 * k)
            c = lk.color(self.color_key)
            c.setAlphaF(0.25 + 0.75 * k)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(c))
            cx, cy = i * (d + lk.px(3)) + d / 2, self.height() / 2
            painter.drawEllipse(QPointF(cx, cy), s / 2, s / 2)
        painter.end()


class Skeleton(QWidget):
    """Shimmering placeholder (AnimatedPlaceHolder) shown while results load.

    kind='rows' looks like search results, kind='cards' like the home grids."""

    def __init__(self, parent: Optional[QWidget] = None, kind: str = "rows", count: int = 6):
        super().__init__(parent)
        self.kind, self.count, self.p = kind, count, 0.0
        if not _reduce:
            tween(self, 1600, self._set, ease_in_out, loops=-1)
        look().register(self)

    def restyle(self, lk) -> None:
        self.setMinimumHeight(lk.px(84 * self.count + 10) if self.kind == "rows" else lk.px(150))
        self.update()

    def _set(self, p: float) -> None:
        self.p = p
        self.update()

    def _shapes(self) -> list[QRectF]:
        lk = look()
        W = self.width()
        out = []
        if self.kind == "rows":
            rh, gap = lk.px(76), lk.px(8)
            for i in range(self.count):
                y = i * (rh + gap)
                out.append(QRectF(0, y, W, rh))
        else:
            cw = lk.px(250)
            cols = max(1, W // (cw + lk.px(12)))
            w = (W - (cols - 1) * lk.px(12)) / cols
            for c in range(cols):
                out.append(QRectF(c * (w + lk.px(12)), 0, w, lk.px(140)))
        return out

    def paintEvent(self, _e) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        lk = look()
        base = lk.color("raised")
        bar = lk.color("muted")
        bar.setAlphaF(0.18)
        shine = lk.color("contrast")
        shine.setAlphaF(0.10)
        W = max(1, self.width())
        x = -W * 0.3 + self.p * W * 1.6  # sweep left -> right
        sweep = QLinearGradient(x - W * 0.25, 0, x + W * 0.25, 0)
        sweep.setColorAt(0, QColor(0, 0, 0, 0))
        sweep.setColorAt(0.5, shine)
        sweep.setColorAt(1, QColor(0, 0, 0, 0))
        rad = lk.px(10)
        for r in self._shapes():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(base))
            painter.drawRoundedRect(r, rad, rad)
            pad = lk.px(12)
            if self.kind == "rows":
                thumb = QRectF(r.x() + pad, r.y() + pad, r.height() - 2 * pad, r.height() - 2 * pad)
                lines = [(0.45, 0.24), (0.7, 0.5), (0.3, 0.74)]
                tx = thumb.right() + pad
            else:
                thumb = QRectF(r.x() + pad, r.y() + pad, r.width() - 2 * pad, r.height() * 0.5)
                lines = [(0.7, 0.72), (0.45, 0.86)]
                tx = r.x() + pad
            painter.setBrush(QBrush(bar))
            painter.drawRoundedRect(thumb, rad * 0.6, rad * 0.6)
            lh = lk.px(10)
            for frac, yy in lines:
                avail = r.right() - pad - tx
                painter.drawRoundedRect(QRectF(tx, r.y() + r.height() * yy - lh / 2, avail * frac, lh), lh / 2, lh / 2)
            if not _reduce:
                painter.setBrush(QBrush(sweep))
                painter.drawRoundedRect(r, rad, rad)
        painter.end()


# --------------------------------------------------------------------------- #
# state change: hamburger <-> close
# --------------------------------------------------------------------------- #
def paint_menu_morph(painter: QPainter, center: QPointF, size: float, t: float, color: QColor) -> None:
    """Three bars at t=0 (menu), an X at t=1 (close). Spring easing lets t overshoot for a little bounce."""
    cx, cy = center.x(), center.y()
    half_w, gap = size * 0.40, size * 0.27
    th = max(2.0, size * 0.11)

    def lerp(a: float, b: float) -> float:
        return a + (b - a) * t

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(color, th, Qt.SolidLine, Qt.RoundCap))
    for sign in (-1, 1):  # top bar pivots down into "\\", bottom bar up into "/"
        y = cy + sign * gap
        start = QPointF(lerp(cx - half_w, cx - gap), y)
        end = QPointF(lerp(cx + half_w, cx + gap), lerp(y, cy - sign * gap))
        painter.drawLine(start, end)
    mid = max(0.0, min(1.0, 1 - t))
    if mid > 0.01:  # middle bar shrinks toward the right and fades
        c = QColor(color)
        c.setAlphaF(c.alphaF() * mid)
        painter.setPen(QPen(c, th, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx + half_w - 2 * half_w * mid, cy), QPointF(cx + half_w, cy))
    painter.restore()


# --------------------------------------------------------------------------- #
# celebration
# --------------------------------------------------------------------------- #
class _Confetti(QWidget):
    SHAPES = ("rect", "oval", "squiggle", "strip")

    def __init__(self, host: QWidget, colors: list[QColor], count: int):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(host.rect())
        self.p = 0.0
        W, H = max(1, host.width()), max(1, host.height())
        s = look().px(1)
        rnd = random.Random()
        self.bits = []
        for _ in range(count):
            self.bits.append(dict(
                x=rnd.uniform(0.05, 0.95) * W, y0=rnd.uniform(-0.5, -0.05) * H, fall=rnd.uniform(0.75, 1.25) * H,
                drift=rnd.uniform(-60, 60) * s, sway=rnd.uniform(6, 22) * s, freq=rnd.uniform(1.5, 3.5),
                spin=rnd.uniform(-720, 720), size=rnd.uniform(6, 12) * s, shape=rnd.choice(self.SHAPES),
                color=rnd.choice(colors), flip=rnd.uniform(2, 6), delay=rnd.uniform(0, 0.25)))
        self.show()
        self.raise_()

    def set_p(self, p: float) -> None:
        self.p = p
        self.update()

    def paintEvent(self, _e) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        for b in self.bits:
            q = (self.p - b["delay"]) / (1 - b["delay"])
            if q <= 0:
                continue
            y = b["y0"] + b["fall"] * ease_in(q) * 0.55 + b["fall"] * q * 0.75
            x = b["x"] + b["drift"] * q + b["sway"] * math.sin(q * b["freq"] * 2 * math.pi)
            c = QColor(b["color"])
            c.setAlphaF(max(0.0, min(1.0, (1 - q) * 1.6)))
            painter.save()
            painter.translate(x, y)
            painter.rotate(b["spin"] * q)
            painter.scale(1.0, abs(math.cos(q * b["flip"] * math.pi)) * 0.8 + 0.2)  # tumbling
            sz = b["size"]
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(c))
            if b["shape"] == "rect":
                painter.drawRect(QRectF(-sz / 2, -sz / 2, sz, sz))
            elif b["shape"] == "oval":
                painter.drawEllipse(QRectF(-sz / 2, -sz / 3, sz, sz * 0.66))
            elif b["shape"] == "strip":
                painter.drawRoundedRect(QRectF(-sz * 0.8, -sz / 6, sz * 1.6, sz / 3), sz / 6, sz / 6)
            else:
                path = QPainterPath(QPointF(-sz, 0))
                path.cubicTo(-sz / 2, -sz / 2, 0, sz / 2, sz / 2, 0)
                path.cubicTo(sz * 0.75, -sz / 4, sz, sz / 4, sz, 0)
                painter.setPen(QPen(c, max(1.5, sz / 4), Qt.SolidLine, Qt.RoundCap))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)
            painter.restore()
        painter.end()


_celebrations = True


def set_celebrations(on: bool) -> None:
    global _celebrations
    _celebrations = bool(on)


def celebrate(host: QWidget, count: int = 110, ms: int = 2200) -> None:
    """A short confetti burst over the window after a big success. Skipped with reduce motion."""
    if _reduce or not _celebrations or host is None:
        return
    lk = look()
    colors = [lk.color(k) for k in ("brand", "green", "orange", "red")] + [QColor("#ffd23f"), QColor("#9b5cff"),
                                                                          QColor("#3ec5ff")]
    layer = _Confetti(host, colors, count)
    tween(layer, ms, layer.set_p, linear, layer.deleteLater)


# --------------------------------------------------------------------------- #
# smooth wheel scrolling
# --------------------------------------------------------------------------- #
SMOOTH_SCROLL = True     # Settings -> Motion & effects -> Smooth scrolling


def set_smooth_scroll(on: bool) -> None:
    global SMOOTH_SCROLL
    SMOOTH_SCROLL = bool(on)


class SmoothScroll(QObject):
    """Mouse-wheel scrolling that glides at the frame rate instead of jumping a few rows per notch.

    Install on any scroll area (QScrollArea, QListWidget, QTreeWidget...) with `smooth_scroll(area)`.
    Touchpads (which already send smooth pixel deltas) and Reduce motion keep Qt's normal behaviour."""

    STEP = 110          # px per wheel notch at 100% UI scale
    FOLLOW = 0.22       # share of the remaining distance covered per 60 fps frame

    def __init__(self, area):
        super().__init__(area)
        self.area = area
        self.bar = area.verticalScrollBar()
        self.target = None
        self._last = 0.0
        self.timer = frame_timer(self, self._tick)
        area.viewport().installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:
        from PySide6.QtCore import QEvent

        try:
            if ev.type() != QEvent.Wheel or _reduce or not SMOOTH_SCROLL or ev.modifiers() & Qt.ControlModifier:
                return False
            if not ev.pixelDelta().isNull():             # touchpad: already smooth
                self.target = None
                return False
            dy = ev.angleDelta().y()
            if not dy or self.bar.maximum() <= 0:
                return False
            from .look import look

            cur = self.target if self.target is not None else float(self.bar.value())
            self.target = max(float(self.bar.minimum()),
                              min(float(self.bar.maximum()), cur - dy / 120.0 * look().px(self.STEP)))
            if not self.timer.isActive():
                import time

                self._last = time.monotonic()
                self.timer.start()
            return True                                   # we scroll it ourselves
        except (RuntimeError, AttributeError):
            return False

    def _tick(self) -> None:
        import time

        try:
            if self.target is None:
                self.timer.stop()
                return
            now = time.monotonic()
            frames = max(0.25, min(4.0, (now - self._last) * 60))     # same glide at any frame rate
            self._last = now
            cur = float(self.bar.value())
            diff = self.target - cur
            k = 1 - (1 - self.FOLLOW) ** frames
            step = diff * k
            if abs(step) < 1.0:              # whole pixels only: always move at least one, so it can't stall
                step = math.copysign(min(1.0, abs(diff)), diff)
            nxt = cur + step
            if abs(self.target - nxt) <= 1.0:
                nxt, self.target = self.target, None
                self.timer.stop()
            self.bar.setValue(int(round(nxt)))
        except RuntimeError:
            self.timer.stop()


def smooth_scroll(area):
    """Turn on smooth wheel scrolling for a scroll area (once)."""
    if getattr(area, "_smooth_scroll", None) is None:
        area._smooth_scroll = SmoothScroll(area)
    return area._smooth_scroll
