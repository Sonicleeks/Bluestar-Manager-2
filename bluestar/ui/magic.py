"""Visual effects ported from Magic UI (https://github.com/magicuidesign/magicui, MIT, (c) Magic UI),
re-drawn with Qt painting. Each keeps the original's look and defaults:

  BorderBeam        border-beam.tsx          light travelling round a card's border (size 50, 6s, #ffaa40 -> #9c40ff)
  Shimmer           shimmer-button.tsx       a glint sliding across the main buttons (3s)
  Spotlight         magic-card.tsx           a gradient that follows the cursor over cards (size 200,
                                             #9E7AFF -> #FE8BBB border, spring stiffness 250 / damping 30)
  scramble()        hyper-text.tsx           letters scramble then settle (800ms, A-Z)
  typing()          typing-animation.tsx     text types itself in
  WordRotate        word-rotate.tsx          words swap with a fade + slide (2.5s)
  ticker()          number-ticker.tsx        numbers count on a spring (stiffness 100, damping 60)
  ripple / sparkle  ripple-button.tsx / cool-mode.tsx   click feedback: a ripple, or a burst of particles
  entrance()        blur-fade.tsx (+ slide, scale, pop)  how cards and rows appear (blur 6px, y 6px, 0.4s)
  Ambient           particles / meteors / retro-grid / dot-pattern / ripple / flickering-grid backgrounds
  CircularProgress  animated-circular-progress-bar.tsx
  Beam              animated-beam.tsx        a gradient pulse running along a curved path between two nodes
  CheckMark         animated-subscribe-button.tsx's success state, drawn as a stroke

Everything respects Settings -> Reduce motion, and every effect can be switched in Settings -> Motion & effects.
"""
from __future__ import annotations

import math
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QCursor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

from . import motion
from .look import look
from .physics import Spring, feel

BEAM_FROM, BEAM_TO = QColor("#ffaa40"), QColor("#9c40ff")
BEAM_COLORS = {"Magic UI (orange → purple)": "magic", "Theme accent": "accent", "Aurora (green → blue)": "aurora",
               "Fire (yellow → red)": "fire", "Ice (white → blue)": "ice", "Rainbow": "rainbow"}
_BEAM_PAIRS = {"magic": ("#ffaa40", "#9c40ff"), "aurora": ("#2fe6a6", "#5b8cff"), "fire": ("#ffd23f", "#ff3d3d"),
               "ice": ("#e8fbff", "#3fa9ff")}


def beam_color(f: float, t: float = 0.0) -> QColor:
    """The beams' colour at f (0 = tail, 1 = head) - Settings -> Beam colours. Rainbow cycles with time."""
    style = getattr(fx, "beam_colors", "magic")
    if style == "rainbow":
        return QColor.fromHsvF((0.75 * f + t * 0.25) % 1.0, 0.75, 1.0)
    if style == "accent":
        a = look().color("brand")
        b = a.lighter(150)
    else:
        a, b = (QColor(c) for c in _BEAM_PAIRS.get(style, _BEAM_PAIRS["magic"]))
    f = max(0.0, min(1.0, f))
    return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                  int(a.blue() + (b.blue() - a.blue()) * f))


def paint_path_glint(p: QPainter, path: QPainterPath, at: float, length_px: float, width: float,
                     alpha: float = 1.0) -> None:
    """A short white glint centred at `at` (0..1) along a path, fading at both ends (the beams' shimmer)."""
    total = max(1.0, path.length())
    half = length_px / total / 2
    steps = 14
    for i in range(steps):
        f = i / (steps - 1)
        pos = at - half + 2 * half * f
        if not 0.0 <= pos <= 1.0:
            continue
        k = math.sin(math.pi * f)
        c = QColor(255, 255, 255)
        c.setAlphaF(max(0.0, min(1.0, alpha * k * 0.9)))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(c))
        r = width * (0.5 + 0.8 * k)
        p.drawEllipse(path.pointAtPercent(pos), r, r)

CARD_FROM, CARD_TO = QColor("#9E7AFF"), QColor("#FE8BBB")

ENTRANCES = {"Blur fade (Magic UI)": "blurfade", "Fade": "fade", "Slide up": "slideup", "Scale in": "scale",
             "Cascade (liquid glass)": "cascade",
             "Pop (spring)": "pop", "None": "none"}
CLICKS = {"Ripple (Magic UI)": "ripple", "Sparkles (cool mode)": "sparkle", "Ripple + sparkles": "both",
          "None": "none"}
HOVERS = {"Spotlight (Magic card)": "spotlight", "Glow border": "glow", "None": "none"}
TITLES = {"Scramble (Hyper text)": "scramble", "Typing": "typing", "Blur fade": "blurfade", "None": "none"}
BACKGROUNDS = {"Particles": "particles", "Meteors": "meteors", "Retro grid": "retrogrid", "Dot pattern": "dots",
               "Ripple": "ripple", "Flickering grid": "flicker", "None": "none"}


class FX:
    entrance = "blurfade"
    stagger = 40
    click = "ripple"
    hover = "spotlight"
    title = "scramble"
    background = "particles"
    shimmer = True
    shimmer_style = "glint"      # glint (Magic UI) | conic (simeydotme) | both
    beam = True
    beam_colors = "magic"        # colours of the beams: magic | accent | aurora | fire | ice | rainbow
    beam_shimmer = True          # a glint runs along the beams
    hover_glow = True            # options shimmer inside and glow outside under the mouse
    glow_intensity = 0.6         # 0.1 - 1
    glow_blur = 12.0             # px: how soft the outer glow is
    glow_range = 8.0             # px: how far it reaches
    dock = True
    ticker = True
    pulse_play = True
    config = True


fx = FX()


def configure(**kw) -> None:
    for k, v in kw.items():
        if hasattr(FX, k):
            setattr(fx, k, v)


def off() -> bool:
    return motion.reduced()


def _px(n: float) -> float:
    return look().px(n)


def _brand() -> QColor:
    return look().color("brand")


# --------------------------------------------------------------------------- #
# overlay base: a transparent child that tracks its target's size
# --------------------------------------------------------------------------- #
class _Overlay(QWidget):
    inset = 0.0           # keep clear of the target's own border (px, scaled)

    def __init__(self, target: QWidget, fps: int = 0):
        super().__init__(target)
        self.target = target
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._fit()
        target.installEventFilter(self)
        self.t0 = time.monotonic()
        self.timer = None
        if fps:     # any effect that animates ticks at the app's frame rate (Settings, 60 fps by default)
            self.timer = motion.frame_timer(self, self._tick, start=True)
        self.show()
        self.raise_()

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.target:
                if ev.type() == QEvent.Resize:
                    self._fit()
                elif ev.type() == QEvent.Hide and self.timer is not None:
                    self.timer.stop()
                elif ev.type() == QEvent.Show and self.timer is not None and not off():
                    self.timer.start()
        except RuntimeError:
            pass
        return False

    def _fit(self) -> None:
        i = int(round(_px(self.inset))) if self.inset else 0
        self.setGeometry(self.target.rect().adjusted(i, i, -i, -i))

    def _tick(self) -> None:
        if off():
            if self.timer is not None:
                self.timer.stop()
            self.update()
            return
        self.update()

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.t0

    def radius(self) -> float:
        return _px(12)


def _rounded(rect: QRectF, r: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(rect, r, r)
    return p


# --------------------------------------------------------------------------- #
# border beam
# --------------------------------------------------------------------------- #
class BorderBeam(_Overlay):
    def __init__(self, target: QWidget, duration: float = 6.0, size: float = 50, color_from=None, color_to=None,
                 radius: Optional[float] = None, width: float = 1.5):
        self.duration, self.size, self.width = duration, size, width
        self.c_from, self.c_to = QColor(color_from or BEAM_FROM), QColor(color_to or BEAM_TO)
        self._r = radius
        self.shimmer = None              # None = follow Settings, False = never (the gallery shows both)
        super().__init__(target, fps=50)

    def radius(self) -> float:
        return self._r if self._r is not None else _px(12)

    def paintEvent(self, _e) -> None:
        if off() or not fx.beam:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = _px(self.width)
        path = _rounded(QRectF(self.rect()).adjusted(w, w, -w, -w), self.radius())
        length = max(1.0, path.length())
        head = (self.elapsed / self.duration) % 1.0
        trail = _px(self.size) / length
        steps = 24
        custom = self.c_from != BEAM_FROM or self.c_to != BEAM_TO
        for i in range(steps):
            f = i / (steps - 1)                       # 0 = tail end, 1 = head
            at = (head - trail * (1 - f)) % 1.0
            if custom:
                c = QColor(self.c_from)
                c.setRed(int(self.c_from.red() + (self.c_to.red() - self.c_from.red()) * f))
                c.setGreen(int(self.c_from.green() + (self.c_to.green() - self.c_from.green()) * f))
                c.setBlue(int(self.c_from.blue() + (self.c_to.blue() - self.c_from.blue()) * f))
            else:
                c = beam_color(f, self.elapsed)
            c.setAlphaF(0.15 + 0.85 * f)
            pt = path.pointAtPercent(at)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(c))
            r = w * (0.6 + 0.9 * f)
            p.drawEllipse(pt, r, r)
        if fx.beam_shimmer and self.shimmer is not False:
            # a quick white glint laps the border (faster than the beam), and a soft sheen crosses the inside
            paint_path_glint(p, path, (self.elapsed / max(0.5, self.duration * 0.45)) % 1.0, _px(34), w)
            q = (self.elapsed % 3.2) / 3.2
            if q < 0.45:
                r = QRectF(self.rect())
                x = r.left() - r.width() * 0.3 + (q / 0.45) * r.width() * 1.6
                g = QLinearGradient(x - _px(40), 0, x + _px(40), r.height())
                clear = QColor(255, 255, 255, 0)
                mid = QColor(255, 255, 255, 26)
                g.setColorAt(0, clear)
                g.setColorAt(0.5, mid)
                g.setColorAt(1, clear)
                p.setClipPath(path)
                p.fillRect(r, QBrush(g))
        p.end()


# --------------------------------------------------------------------------- #
# shimmer
# --------------------------------------------------------------------------- #
SHIMMER_STYLES = {"Glint (Magic UI)": "glint", "Conic sparkle (simeydotme)": "conic", "Both": "both"}
# simeydotme's shimmer mask: where round the button the light shows (fractions of a turn)
CONIC_STOPS = ((0.0, 0.0), (0.20, 0.0), (0.36, 1.0), (0.45, 1.0), (0.50, 0.0), (0.70, 0.0), (0.85, 1.0),
               (0.95, 1.0), (1.0, 0.0))


def shine_opacity(t: float) -> float:
    """simeydotme's hover "shine" (1.2 s, ease-in): 0 -> 1 by 15 %, held to 55 %, back to 0 - eased here."""
    q = t / 1.2
    if q <= 0 or q >= 1:
        return 0.0
    if q < 0.15:
        return motion.ease_in_out(q / 0.15)
    if q < 0.55:
        return 1.0
    return 1 - motion.ease_in_out((q - 0.55) / 0.45)


class Shimmer(_Overlay):
    """The Play button's shimmer: Magic UI's sliding glint, and/or simeydotme's CSS-only shimmer button
    (codepen.io/simeydotme/pen/gOqNxRa, MIT as a public CodePen) - two arcs of light chasing round the edge
    once a second, a glow that blooms when you hover, and a sheen that sweeps across the text."""

    def __init__(self, target: QWidget, duration: float = 3.0, color: str = "#ffffff"):
        self.duration, self.color = duration, QColor(color)
        self.hover_t = None
        self.style_override = None      # the gallery shows each style side by side
        super().__init__(target, fps=40)

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.target and ev.type() == QEvent.Enter:
                self.hover_t = self.elapsed
        except RuntimeError:
            pass
        return super().eventFilter(obj, ev)

    def paintEvent(self, _e) -> None:
        if off() or not fx.shimmer or not self.target.isEnabled() or getattr(self.target, "_press_scale", 1.0) < 0.999:
            return      # hidden while the button is pressed (its snapshot is drawn scaled)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        style = self.style_override or fx.shimmer_style
        if style in ("conic", "both"):
            self._conic(p)
        if style == "conic":
            p.end()
            return
        r = QRectF(self.rect())
        p.setClipPath(_rounded(r, min(r.height() / 2, _px(10))))
        cycle = (self.elapsed % self.duration) / self.duration
        x = -r.width() * 0.4 + cycle * r.width() * 1.8 if cycle < 0.6 else r.width() * 2
        band = max(_px(24), r.width() * 0.18)
        g = QLinearGradient(x - band, 0, x + band, r.height() * 0.4)
        clear = QColor(self.color)
        clear.setAlphaF(0.0)
        mid = QColor(self.color)
        mid.setAlphaF(0.28)
        g.setColorAt(0, clear)
        g.setColorAt(0.5, mid)
        g.setColorAt(1, clear)
        p.fillRect(r, QBrush(g))
        # the spinning conic spark round the edge
        cg = QConicalGradient(r.center(), (self.elapsed * 120) % 360)
        edge = QColor(self.color)
        edge.setAlphaF(0.55)
        cg.setColorAt(0.0, edge)
        cg.setColorAt(0.08, clear)
        cg.setColorAt(1.0, clear)
        p.setPen(QPen(QBrush(cg), _px(1.2)))
        p.setBrush(Qt.NoBrush)
        rr = r.adjusted(0.6, 0.6, -0.6, -0.6)
        p.drawRoundedRect(rr, min(rr.height() / 2, _px(10)), min(rr.height() / 2, _px(10)))
        p.end()


    def _conic(self, p: QPainter) -> None:
        r = QRectF(self.rect()).adjusted(0.8, 0.8, -0.8, -0.8)
        rad = min(r.height() / 2, _px(10))
        turn = (self.elapsed % 1.0) * 360                        # 1 s a turn, linear: no stutter
        g = QConicalGradient(r.center(), -turn)
        for at, a in CONIC_STOPS:
            c = QColor(255, 255, 255)
            c.setAlphaF(0.85 * a)
            g.setColorAt(at, c)
        p.setBrush(Qt.NoBrush)
        for width, a in ((_px(5), 0.18), (_px(2.6), 0.35), (_px(1.3), 1.0)):    # soft glow, then the line
            p.setOpacity(a)
            p.setPen(QPen(QBrush(g), width))
            p.drawRoundedRect(r, rad, rad)
        p.setOpacity(1.0)
        if self.hover_t is None:
            return
        since = self.elapsed - self.hover_t
        shine = shine_opacity(since)
        if shine > 0.001:                                         # the hover bloom: inset glow, accent-blue
            glow = QColor.fromHslF(222 / 360, 1.0, 0.8)
            for i, (w, a) in enumerate(((_px(6), 0.12), (_px(3.5), 0.22), (_px(1.6), 0.6))):
                c = QColor(glow)
                c.setAlphaF(a * shine)
                p.setPen(QPen(c, w))
                inset = w / 2
                p.drawRoundedRect(r.adjusted(inset, inset, -inset, -inset), rad, rad)
        q = since / 0.66                                          # the text sheen (0.66 s, ease-in)
        if 0 < q < 1:
            q = q * q
            p.save()
            p.setClipPath(_rounded(r, rad))
            x = r.left() + r.width() * (1.2 - 2.4 * q)
            band = QLinearGradient(QPointF(x - r.width() * 0.5, r.top()), QPointF(x + r.width() * 0.5, r.bottom()))
            clear = QColor.fromHslF(222 / 360, 1.0, 0.85, 0.0)
            band.setColorAt(0.0, clear)
            band.setColorAt(0.40, QColor.fromHslF(222 / 360, 1.0, 0.8, 0.35))
            band.setColorAt(0.50, QColor.fromHslF(222 / 360, 1.0, 0.9, 0.55))
            band.setColorAt(0.52, clear)
            band.setColorAt(1.0, clear)
            p.fillRect(r, QBrush(band))
            p.restore()


# --------------------------------------------------------------------------- #
# spotlight card
# --------------------------------------------------------------------------- #
class Spotlight(_Overlay):
    """The gradient follows the cursor on a spring (Magic card: stiffness 250, damping 30, mass 0.6).

    It watches its card's Enter/Leave and reads the cursor itself while inside, so it works without mouse
    tracking on every child widget. The style comes from Settings each paint (spotlight / glow / none)."""

    def __init__(self, target: QWidget, mode: str = "auto"):
        self.mode = mode
        self.pos = QPointF(-1000, -1000)
        self.goal = QPointF(-1000, -1000)
        self.vel = QPointF(0, 0)
        self.alpha = 0.0
        self.alpha_goal = 0.0
        self.inside = False
        super().__init__(target, fps=0)
        self.timer = motion.frame_timer(self, self._step)

    def style(self) -> str:
        return fx.hover if self.mode == "auto" else self.mode

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.target:
                t = ev.type()
                if t == QEvent.Resize:
                    self._fit()
                elif t == QEvent.Enter and self.style() != "none" and not off():
                    self.inside = True
                    self.point(QPointF(self.target.mapFromGlobal(QCursor.pos())))
                elif t in (QEvent.Leave, QEvent.Hide):
                    self.inside = False
                    self.leave()
        except RuntimeError:
            pass
        return False

    def point(self, pos: QPointF) -> None:
        if self.alpha_goal == 0 and self.alpha < 0.05:
            self.pos = QPointF(pos)
            self.vel = QPointF(0, 0)
        self.goal = QPointF(pos)
        self.alpha_goal = 1.0
        if not self.timer.isActive():
            self.timer.start()

    def leave(self) -> None:
        self.alpha_goal = 0.0
        if self.alpha > 0 and not self.timer.isActive():
            self.timer.start()

    def _step(self) -> None:
        try:
            if self.inside:
                self.goal = QPointF(self.target.mapFromGlobal(QCursor.pos()))
        except RuntimeError:
            self.timer.stop()
            return
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - getattr(self, "_last", now - 1 / 60)))   # real time, any frame rate
        self._last = now
        k, c, m = 250.0, 30.0, 0.6
        for _ in range(2):
            ax = (-k * (self.pos.x() - self.goal.x()) - c * self.vel.x()) / m
            ay = (-k * (self.pos.y() - self.goal.y()) - c * self.vel.y()) / m
            self.vel = QPointF(self.vel.x() + ax * dt / 2, self.vel.y() + ay * dt / 2)
            self.pos = QPointF(self.pos.x() + self.vel.x() * dt / 2, self.pos.y() + self.vel.y() * dt / 2)
        self.alpha += (self.alpha_goal - self.alpha) * 0.18
        if self.alpha_goal == 0 and self.alpha < 0.01:
            self.alpha = 0.0
            self.timer.stop()
        self.update()

    def paintEvent(self, _e) -> None:
        style = self.style()
        if off() or style == "none" or self.alpha <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        rad = _px(200)
        if style == "spotlight":
            g = QRadialGradient(self.pos, rad)
            c = _brand()
            c.setAlphaF(0.16 * self.alpha)
            clear = QColor(c)
            clear.setAlphaF(0.0)
            g.setColorAt(0, c)
            g.setColorAt(1, clear)
            p.setClipPath(_rounded(r, self.radius()))
            p.fillRect(r, QBrush(g))
            p.setClipping(False)
        # border glow near the cursor (#9E7AFF -> #FE8BBB)
        bg = QRadialGradient(self.pos, rad * 0.9)
        a = QColor(CARD_FROM)
        a.setAlphaF(0.95 * self.alpha)
        b = QColor(CARD_TO)
        b.setAlphaF(0.55 * self.alpha)
        z = QColor(CARD_TO)
        z.setAlphaF(0.0)
        bg.setColorAt(0, a)
        bg.setColorAt(0.5, b)
        bg.setColorAt(1, z)
        p.setPen(QPen(QBrush(bg), _px(1.5)))
        p.setBrush(Qt.NoBrush)
        rr = r.adjusted(0.75, 0.75, -0.75, -0.75)
        p.drawRoundedRect(rr, self.radius(), self.radius())
        p.end()


def attach_hover(card: QWidget) -> None:
    if getattr(card, "_spotlight", None) is None:
        card._spotlight = Spotlight(card)


# --------------------------------------------------------------------------- #
# click effects: ripple (inside the button) and cool-mode sparkles (over the window)
# --------------------------------------------------------------------------- #
class _Ripple(_Overlay):
    def __init__(self, target: QWidget, at: QPointF, duration: float = 0.6):
        self.at, self.duration = QPointF(at), duration
        super().__init__(target, fps=60)

    def _tick(self) -> None:
        if self.elapsed >= self.duration or off():
            self.timer.stop()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setClipPath(_rounded(r, min(r.height() / 2, _px(10))))
        t = min(1.0, self.elapsed / self.duration)
        size = max(r.width(), r.height())
        rad = size * motion.ease_out(t)              # scale 0 -> 2 of half the size (rippling keyframes)
        c = QColor("#ffffff")
        c.setAlphaF(0.30 * (1 - t))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(c))
        p.drawEllipse(self.at, rad, rad)
        p.end()


class _Sparkles(_Overlay):
    """cool-mode: particles fly out from the click, fall with a little gravity and fade."""

    def __init__(self, host: QWidget, at: QPointF, count: int = 14):
        rnd = random.Random()
        lk = look()
        palette = [lk.color("brand"), QColor("#ffd23f"), QColor("#9c40ff"), QColor("#3ec5ff"), QColor("#ff5d8f")]
        self.parts = [dict(x=at.x(), y=at.y(), vx=rnd.uniform(-1, 1) * _px(260), vy=rnd.uniform(-1.4, -0.3) * _px(260),
                           size=rnd.uniform(3, 8) * lk.px(1), color=rnd.choice(palette), spin=rnd.uniform(-6, 6),
                           star=rnd.random() < 0.5) for _ in range(count)]
        self.life = 0.9
        super().__init__(host, fps=60)

    def _tick(self) -> None:
        if self.elapsed >= self.life or off():
            self.timer.stop()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = self.elapsed
        g = _px(520)
        fade = max(0.0, 1 - t / self.life)
        for q in self.parts:
            x = q["x"] + q["vx"] * t
            y = q["y"] + q["vy"] * t + 0.5 * g * t * t
            c = QColor(q["color"])
            c.setAlphaF(fade)
            p.save()
            p.translate(x, y)
            p.rotate(math.degrees(q["spin"] * t))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(c))
            s = q["size"]
            if q["star"]:
                path = QPainterPath()
                for i in range(10):
                    rr = s if i % 2 == 0 else s * 0.45
                    a = math.pi / 5 * i - math.pi / 2
                    pt = QPointF(math.cos(a) * rr, math.sin(a) * rr)
                    path.moveTo(pt) if i == 0 else path.lineTo(pt)
                path.closeSubpath()
                p.drawPath(path)
            else:
                p.drawEllipse(QPointF(0, 0), s / 2, s / 2)
            p.restore()
        p.end()


def click(widget: QWidget, local_pos: QPointF) -> None:
    style = getattr(widget, "_click_style", None) or fx.click     # gallery demos pin their own style
    if off() or style == "none":
        return
    try:
        if style in ("ripple", "both"):
            _Ripple(widget, local_pos)
        if style in ("sparkle", "both"):
            win = widget.window()
            _Sparkles(win, QPointF(widget.mapTo(win, local_pos.toPoint())))
    except RuntimeError:
        pass


# --------------------------------------------------------------------------- #
# entrances (blur fade & co.)
# --------------------------------------------------------------------------- #
class _Entrance(_Overlay):
    def __init__(self, widget: QWidget, style: str, pix, pad: float):
        self.widget, self.style, self.pix, self.pad, self.p = widget, style, pix, pad, 0.0
        from .transitions import _blurred

        self.blur = _blurred(pix, 6) if style in ("blurfade", "cascade") else None
        host = widget.parentWidget()
        super().__init__(host, fps=0)
        host.removeEventFilter(self)
        self._follow()
        widget.installEventFilter(self)      # stick to the card if the grid re-flows or the window resizes

    def _follow(self) -> None:
        g = self.widget.geometry()
        pad = int(self.pad)
        self.setGeometry(g.adjusted(-pad, -pad, pad, pad))

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.widget:
                t = ev.type()
                if t == QEvent.Resize:
                    self._regrab()               # new size: new snapshot - never a stretched old one
                    self._follow()
                    self.update()
                elif t == QEvent.Move:
                    self._follow()
                    self.update()
                elif t == QEvent.Hide:           # paged away / removed: no ghost left behind
                    self.hide()
        except RuntimeError:
            pass
        return False

    def _regrab(self) -> None:
        w = self.widget
        try:
            eff = w.graphicsEffect()
            w.setGraphicsEffect(None)
            pix = w.grab()
            hide = QGraphicsOpacityEffect(w)
            hide.setOpacity(0.0)
            w.setGraphicsEffect(hide)
            del eff
        except RuntimeError:
            return
        if not pix.isNull():
            from .transitions import _blurred

            self.pix = pix
            self.blur = _blurred(pix, 6) if self.style in ("blurfade", "cascade") else None

    def set_p(self, p: float) -> None:
        self.p = p
        self.update()

    def paintEvent(self, _e) -> None:
        if self.pix is None or self.pix.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        dpr = self.pix.devicePixelRatio() or 1.0          # always the snapshot's own size: never stretched
        w, h = self.pix.width() / dpr, self.pix.height() / dpr
        t = self.p
        op, dy, sc, bl = 1.0, 0.0, 1.0, 0.0
        if self.style == "blurfade":
            op, dy, bl = min(1.0, t * 1.4), _px(6) * (1 - t), 1 - t
        elif self.style == "slideup":
            op, dy = min(1.0, max(0.0, t) * 2), _px(24) * (1 - t)
        elif self.style == "cascade":          # liquid glass kit: up 24px, from 97%, out of an 8px blur
            op, dy, sc, bl = min(1.0, t * 1.25), _px(24) * (1 - t), 0.97 + 0.03 * t, 1 - t
        elif self.style == "scale":
            op, sc = min(1.0, t * 1.5), 0.92 + 0.08 * t
        elif self.style == "pop":
            op, sc = min(1.0, max(0.0, t) * 2.5), 0.6 + 0.4 * t
        p.translate(self.pad + w / 2, self.pad + h / 2 + dy)
        p.scale(sc, sc)
        target = QRectF(-w / 2, -h / 2, w, h)
        p.setOpacity(max(0.0, min(1.0, op)) * (1 - min(1.0, bl)))
        p.drawPixmap(target, self.pix, QRectF(self.pix.rect()))
        if bl > 0.01 and self.blur is not None:
            p.setOpacity(max(0.0, min(1.0, op)) * min(1.0, bl))
            p.drawPixmap(target, self.blur, QRectF(self.blur.rect()))
        p.end()


def entrance(widget: QWidget, style: Optional[str] = None, delay: int = 0) -> None:
    style = style or fx.entrance
    if off() or style == "none" or widget is None:
        return
    if style == "fade" or widget.parentWidget() is None:
        motion.fade_in(widget, motion.DUR["fast"], delay=delay)
        return
    _cancel_fx(widget)
    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)

    def start():
        try:
            if widget.graphicsEffect() is not eff:   # something else (a pop, a newer entrance) took over
                return
            widget.setGraphicsEffect(None)
            if widget.isHidden():            # paged away before its turn came
                return
            # lay everything out first, so the snapshot is taken at the card's final size (a snapshot taken
            # mid-layout was drawn stretched or squashed for the length of the fade)
            from PySide6.QtCore import QCoreApplication

            QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
            if not widget.isVisible() or widget.width() < 2 or widget.height() < 2:
                return
            pix = widget.grab()
            eff2 = QGraphicsOpacityEffect(widget)
            eff2.setOpacity(0.0)
            widget.setGraphicsEffect(eff2)
            ov = _Entrance(widget, style, pix, _px(30))
            widget._fx_overlay = ov
        except RuntimeError:
            return

        def done():
            try:
                if getattr(widget, "_fx_overlay", None) is ov:
                    widget._fx_overlay = None
                    widget.setGraphicsEffect(None)
                ov.hide()
                ov.deleteLater()
            except RuntimeError:
                pass

        if style in ("slideup", "pop"):
            ease, ms = feel.curve()
            if style == "pop" and feel.spring.overshoot() < 0.05:
                ease, ms = Spring.from_visual(0.35, 0.45).curve()
        elif style == "cascade":
            from .transitions import cubic_bezier

            ease, ms = cubic_bezier(0.22, 0.68, 0, 1.0), 600      # --ease-glass minus its overshoot, --dur-slow
        else:
            ease, ms = motion.ease_out, 400
        ov._anim = motion.tween(ov, ms, ov.set_p, ease, done)

    QTimer.singleShot(max(16, int(delay)), start)   # after the layout has placed the widget


# --------------------------------------------------------------------------- #
# text
# --------------------------------------------------------------------------- #
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _stop_text(lbl) -> None:
    t = getattr(lbl, "_text_timer", None)
    if t is not None:
        try:
            t.stop()
        except RuntimeError:
            pass
    lbl._text_timer = None


def scramble(lbl: QLabel, text: str, duration: int = 800) -> None:
    """HyperText: every letter shows random A-Z until the reveal sweeps past it."""
    _stop_text(lbl)
    if off() or not text:
        lbl.setText(text)
        return
    t0 = time.monotonic()
    timer = QTimer(lbl)
    timer.setInterval(30)
    lbl._text_timer = timer

    def step():
        p = (time.monotonic() - t0) * 1000 / duration
        if p >= 1:
            timer.stop()
            lbl.setText(text)
            return
        upto = int(p * len(text))
        lbl.setText("".join(ch if (i < upto or ch == " ") else random.choice(LETTERS)
                            for i, ch in enumerate(text)))

    timer.timeout.connect(step)
    step()
    timer.start()


def typing(lbl: QLabel, text: str, per_char: int = 35) -> None:
    _stop_text(lbl)
    if off() or not text:
        lbl.setText(text)
        return
    state = {"n": 0}
    timer = QTimer(lbl)
    timer.setInterval(per_char)
    lbl._text_timer = timer

    def step():
        state["n"] += 1
        lbl.setText(text[:state["n"]] + ("▍" if state["n"] < len(text) else ""))
        if state["n"] >= len(text):
            timer.stop()

    timer.timeout.connect(step)
    lbl.setText("▍")
    timer.start()


def title(lbl: QLabel, text: str) -> None:
    """Page titles, with the chosen text effect."""
    style = fx.title
    if style == "scramble":
        scramble(lbl, text, 650)
    elif style == "typing":
        typing(lbl, text, 28)
    else:
        _stop_text(lbl)
        lbl.setText(text)
        if style == "blurfade":
            entrance(lbl, "blurfade")


class WordRotate(QLabel):
    """Cycles through words with a fade/slide (word-rotate: 2.5s each)."""

    def __init__(self, words: list[str], role: str = "h1", parent=None, every: int = 2500):
        super().__init__(parent)
        self.setObjectName(role)
        self.words, self.i = list(words) or [""], 0
        self.setText(self.words[0])
        self._t = QTimer(self)
        self._t.setInterval(every)
        self._t.timeout.connect(self.next)
        if not off() and len(self.words) > 1:
            self._t.start()

    def next(self) -> None:
        self.i = (self.i + 1) % len(self.words)
        self.setText(self.words[self.i])
        if self.parentWidget() is not None and not off():
            entrance(self, "slideup" if fx.entrance != "blurfade" else "blurfade")


def ticker(lbl: QLabel, end: float, fmt: Callable = lambda v: f"{v:,.0f}", start: Optional[float] = None) -> None:
    """NumberTicker: count to `end` on a spring (stiffness 100, damping 60)."""
    begin = float(getattr(lbl, "_count_value", 0) if start is None else start)
    lbl._count_value = end
    if off() or not fx.ticker or begin == end:
        lbl.setText(fmt(end))
        return
    ease, ms = Spring(100, 60, 1).curve()
    motion.tween(lbl, min(ms, 1800), lambda p: lbl.setText(fmt(begin + (end - begin) * p)), ease,
                 lambda: lbl.setText(fmt(end)))


# --------------------------------------------------------------------------- #
# ambient backgrounds
# --------------------------------------------------------------------------- #
class Ambient(_Overlay):
    """Animated background drawn under a widget's children (call .lower() - done here)."""

    def __init__(self, target: QWidget, style: str = "particles", radius: Optional[float] = None, seed: int = 0,
                 inset: float = 0.0):
        self.style, self._r, self.inset = style, radius, inset
        self.rnd = random.Random(seed or None)
        self.parts = []
        super().__init__(target, fps=30)
        self.lower()
        self._seed_parts()

    def radius(self) -> float:
        return self._r if self._r is not None else _px(16)

    def set_style(self, style: str) -> None:
        self.style = style
        self._seed_parts()
        self.update()

    def _seed_parts(self) -> None:
        r = self.rnd
        if self.style == "particles":   # Particles: quantity 100, size 0.4 (scaled), drifting + twinkling
            self.parts = [dict(x=r.random(), y=r.random(), dx=r.uniform(-0.02, 0.02), dy=r.uniform(-0.02, 0.02),
                               s=r.uniform(0.6, 2.2), a=r.uniform(0.2, 0.9), ph=r.uniform(0, 6.28)) for _ in range(100)]
        elif self.style == "meteors":   # Meteors: 20, angle 215deg, 2-10s, delays 0.2-1.2s
            self.parts = [dict(x=r.random() * 1.3, delay=r.uniform(0.2, 1.2), dur=r.uniform(2, 10)) for _ in range(20)]
        elif self.style == "flicker":
            self.parts = []
        else:
            self.parts = []

    def paintEvent(self, _e) -> None:
        if self.style == "none":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setClipPath(_rounded(r, self.radius()))
        t = 0.0 if off() else self.elapsed
        c = _brand()
        draw = getattr(self, "_draw_" + self.style, None)
        if draw:
            draw(p, r, t, c)
        p.end()

    def _draw_particles(self, p, r, t, c) -> None:
        p.setPen(Qt.NoPen)
        for q in self.parts:
            x = ((q["x"] + q["dx"] * t) % 1.0) * r.width()
            y = ((q["y"] + q["dy"] * t) % 1.0) * r.height()
            a = q["a"] * (0.55 + 0.45 * math.sin(t * 1.5 + q["ph"]))
            col = QColor(255, 255, 255) if look().theme != "light" else QColor(c)
            col.setAlphaF(max(0.0, min(1.0, a)) * 0.8)
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(x, y), q["s"] * _px(1), q["s"] * _px(1))

    def _draw_meteors(self, p, r, t, c) -> None:
        ang = math.radians(215)
        dx, dy = math.cos(ang), -math.sin(ang)           # down-left, like rotate(-215deg)
        tail = _px(50)
        for q in self.parts:
            cyc = ((t - q["delay"]) % q["dur"]) / q["dur"] if t > q["delay"] else -1
            if cyc < 0 or cyc > 0.7:
                continue
            k = cyc / 0.7                                 # meteor keyframes: travel 500px, fade at 70%
            hx = q["x"] * r.width() + dx * _px(500) * k
            hy = -r.height() * 0.05 + dy * _px(500) * k
            g = QLinearGradient(hx, hy, hx - dx * tail, hy - dy * tail)
            head = QColor(200, 200, 210)
            head.setAlphaF(1 - k)
            clear = QColor(head)
            clear.setAlphaF(0.0)
            g.setColorAt(0, head)
            g.setColorAt(1, clear)
            p.setPen(QPen(QBrush(g), _px(1)))
            p.drawLine(QPointF(hx, hy), QPointF(hx - dx * tail, hy - dy * tail))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(head))
            p.drawEllipse(QPointF(hx, hy), _px(1.2), _px(1.2))

    def _draw_retrogrid(self, p, r, t, c) -> None:
        horizon = r.height() * 0.42
        col = QColor(c)
        cx = r.width() / 2
        rows = 14
        shift = (t * 0.35) % 1.0                          # retro-grid: lines flow toward the viewer
        for i in range(rows):
            z = (i + shift) / rows
            y = horizon + (r.height() - horizon) * (z ** 2)
            col.setAlphaF(0.08 + 0.35 * z)
            p.setPen(QPen(col, 1))
            p.drawLine(QPointF(0, y), QPointF(r.width(), y))
        for i in range(-12, 13):
            col.setAlphaF(0.25)
            p.setPen(QPen(col, 1))
            p.drawLine(QPointF(cx + i * _px(14), horizon), QPointF(cx + i * _px(90), r.height()))
        fade = QLinearGradient(0, horizon - _px(10), 0, horizon + _px(40))
        bg = look().color("raised")
        fade.setColorAt(0, bg)
        bg2 = QColor(bg)
        bg2.setAlphaF(0.0)
        fade.setColorAt(1, bg2)
        p.fillRect(QRectF(0, horizon - _px(10), r.width(), _px(50)), QBrush(fade))

    def _draw_dots(self, p, r, t, c) -> None:
        gap = _px(16)
        p.setPen(Qt.NoPen)
        cols = int(r.width() / gap) + 1
        rows = int(r.height() / gap) + 1
        for j in range(rows):
            for i in range(cols):
                d = math.hypot(i - cols / 2, j - rows / 2)
                glow = 0.5 + 0.5 * math.sin(t * 2 - d * 0.35)
                col = QColor(c) if glow > 0.85 else look().color("muted")
                col.setAlphaF(0.18 + 0.4 * glow * glow)
                p.setBrush(QBrush(col))
                p.drawEllipse(QPointF(i * gap + gap / 2, j * gap + gap / 2), _px(1), _px(1))

    def _draw_ripple(self, p, r, t, c) -> None:
        center = QPointF(r.width() * 0.82, r.height() * 0.5)
        base, n = _px(110), 8                             # ripple: mainCircleSize 210, opacity 0.24, 8 circles
        for i in range(n):
            pulse = 1 + 0.04 * math.sin(t * 2 - i * 0.4)
            rad = (base + i * _px(36)) * pulse
            col = QColor(c)
            col.setAlphaF(max(0.0, 0.24 - i * 0.03))
            p.setPen(QPen(col, 1))
            fill = QColor(c)
            fill.setAlphaF(max(0.0, 0.06 - i * 0.007))
            p.setBrush(QBrush(fill))
            p.drawEllipse(center, rad, rad)

    def _draw_flicker(self, p, r, t, c) -> None:
        sq, gap = _px(4), _px(6)
        step = int(t * 8)
        p.setPen(Qt.NoPen)
        cols, rows = int(r.width() / (sq + gap)) + 1, int(r.height() / (sq + gap)) + 1
        for j in range(rows):
            for i in range(cols):
                h = (i * 73856093 ^ j * 19349663 ^ (step + (i * 7 + j * 13) // 9) * 83492791) & 0xFFFF
                a = (h % 100) / 100 * 0.3                 # flickering-grid: maxOpacity 0.3
                col = QColor(c)
                col.setAlphaF(a)
                p.setBrush(QBrush(col))
                p.drawRect(QRectF(i * (sq + gap), j * (sq + gap), sq, sq))


# --------------------------------------------------------------------------- #
# progress, beam and check (used while saving options)
# --------------------------------------------------------------------------- #
class CircularProgress(QWidget):
    def __init__(self, parent=None, size: int = 96):
        super().__init__(parent)
        self.value = 0.0
        self.shown = 0.0
        self.setFixedSize(look().px(size), look().px(size))

    def set_value(self, v: float) -> None:
        v = max(0.0, min(100.0, v))
        start = self.shown
        self.value = v
        if off():
            self.shown = v
            self.update()
            return
        ease, ms = feel.curve(900)

        def step(p):
            self.shown = start + (v - start) * p
            self.update()

        motion.tween(self, ms, step, ease)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = _px(8)
        r = QRectF(self.rect()).adjusted(w, w, -w, -w)
        track = look().color("muted")
        track.setAlphaF(0.25)
        p.setPen(QPen(track, w, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, 90 * 16, -360 * 16)
        p.setPen(QPen(_brand(), w, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, 90 * 16, int(-360 * 16 * min(1.0, max(0.0, self.shown / 100))))
        p.setPen(look().color("contrast"))
        f = QFont(self.font())
        f.setPointSizeF(max(6.0, f.pointSizeF() * 1.3))
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, f"{int(round(self.shown))}%")
        p.end()


class Beam(QWidget):
    """Two nodes joined by a curve, with a gradient pulse running along it (animated-beam: 3s)."""

    def __init__(self, parent=None, left: str = "extension", right: str = "sports_esports", duration: float = 1.6):
        super().__init__(parent)
        self.left, self.right, self.duration = left, right, duration
        self.t0 = time.monotonic()
        self.done = False
        self.setMinimumHeight(look().px(90))
        self.setMinimumWidth(look().px(280))
        self._t = motion.frame_timer(self, self.update)
        if not off():
            self._t.start()

    def finish(self) -> None:
        self.done = True
        self._t.stop()
        self.update()

    def paintEvent(self, _e) -> None:
        from .icons import pixmap

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        node = _px(26)
        a = QPointF(node + _px(6), r.height() / 2)
        b = QPointF(r.width() - node - _px(6), r.height() / 2)
        path = QPainterPath(a)
        path.cubicTo(QPointF(a.x() + r.width() * 0.25, a.y() - _px(34)),
                     QPointF(b.x() - r.width() * 0.25, b.y() - _px(34)), b)
        track = look().color("muted")
        track.setAlphaF(0.35)
        p.setPen(QPen(track, _px(2)))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        t = ((time.monotonic() - self.t0) / self.duration) % 1.0 if not self.done else 1.0
        steps = 30
        for i in range(steps):
            f = i / (steps - 1)
            at = t - 0.22 * (1 - f)
            if self.done:
                at = f
            if not 0 <= at <= 1:
                continue
            col = beam_color(f, time.monotonic() - self.t0)
            col.setAlphaF(0.3 + 0.7 * f if not self.done else 0.9)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(col))
            p.drawEllipse(path.pointAtPercent(at), _px(2.4), _px(2.4))
        if fx.beam_shimmer and not off():
            el = time.monotonic() - self.t0
            if not self.done:                 # a glint rides just ahead of the pulse
                paint_path_glint(p, path, min(1.0, max(0.0, t)), _px(26), _px(2.2))
            else:                             # finished: a slow sheen runs the whole way
                paint_path_glint(p, path, (el / 1.4) % 1.0, _px(40), _px(2.0), 0.8)
            for k, pt in enumerate((a, b)):   # the two nodes sparkle in turn
                tw = 0.5 + 0.5 * math.sin(el * 5.0 + k * math.pi)
                g = QRadialGradient(pt, node * 1.5)
                c = beam_color(float(k), el)
                c.setAlphaF(0.28 * tw)
                g.setColorAt(0.6, c)
                c2 = QColor(c)
                c2.setAlphaF(0.0)
                g.setColorAt(1.0, c2)
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(g))
                p.drawEllipse(pt, node * 1.5, node * 1.5)
        for pt, ic in ((a, self.left), (b, self.right)):
            p.setPen(QPen(look().color("divider"), _px(1.5)))
            p.setBrush(QBrush(look().color("raised")))
            p.drawEllipse(pt, node, node)
            px = pixmap(ic, int(node), look().color("contrast"))
            p.drawPixmap(QPointF(pt.x() - node / 2, pt.y() - node / 2), px)
        p.end()


class CheckMark(QWidget):
    """A circle that fills, then a check that draws itself (subscribe-button success state)."""

    def __init__(self, parent=None, size: int = 64):
        super().__init__(parent)
        self.p = 0.0
        self.setFixedSize(look().px(size), look().px(size))

    def play(self, done: Optional[Callable] = None) -> None:
        if off():
            self.p = 1.0
            self.update()
            if done:
                done()
            return
        ease, ms = Spring.from_visual(0.45, 0.35).curve()
        motion.tween(self, max(ms, 600), self._set, ease, done)

    def _set(self, p: float) -> None:
        self.p = p
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(_px(3), _px(3), -_px(3), -_px(3))
        c = look().color("green")
        circle = min(1.0, max(0.0, self.p * 1.6))
        scale = 0.6 + 0.4 * min(1.2, self.p * 1.6)
        p.translate(r.center())
        p.scale(scale, scale)
        p.translate(-r.center())
        fill = QColor(c)
        fill.setAlphaF(0.18 * circle)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(c, _px(3)))
        p.drawArc(r, 90 * 16, int(-360 * 16 * circle))
        p.setBrush(QBrush(fill))
        p.setPen(Qt.NoPen)
        p.drawEllipse(r)
        k = max(0.0, min(1.0, (self.p - 0.4) / 0.6))
        if k > 0:
            path = QPainterPath(QPointF(r.left() + r.width() * 0.28, r.top() + r.height() * 0.52))
            path.lineTo(r.left() + r.width() * 0.44, r.top() + r.height() * 0.68)
            path.lineTo(r.left() + r.width() * 0.74, r.top() + r.height() * 0.36)
            part = QPainterPath(path.pointAtPercent(0))
            for i in range(1, 21):
                f = k * i / 20
                part.lineTo(path.pointAtPercent(f))
            p.setPen(QPen(c, _px(4), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(part)
        p.end()


# --------------------------------------------------------------------------- #
# app-wide hook: hover spotlights + click effects
# --------------------------------------------------------------------------- #
class Hooks(QObject):
    """App-wide: click effects on the app's painted buttons."""

    def eventFilter(self, obj, ev) -> bool:
        try:
            if ev.type() == QEvent.MouseButtonPress and getattr(obj, "_press_scale", None) is not None \
                    and ev.button() == Qt.LeftButton and obj.isEnabled():
                click(obj, ev.position())
        except (RuntimeError, AttributeError):
            pass
        return False


def install(app) -> Hooks:
    h = Hooks(app)
    app.installEventFilter(h)
    return h


# --------------------------------------------------------------------------- #
# sliding selection indicator (Motion's layoutId "magic motion" underline)
# --------------------------------------------------------------------------- #
class SlideIndicator(QWidget):
    """A highlight that springs from the old selected row to the new one in a list (QListWidget).

    It chases the list's current row on its own frame clock, using the app's feel spring and working in
    the list's content coordinates. So it always ends exactly on the row you clicked: however far down
    that is, however quickly you click, and whether the list scrolls under it (wheel, auto-scroll to a
    half-hidden row) or not. Before, the move ran on a fixed-length tween that could be cut short, which
    left the highlight stranded part-way."""

    def __init__(self, lst):
        from PySide6.QtWidgets import QAbstractItemView

        super().__init__(lst.viewport())
        self.lst = lst
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.from_row = self.to_row = lst.currentRow()
        self.anim = None
        self._pos = None              # [x, y, w, h] in content coordinates (y includes the scroll offset)
        self._vel = [0.0, 0.0, 0.0, 0.0]
        self._last = 0.0
        self._timer = motion.frame_timer(self, self._tick)
        try:
            lst.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)      # glide, don't jump by rows
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)          # long names end in "…" instead
            lst.setTextElideMode(Qt.ElideRight)
        except (AttributeError, RuntimeError):
            pass
        self.setGeometry(lst.viewport().rect())
        self.lower()
        self.show()
        lst.currentRowChanged.connect(self.go)
        lst.viewport().installEventFilter(self)
        try:
            lst.verticalScrollBar().valueChanged.connect(lambda _v: self.update())
        except (AttributeError, RuntimeError):
            pass

    # ---- geometry ----------------------------------------------------------------------------------- #
    def _scroll(self) -> float:
        try:
            return float(self.lst.verticalScrollBar().value())
        except (AttributeError, RuntimeError):
            return 0.0

    def _row_rect(self, row: int) -> QRectF:
        it = self.lst.item(row) if row is not None and row >= 0 else None
        if it is None:
            return QRectF()
        return QRectF(self.lst.visualItemRect(it)).adjusted(_px(2), _px(1), -_px(2), -_px(1))

    def _target(self) -> Optional[list]:
        r = self._row_rect(self.to_row)
        if r.isEmpty():
            return None
        return [r.x(), r.y() + self._scroll(), r.width(), r.height()]

    @property
    def prog(self) -> float:
        return 1.0 if self._pos is None else 0.0

    @prog.setter
    def prog(self, value: float) -> None:
        if value >= 1.0:              # finish now: sit on the row
            self._snap()

    @property
    def rect_now(self) -> QRectF:
        """Where it is on screen right now."""
        if self._pos is None:
            return self._row_rect(self.to_row)
        x, y, w, h = self._pos
        return QRectF(x, y - self._scroll(), w, max(1.0, h))

    def eventFilter(self, obj, ev) -> bool:
        try:
            if ev.type() == QEvent.Resize:
                self.setGeometry(self.lst.viewport().rect())
                self.update()
        except RuntimeError:
            pass
        return False

    # ---- motion ------------------------------------------------------------------------------------- #
    def _snap(self) -> None:
        self._pos = None
        self._vel = [0.0, 0.0, 0.0, 0.0]
        self.from_row = self.to_row
        try:
            self._timer.stop()
        except RuntimeError:
            pass
        self.update()

    def go(self, row: int, jump: bool = False) -> None:
        if row == self.to_row and self._pos is None:
            self.update()
            return
        start = self.rect_now if self.to_row is not None and self.to_row >= 0 else QRectF()
        self.from_row, self.to_row = self.to_row, row
        from .physics import feel

        if jump or start.isEmpty() or off() or not fx.config or feel.instant:
            self._snap()
            return
        if self._pos is None:         # start from where it is drawn now (mid-move clicks continue smoothly)
            self._pos = [start.x(), start.y() + self._scroll(), start.width(), start.height()]
        self._last = time.monotonic()
        self._timer.setInterval(motion.frame_ms())
        self._timer.start()
        self.update()

    def _tick(self) -> None:
        from .physics import feel

        try:
            tgt = self._target()
        except RuntimeError:
            self._timer.stop()
            return
        if tgt is None or self._pos is None:
            self._snap()
            return
        now = time.monotonic()
        dt = max(0.001, min(0.05, now - self._last))
        self._last = now
        sp = feel.spring
        k = max(40.0, min(1500.0, float(sp.stiffness)))
        c = max(8.0, float(sp.damping))
        m = max(0.2, float(sp.mass))
        steps = max(1, int(dt / 0.004))            # small sub-steps: stable for stiff springs at 30 fps
        h = dt / steps
        for _ in range(steps):
            for i in range(4):
                a = (k * (tgt[i] - self._pos[i]) - c * self._vel[i]) / m
                self._vel[i] += a * h
                self._pos[i] += self._vel[i] * h
        if all(abs(tgt[i] - self._pos[i]) < 0.5 and abs(self._vel[i]) < 4.0 for i in range(4)):
            self._snap()
            return
        self.update()

    def paintEvent(self, _e) -> None:
        r = self.rect_now
        if r.isEmpty():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = _brand()
        fill = QColor(c)
        fill.setAlphaF(0.16)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(fill))
        p.drawRoundedRect(r, _px(8), _px(8))
        p.setBrush(QBrush(c))
        p.drawRoundedRect(QRectF(r.left(), r.top() + r.height() * 0.2, _px(3), r.height() * 0.6), _px(1.5), _px(1.5))
        p.end()


def _cancel_fx(widget: QWidget) -> None:
    """End any entrance / pop still running on this widget (show the real widget again), so a new one
    starts clean - clicking options quickly used to stack snapshots and leave one stuck half-faded."""
    ov = getattr(widget, "_fx_overlay", None)
    widget._fx_overlay = None
    try:
        if ov is not None:
            anim = getattr(ov, "_anim", None)
            if anim is not None:
                anim.stop()
            ov.hide()
            ov.deleteLater()
        widget.setGraphicsEffect(None)
    except RuntimeError:
        pass


def pop(widget: QWidget) -> None:
    """A quick spring 'pop' for a picked option: the widget's snapshot dips and springs back."""
    if off() or not fx.config or widget is None or widget.parentWidget() is None or not widget.isVisible():
        return
    _cancel_fx(widget)
    try:
        pix = widget.grab()
        ov = _Entrance(widget, "pop", pix, _px(6))
    except RuntimeError:
        return
    widget._fx_overlay = ov
    widget_eff = QGraphicsOpacityEffect(widget)
    widget_eff.setOpacity(0.0)
    widget.setGraphicsEffect(widget_eff)

    def step(p):          # pop style at t=0.75 is full opacity, scale 0.9 -> springs to 1 (overshoot shows)
        ov.set_p(0.75 + 0.25 * p)

    def done():
        try:
            if getattr(widget, "_fx_overlay", None) is ov:
                widget._fx_overlay = None
                widget.setGraphicsEffect(None)
            ov.hide()
            ov.deleteLater()
        except RuntimeError:
            pass

    ease, ms = Spring.from_visual(0.3, 0.5).curve()
    ov._anim = motion.tween(ov, ms, step, ease, done)


# --------------------------------------------------------------------------- #
# hover glow: options shimmer inside and glow outside under the mouse
# --------------------------------------------------------------------------- #
class HoverGlow(QWidget):
    """Sits over an option (a sibling, a little bigger than it, clicks pass through). Under the mouse: a
    sheen sweeps across the inside and a soft glow spreads outside. Intensity, blur (softness) and range
    (how far it reaches) come from Settings, or are given (the gallery's sliders)."""

    def __init__(self, target: QWidget, intensity: Optional[float] = None, blur: Optional[float] = None,
                 spread: Optional[float] = None, radius: Optional[float] = None):
        super().__init__(target.parentWidget())
        self.target = target
        self.own = (intensity, blur, spread)
        self._radius = radius
        self.hover = 0.0
        self.goal = 0.0
        self.sweep = -1.0                 # sheen position 0..1, -1 = none
        self.t_last = time.monotonic()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._timer = motion.frame_timer(self, self._tick)
        target.installEventFilter(self)
        target.setAttribute(Qt.WA_Hover, True)
        self._follow()
        self.show()
        self.raise_()

    def params(self) -> tuple[float, float, float]:
        i, b, r = self.own
        return (fx.glow_intensity if i is None else i, fx.glow_blur if b is None else b,
                fx.glow_range if r is None else r)

    def set_params(self, intensity=None, blur=None, spread=None) -> None:
        i, b, r = self.own
        self.own = (i if intensity is None else intensity, b if blur is None else blur, r if spread is None else spread)
        self._follow()
        self.update()

    def margin(self) -> int:
        _i, b, r = self.params()
        return int(_px(b + r) + 2)

    def _follow(self) -> None:
        try:
            m = self.margin()
            self.setGeometry(self.target.geometry().adjusted(-m, -m, m, m))
            self.setVisible(self.target.isVisible())
        except RuntimeError:
            pass

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.target:
                t = ev.type()
                if t in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide):
                    self._follow()
                elif t in (QEvent.Enter, QEvent.HoverEnter):
                    self.go(1.0)
                elif t in (QEvent.Leave, QEvent.HoverLeave):
                    self.go(0.0)
        except RuntimeError:
            pass
        return False

    def go(self, goal: float) -> None:
        if off() or not (fx.hover_glow or any(v is not None for v in self.own)):
            return
        if goal > 0.5 and self.goal < 0.5:
            self.sweep = 0.0
        self.goal = goal
        self.raise_()
        self.t_last = time.monotonic()
        self._timer.setInterval(motion.frame_ms())
        self._timer.start()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, now - self.t_last)
        self.t_last = now
        self.hover += (self.goal - self.hover) * min(1.0, dt * 10)
        if self.sweep >= 0:
            self.sweep += dt / 0.75
            if self.sweep > 1:
                self.sweep = -1.0
        if abs(self.hover - self.goal) < 0.01 and self.sweep < 0:
            self.hover = self.goal
            self._timer.stop()
        self.update()

    def paintEvent(self, _e) -> None:
        if self.hover <= 0.005 and self.sweep < 0:
            return
        intensity, blur, spread = self.params()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        m = self.margin()
        inner = QRectF(self.rect()).adjusted(m, m, -m, -m)
        rad = self._radius if self._radius is not None else min(_px(10), inner.height() / 2)
        brand = _brand()
        # outside: rings fading out over range + blur (a gaussian-ish falloff), behind the option's edge
        reach = _px(spread + blur)
        steps = max(4, int(reach / 1.5))
        p.setBrush(Qt.NoBrush)
        for i in range(steps):
            d = reach * (i + 1) / steps
            core = _px(spread)
            fall = 1.0 if d <= core else math.exp(-((d - core) / max(1.0, _px(blur) * 0.6)) ** 2)
            c = QColor(brand)
            c.setAlphaF(max(0.0, min(1.0, 0.28 * intensity * self.hover * fall)))
            p.setPen(QPen(c, max(1.0, reach / steps + 0.6)))
            p.drawRoundedRect(inner.adjusted(-d, -d, d, d), rad + d, rad + d)
        # inside: a faint tint, and the sheen sweeping across when the mouse arrives
        clip = QPainterPath()
        clip.addRoundedRect(inner, rad, rad)
        p.setClipPath(clip)
        tint = QColor(brand)
        tint.setAlphaF(0.08 * intensity * self.hover)
        p.fillRect(inner, tint)
        if self.sweep >= 0:
            x = inner.left() - inner.width() * 0.4 + self.sweep * inner.width() * 1.8
            band = max(_px(30), inner.width() * 0.25)
            g = QLinearGradient(x - band, inner.top(), x + band, inner.bottom())
            clear = QColor(255, 255, 255, 0)
            mid = QColor(255, 255, 255, int(255 * min(0.5, 0.35 * intensity + 0.05)))
            g.setColorAt(0, clear)
            g.setColorAt(0.5, mid)
            g.setColorAt(1, clear)
            p.fillRect(inner, QBrush(g))
        p.end()


def hover_glow(widget: QWidget, **kw) -> Optional[HoverGlow]:
    if widget is None or widget.parentWidget() is None:
        return None
    g = vars(widget).get("_hover_glow")
    if g is None:
        g = widget._hover_glow = HoverGlow(widget, **kw)
    return g


# --------------------------------------------------------------------------- #
# save overlay: beam (mod -> game) + circular progress, then an animated check
# --------------------------------------------------------------------------- #
class SaveOverlay(QWidget):
    """Covers a window while options are applied. Call finish(ok) when the work is done."""

    def __init__(self, host: QWidget, text: str = "Applying options…"):
        super().__init__(host)
        from PySide6.QtWidgets import QVBoxLayout

        self.host = host
        self.setGeometry(host.rect())
        host.installEventFilter(self)
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        self.beam = Beam(self)
        from .loaders import progress_widget

        self.progress = progress_widget(self, 92)          # the ring, or the liquid bubble (Settings)
        from .loaders import check_widget

        self.check = check_widget(self, 72)              # circle, pencil, Fallout badge or glowing dots
        self.check.hide()
        self.text = QLabel(text, self)
        self.text.setObjectName("h2")
        self.text.setAlignment(Qt.AlignCenter)
        for w in (self.beam, self.progress, self.check, self.text):
            lay.addWidget(w, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        self.show()
        self.raise_()
        self.fade = 0.0
        self._t0 = time.monotonic()
        motion.tween(self, 220, self._set_fade, motion.ease_out)
        self.progress.set_value(12)
        self._crawl = QTimer(self)
        self._crawl.setInterval(350)
        self._crawl.timeout.connect(self._creep)
        self._crawl.start()

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.host and ev.type() == QEvent.Resize:
                self.setGeometry(self.host.rect())
        except RuntimeError:
            pass
        return False

    def _set_fade(self, p: float) -> None:
        self.fade = p
        self.update()

    def _creep(self) -> None:
        # ease toward 90% while the work runs; the last 10% lands when it's done
        v = self.progress.value
        self.progress.set_value(v + (90 - v) * 0.25)

    def finish(self, ok: bool = True, text: str = "") -> None:
        try:
            self._crawl.stop()
        except RuntimeError:
            return
        if not ok:
            self.close_now()
            return
        self.progress.set_value(100)
        self.beam.finish()
        self.text.setText(text or "Saved")

        def show_check():
            try:
                self.progress.hide()
                self.check.show()
                self.check.play(lambda: QTimer.singleShot(650, self.close_now))
            except RuntimeError:
                pass

        QTimer.singleShot(0 if off() else 450, show_check)

    def close_now(self) -> None:
        def gone():
            try:
                self.hide()
                self.deleteLater()
            except RuntimeError:
                pass

        if off():
            gone()
            return
        try:
            start = self.fade
            motion.tween(self, 220, lambda p: self._set_fade(start * (1 - p)), motion.ease_in, gone)
        except RuntimeError:
            pass

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        bg = look().color("bg")
        bg.setAlphaF(0.88 * self.fade)
        p.fillRect(self.rect(), bg)
        p.end()
