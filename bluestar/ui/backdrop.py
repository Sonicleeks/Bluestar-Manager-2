"""Animated window backgrounds for the themes (Settings -> Appearance -> Theme / Background).

"hbc" is the Homebrew Channel look: a soft gradient, slow layered waves along the bottom, and bubbles that
rise with a wobble. Like the Homebrew Channel, the number of bubbles follows the time of day (fewest at 4 am,
most at 4 pm) unless you set a number, and clicking a bubble pops it into a few smaller ones. The behaviour
is modelled on the Homebrew Channel (github.com/fail0verflow/hbc); the drawing code here is original.

"rain" and "storm" are terminal rain (| . `) falling on a character grid in JetBrains Mono, and in "storm"
lightning bolts that grow down the grid, fork and fade (# + *) with a flash - ported from
terminal-rain-lightning by rmaake1 (https://github.com/rmaake1/terminal-rain-lightning, MIT): same
characters, chances, speeds and bolt rules, stepped every 15 ms like its "fast" mode.

"glass" is the animated scene of the Liquid Glass UI kit by Margarita-the-solid
(https://codepen.io/Margarita-the-solid/pen/NPRPBjd, MIT as a public CodePen): three big blurred colour blobs
drifting on its blob-drift keyframes (22 s / 17 s / 25 s, alternate), eased between keyframes.

"crt" is the HEROS terminal by macktropolis (https://codepen.io/macktropolis/pen/vNMRpK, MIT as a public
CodePen): 3px scanlines with the red/green/blue column tint, the glow that rolls down the screen every 10 s,
and its flicker - which in the pen jumps to a random brightness 66 times a second; here it is smooth noise,
so it shimmers instead of strobing. CrtOverlay lays the scanlines and a rolling line over the whole window.

"sine" is the SVG sine wave by rgbjoy (https://codepen.io/rgbjoy/pen/KGjKMr): one wave across the middle of
the window, 60 px high with a 200 px period, moving 4 px a frame (240 px a second here, whatever the frame
rate), filled below with a gradient; a fainter wave behind it adds depth.

"achievement" is the ring ripple of the Xbox achievement banner by djekl (https://codepen.io/djekl/pen/
jqVKXV), as a background: five circles in the theme's shades grow one after another (10 s, 9.5 s ... 8 s,
0.25 s apart), hold, and shrink away, then start again.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from . import motion
from .look import look

# Homebrew Channel numbers (channel/channelapp/config.h), used as behaviour, not code
MIN_BUBBLES, MAX_BUBBLES = 4, 20
MIN_AT, MAX_AFTER, CYCLE = 4 * 60, 12 * 60, 24 * 60       # minutes
POP_MIN, POP_MAX = 5, 10


class Config:
    style = "none"
    fps = -1             # -1 = the app's frame rate (60 fps by default), 0 = still picture
    bubbles = 0          # 0 = follow the time of day
    pop = True
    waves = True


config = Config()


def configure(style: str = "none", fps: int = -1, bubbles: int = 0, pop: bool = True, waves: bool = True) -> None:
    config.style = style or "none"
    config.fps = -1 if int(fps) < 0 else min(240, int(fps))
    config.bubbles = max(0, min(60, int(bubbles)))
    config.pop = bool(pop)
    config.waves = bool(waves)


def bubble_target(now: float | None = None) -> int:
    """How many bubbles: fewest at 4 am, most 12 hours later, easing back down overnight."""
    if config.bubbles:
        return config.bubbles
    t = time.localtime(now)
    minute = ((t.tm_hour * 60 + t.tm_min) - MIN_AT) % CYCLE
    delta = MAX_BUBBLES - MIN_BUBBLES
    if minute <= MAX_AFTER:
        n = delta * minute / MAX_AFTER + MIN_BUBBLES
    else:
        n = delta * (CYCLE - minute) / (CYCLE - MAX_AFTER) + MIN_BUBBLES
    return int(max(MIN_BUBBLES, min(MAX_BUBBLES, round(n))))


# --------------------------------------------------------------------------- #
# terminal rain + lightning (port of rmaake1/terminal-rain-lightning, MIT)
# --------------------------------------------------------------------------- #
RAIN_CHARS = ("|", ".", "`")
LIGHTNING_CHARS = ("*", "+", "#")          # dimmest -> brightest
STEP_S = 0.015                             # the original's "fast" update interval: one simulation step
LIGHTNING_CHANCE = 0.005
LIGHTNING_GROWTH_DELAY = 0.002
LIGHTNING_MAX_BRANCHES = 2
LIGHTNING_BRANCH_CHANCE = 0.3
FORK_CHANCE = 0.15
FORK_SPREAD = 3
SEGMENT_LIFESPAN = 0.8


class _Drop:
    __slots__ = ("x", "y", "speed", "char")

    def __init__(self, x, y, speed, char):
        self.x, self.y, self.speed, self.char = x, y, speed, char


class _Bolt:
    """A lightning bolt that grows down the grid cell by cell, forking now and then; each cell fades
    # -> + -> * over its lifespan (same rules as terminal-rain-lightning's LightningBolt)."""

    def __init__(self, rnd: random.Random, row: int, col: int, rows: int, cols: int, now: float):
        self.rnd = rnd
        self.target = rnd.randint(max(1, rows // 2), max(2, rows - 2))
        self.segments = [(row, col, now)]
        self.last_growth = now
        self.growing = True
        self.rows, self.cols = rows, cols

    def update(self, now: float) -> bool:
        rnd = self.rnd
        while self.growing and now - self.last_growth >= LIGHTNING_GROWTH_DELAY:
            self.last_growth += LIGHTNING_GROWTH_DELAY
            new, added = [], False
            ly, lx, _ = self.segments[-1]
            if len(self.segments) < self.target and ly < self.rows - 1:
                branches = rnd.randint(1, LIGHTNING_MAX_BRANCHES + 1) if rnd.random() < LIGHTNING_BRANCH_CHANCE else 1
                cx = primary = lx
                for i in range(branches):
                    nx = max(0, min(self.cols - 1, cx + rnd.randint(-2, 2)))
                    new.append((min(self.rows - 1, ly + 1), nx, self.last_growth))
                    if i == 0:
                        primary = nx
                    cx, added = nx, True
                if rnd.random() < FORK_CHANCE:
                    off = rnd.randint(-FORK_SPREAD, FORK_SPREAD) or rnd.choice((-1, 1))
                    fx = max(0, min(self.cols - 1, lx + off))
                    if fx != primary:
                        new.append((min(self.rows - 1, ly + 1), fx, self.last_growth))
                        added = True
            if not added or len(self.segments) >= self.target or ly >= self.rows - 1:
                self.growing = False
            if new:
                self.segments.extend({(a, b): (a, b, c) for a, b, c in new}.values())
        return any(now - t <= SEGMENT_LIFESPAN for _, _, t in self.segments)


class _Bubble:
    __slots__ = ("x", "y", "speed", "xm", "val", "step", "r", "tone", "small")

    def __init__(self, rnd: random.Random, w: float, h: float, small: bool = False, at=None, base=None):
        self.small = small
        self.tone = rnd.randrange(3)
        if at is None:
            self.x, self.y = rnd.uniform(0, w), h + rnd.uniform(0, 200)
            self.speed = 1.2 + rnd.uniform(0, 4 - self.tone)
            self.r = rnd.uniform(0.4, 1.0) * 34
        else:
            ang = rnd.uniform(0, math.tau)
            self.x = at[0] + math.sin(ang) * rnd.uniform(0, 40)
            self.y = at[1] + (math.cos(ang) - 1.5) * rnd.uniform(0, 30)
            self.speed = base.speed - 0.5 + rnd.uniform(0, 4 - self.tone)
            self.r = base.r * rnd.uniform(0.2, 0.4)
        self.xm = 3.0 + rnd.randrange(self.tone + 1) * self.speed
        self.val = 0.0
        self.step = math.tau / (64 + rnd.uniform(0, 64))

    def pos(self) -> QPointF:
        return QPointF(self.x + self.xm * math.sin(self.val), self.y)


class Backdrop(QWidget):
    """Sits under everything in the main window, the size of the window."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.host = host
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.rnd = random.Random()
        self.bubbles: list[_Bubble] = []
        self.pops: list[_Bubble] = []
        self.stars = [(self.rnd.random(), self.rnd.random(), self.rnd.uniform(0.5, 1.8), self.rnd.uniform(0, 6.28))
                      for _ in range(140)]
        self.t0 = time.monotonic()
        self.last = self.t0
        self._ambient = None
        self.drops: list[_Drop] = []
        self.bolts: list[_Bolt] = []
        self.flash = 0.0
        self._sim_acc = 0.0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)      # even frame pacing
        self.timer.timeout.connect(self._tick)
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.lower()
        self.apply()

    # ------------------------------------------------------------------ #
    def apply(self) -> None:
        """Re-read the config (style / fps) and restart."""
        from . import magic

        style = config.style
        if self._ambient is not None:
            self._ambient.hide()
            self._ambient.deleteLater()
            self._ambient = None
        if style in ("particles", "meteors", "dots", "retrogrid", "flicker"):
            self._ambient = magic.Ambient(self, style, radius=0.0)
            self._ambient.setGeometry(self.rect())
            if self._ambient.timer is not None:
                self._ambient.timer.stop()        # driven by our timer instead (one frame clock)
        self.setVisible(style != "none")
        self.bubbles.clear()
        self.pops.clear()
        self.drops.clear()
        self.bolts.clear()
        if config.fps and style != "none" and not motion.reduced():
            self.timer.setInterval(motion.frame_ms() if config.fps < 0 else int(1000 / config.fps))
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.host:
                if ev.type() == QEvent.Resize:
                    self.setGeometry(self.host.rect())
                    if self._ambient is not None:
                        self._ambient.setGeometry(self.rect())
                    self.lower()
                elif ev.type() == QEvent.WindowStateChange:
                    minimized = bool(self.host.window().windowState() & Qt.WindowMinimized)
                    if minimized:
                        self.timer.stop()
                    elif config.fps and config.style != "none" and not motion.reduced():
                        self.timer.start()
        except RuntimeError:
            pass
        return False

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, now - self.last) * 60      # in Homebrew Channel frames (60 fps)
        self.last = now
        if config.style == "hbc":
            self._step_bubbles(dt)
        elif config.style in ("rain", "storm"):
            self._step_rain(dt / 60, now)
        if self._ambient is not None:
            self._ambient.update()
        self.update()

    # ---------------------------------------------------------- bubbles
    def _step_bubbles(self, dt: float) -> None:
        w, h = self.width(), self.height()
        target = bubble_target()
        while len(self.bubbles) < target:
            self.bubbles.append(_Bubble(self.rnd, w, h))
        if len(self.bubbles) > target:
            self.bubbles.pop()
        k = look().factor
        for b in self.bubbles + self.pops:
            b.y -= b.speed * dt * k * 0.6
            b.val += b.step * dt
        for i, b in enumerate(self.bubbles):
            if b.y < -60 * k:
                self.bubbles[i] = _Bubble(self.rnd, w, h)
        self.pops = [b for b in self.pops if b.y > -60 * k]

    # ---------------------------------------------------------- rain + lightning
    def _grid(self) -> tuple[int, int, float, float]:
        from PySide6.QtGui import QFontMetricsF

        from .fonts import mono_font

        k = look().factor
        if getattr(self, "_grid_k", None) != k:
            self._grid_k = k
            self._mono = mono_font(11 * k)
            fm = QFontMetricsF(self._mono)
            self._cell = (max(4.0, fm.horizontalAdvance("M")), max(6.0, fm.height()))
        cw, ch = self._cell
        return max(1, int(self.width() / cw)), max(1, int(self.height() / ch)), cw, ch

    def _step_rain(self, seconds: float, now: float) -> None:
        """Run the terminal-rain simulation in fixed 15 ms steps, so it looks the same at any frame rate."""
        cols, rows, _cw, _ch = self._grid()
        storm = config.style == "storm"
        rnd = self.rnd
        self._sim_acc = min(self._sim_acc + seconds, STEP_S * 8)
        while self._sim_acc >= STEP_S:
            self._sim_acc -= STEP_S
            if storm and rows >= 4 and len(self.bolts) < 3 and rnd.random() < LIGHTNING_CHANCE:
                self.bolts.append(_Bolt(rnd, rnd.randint(0, rows // 5), rnd.randint(cols // 4, max(cols // 4,
                                                                                               3 * cols // 4)),
                                        rows, cols, now))
                self.flash = 1.0
            if rnd.random() < (0.5 if storm else 0.3):
                for _ in range(rnd.randint(1, max(1, cols // 8 if storm else cols // 15))):
                    self.drops.append(_Drop(rnd.randint(0, cols - 1), 0.0,
                                            rnd.uniform(0.3, 1.0 if storm else 0.6), rnd.choice(RAIN_CHARS)))
            for d in self.drops:
                d.y += d.speed
            self.drops = [d for d in self.drops if int(d.y) < rows]
        self.bolts = [b for b in self.bolts if b.update(now)]
        self.flash *= 0.86

    def _rain(self, p: QPainter, r: QRectF, light: bool, brand: QColor) -> None:
        _cols, _rows, cw, ch = self._grid()
        storm = config.style == "storm"
        if self.flash > 0.02:
            f = QColor(255, 255, 255)
            f.setAlphaF(min(0.22, 0.22 * self.flash))
            p.fillRect(r, f)
        p.setFont(self._mono)
        now = time.monotonic()
        bolt = QColor("#ffd23f") if not light else QColor("#c98a00")
        for b in self.bolts:
            for y, x, t in b.segments:
                age = (now - t) / SEGMENT_LIFESPAN
                if age > 1:
                    continue
                c = QColor(bolt)
                c.setAlphaF(1.0 - 0.55 * age)
                p.setPen(c)
                p.drawText(QPointF(x * cw, (y + 1) * ch), LIGHTNING_CHARS[2 if age < 0.33 else 1 if age < 0.66 else 0])
        rain = QColor(brand).lighter(125) if not light else QColor(brand).darker(110)
        dim, bright = QColor(rain), QColor(rain)
        dim.setAlphaF(0.45)
        bright.setAlphaF(0.95 if storm else 0.8)
        for d in self.drops:
            p.setPen(bright if storm or d.speed >= 0.8 else dim)
            p.drawText(QPointF(d.x * cw, (int(d.y) + 1) * ch), d.char)

    def pop_at(self, pos: QPointF) -> bool:
        """Pop the bubble under `pos` (window coordinates). Returns True if one popped."""
        if config.style != "hbc" or not config.pop:
            return False
        k = look().factor
        for i, b in enumerate(self.bubbles):
            c = b.pos()
            if math.hypot(pos.x() - c.x(), pos.y() - c.y()) < b.r * k * 0.8:
                for _ in range(self.rnd.randint(POP_MIN, POP_MAX)):
                    self.pops.append(_Bubble(self.rnd, 0, 0, True, (c.x(), c.y()), b))
                self.bubbles[i] = _Bubble(self.rnd, self.width(), self.height())
                self.update()
                return True
        for i, b in enumerate(self.pops):
            c = b.pos()
            if math.hypot(pos.x() - c.x(), pos.y() - c.y()) < max(6.0, b.r * k * 0.8):
                self.pops.pop(i)
                self.update()
                return True
        return False

    # ---------------------------------------------------------- painting
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        lk = look()
        light = lk.theme == "light"
        bg, bg2, brand = lk.color("bg"), lk.color("bg2"), lk.color("brand")
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, bg)
        g.setColorAt(1, bg2 if not light else bg.darker(104))
        p.fillRect(r, QBrush(g))
        t = time.monotonic() - self.t0 if (config.fps and not motion.reduced()) else 0.0
        style = config.style
        if style in ("hbc", "waves") and config.waves:
            self._waves(p, r, t, brand, light)
        if style == "hbc":
            self._bubbles(p, brand, light)
        elif style == "stars":
            self._stars(p, r, t, light, brand)
        elif style == "scanlines":
            self._scanlines(p, r, t, brand)
        elif style in ("rain", "storm"):
            self._rain(p, r, light, brand)
        elif style == "glass":
            paint_glass(p, r, t, light)
        elif style == "crt":
            paint_crt(p, r, t, brand, light)
        elif style == "sine":
            paint_sine(p, r, t, brand, light)
        elif style == "achievement":
            paint_achievement(p, r, t, brand, light)
        p.end()

    def _waves(self, p: QPainter, r: QRectF, t: float, brand: QColor, light: bool) -> None:
        k = look().factor
        base = r.height() * 0.80
        layers = ((0.10, 26, 0.0045, 0.35, 0), (0.16, 20, 0.0060, -0.50, 1.7), (0.24, 14, 0.0080, 0.75, 3.1))
        for alpha, amp, freq, speed, phase in layers:
            path = QPainterPath(QPointF(0, r.height()))
            y0 = base + (amp * 1.2) * k
            steps = max(24, int(r.width() / 24))
            for i in range(steps + 1):
                x = r.width() * i / steps
                y = y0 + amp * k * math.sin(x * freq / k + t * speed + phase) \
                    + amp * 0.4 * k * math.sin(x * freq * 2.3 / k - t * speed * 0.7 + phase)
                path.lineTo(QPointF(x, y))
            path.lineTo(QPointF(r.width(), r.height()))
            path.closeSubpath()
            c = QColor(brand)
            c.setAlphaF(alpha * (1.2 if light else 1.0))
            top = QColor(c)
            bottom = QColor(c)
            bottom.setAlphaF(min(1.0, c.alphaF() * 1.8))
            gr = QLinearGradient(0, y0 - amp * k, 0, r.height())
            gr.setColorAt(0, top)
            gr.setColorAt(1, bottom)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(gr))
            p.drawPath(path)
            edge = QColor(255, 255, 255, 70 if not light else 150)
            p.setPen(QPen(edge, max(1.0, 1.2 * k)))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

    def _bubbles(self, p: QPainter, brand: QColor, light: bool) -> None:
        k = look().factor
        tones = (brand, brand.lighter(130), QColor(255, 255, 255))
        for b in self.bubbles + self.pops:
            c = b.pos()
            rad = b.r * k
            tone = QColor(tones[b.tone])
            body = QRadialGradient(QPointF(c.x() - rad * 0.35, c.y() - rad * 0.35), rad * 1.3)
            inner, rim = QColor(tone), QColor(tone)
            inner.setAlphaF(0.06 if not light else 0.10)
            rim.setAlphaF(0.32 if not light else 0.45)
            body.setColorAt(0, inner)
            body.setColorAt(0.75, inner)
            body.setColorAt(1, rim)
            p.setPen(QPen(QColor(255, 255, 255, 110 if not light else 200), max(1.0, rad * 0.05)))
            p.setBrush(QBrush(body))
            p.drawEllipse(c, rad, rad)
            shine = QColor(255, 255, 255, 170 if not light else 230)
            p.setPen(Qt.NoPen)
            p.setBrush(shine)
            p.drawEllipse(QPointF(c.x() - rad * 0.38, c.y() - rad * 0.42), rad * 0.22, rad * 0.14)

    def _stars(self, p: QPainter, r: QRectF, t: float, light: bool, brand: QColor) -> None:
        p.setPen(Qt.NoPen)
        k = look().factor
        for x, y, s, ph in self.stars:
            a = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 1.3 + ph))
            c = QColor(brand) if light else QColor(255, 255, 255)
            c.setAlphaF(a * (0.55 if light else 0.8))
            p.setBrush(c)
            p.drawEllipse(QPointF(x * r.width(), y * r.height() * 0.85), s * k, s * k)

    def _scanlines(self, p: QPainter, r: QRectF, t: float, brand: QColor) -> None:
        c = QColor(brand)
        c.setAlphaF(0.05)
        p.setPen(QPen(c, 1))
        gap = max(3, look().px(4))
        y = 0
        while y < r.height():
            p.drawLine(QPointF(0, y), QPointF(r.width(), y))
            y += gap
        band = (t * 0.12) % 1.3 - 0.15
        g = QLinearGradient(0, (band - 0.08) * r.height(), 0, (band + 0.08) * r.height())
        glow = QColor(brand)
        glow.setAlphaF(0.07)
        clear = QColor(brand)
        clear.setAlphaF(0.0)
        g.setColorAt(0, clear)
        g.setColorAt(0.5, glow)
        g.setColorAt(1, clear)
        p.fillRect(r, QBrush(g))


# --------------------------------------------------------------------------- #
# Liquid glass scene (Margarita-the-solid) and CRT terminal (macktropolis)
# --------------------------------------------------------------------------- #
# blob: size px, inner -> outer colour, where its centre sits (fn of w, h, size), seconds, delay
GLASS_BLOBS = (
    (700, "#5ee7df", "#3b82f6", lambda w, h, s: (-150 + s / 2, -200 + s / 2), 22.0, 0.0),
    (600, "#b490f5", "#ec4899", lambda w, h, s: (w + 100 - s / 2, h + 200 - s / 2), 17.0, -8.0),
    (400, "#ffd27f", "#f7a8c4", lambda w, h, s: (w * 0.5 + s / 2, h * 0.4 + s / 2), 25.0, -13.0),
)
# blob-drift: translate (px) and scale at 0 / 33 / 66 / 100 %
DRIFT = ((0.0, 0.0, 0.0, 1.0), (0.33, 60.0, -40.0, 1.08), (0.66, -40.0, 60.0, 0.94), (1.0, 30.0, 30.0, 1.04))


def _smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def drift(t: float, seconds: float, delay: float = 0.0) -> tuple[float, float, float]:
    """(dx, dy, scale) of a blob at time t: blob-drift played forwards then backwards (alternate), eased
    in and out at every keyframe, so it never changes direction with a jolt."""
    q = ((t - delay) / seconds) % 2.0
    if q > 1.0:
        q = 2.0 - q
    for (a, *va), (b, *vb) in zip(DRIFT, DRIFT[1:]):
        if a <= q <= b:
            k = _smooth((q - a) / (b - a))
            return tuple(x + (y - x) * k for x, y in zip(va, vb))
    return DRIFT[-1][1:]


def paint_glass(p: QPainter, r: QRectF, t: float, light: bool) -> None:
    k = look().factor
    w, h = r.width(), r.height()
    p.setPen(Qt.NoPen)
    for size, c1, c2, where, secs, delay in GLASS_BLOBS:
        dx, dy, sc = drift(t, secs, delay)
        cx, cy = where(w / k, h / k, size)
        rad = size / 2 * sc * k
        blur = 80 * k
        ctr = QPointF(r.left() + (cx + dx) * k, r.top() + (cy + dy) * k)
        g = QRadialGradient(ctr, rad + blur)
        op = 0.30 if light else 0.55
        inner, outer = QColor(c1), QColor(c2)
        inner.setAlphaF(op)
        outer.setAlphaF(op * 0.9)
        edge = QColor(c2)
        edge.setAlphaF(0.0)
        g.setColorAt(0.0, inner)
        g.setColorAt(max(0.05, (rad - blur) / (rad + blur)), outer)
        g.setColorAt(1.0, edge)
        p.setBrush(QBrush(g))
        p.drawEllipse(ctr, rad + blur, rad + blur)


def flicker_noise(t: float, rate: float = 9.0) -> float:
    """Smooth value noise in 0..1: random targets `rate` times a second, joined with an S-curve."""
    i = math.floor(t * rate)
    f = t * rate - i

    def at(n: int) -> float:
        return random.Random(n * 7919 + 17).random()

    return at(i) + (at(i + 1) - at(i)) * _smooth(f)


_TILES: dict = {}


def scanline_brush(strength: float, light: bool) -> QBrush:
    """The pen's overlay as a 6 x 3 px tile: a dark half-line every 3 px, and a faint red / green / blue
    column every 6 px."""
    key = (round(strength, 3), light)
    if key not in _TILES:
        pm = QPixmap(6, 3)
        pm.fill(Qt.transparent)
        q = QPainter(pm)
        dark = QColor(255, 255, 255) if light else QColor(16, 16, 16)
        dark.setAlphaF(strength)
        q.fillRect(QRectF(0, 0, 6, 1.5), dark)
        soft = QColor(dark)
        soft.setAlphaF(strength * 0.2)
        q.fillRect(QRectF(0, 1.5, 6, 1.5), soft)
        for x, (rr, gg, bb, a) in enumerate(((255, 0, 0, 0.03), (0, 255, 0, 0.02), (0, 0, 255, 0.03))):
            col = QColor(rr, gg, bb)
            col.setAlphaF(a * 2)
            q.fillRect(QRectF(x * 2, 0, 2, 3), col)
        q.end()
        _TILES[key] = QBrush(pm)
    return _TILES[key]


CRT_ROLL_S = 10.0          # the pen's scanline: grows down the screen over 10 s


def paint_crt(p: QPainter, r: QRectF, t: float, brand: QColor, light: bool) -> None:
    w, h = r.width(), r.height()
    glow = QRadialGradient(r.center(), max(w, h) * 0.7)          # phosphor glow, darker at the edges
    c = QColor(brand)
    c.setAlphaF(0.10 if not light else 0.06)
    clear = QColor(brand)
    clear.setAlphaF(0.0)
    edge = QColor(0, 0, 0)
    edge.setAlphaF(0.35 if not light else 0.08)
    glow.setColorAt(0.0, c)
    glow.setColorAt(0.6, clear)
    glow.setColorAt(1.0, edge)
    p.fillRect(r, QBrush(glow))
    q = (t / CRT_ROLL_S) % 1.0                                    # the rolling glow
    band = h * _smooth(q)
    if band > 2:
        g = QLinearGradient(0, r.top(), 0, r.top() + band)
        mid = QColor(brand)
        mid.setAlphaF(0.07 * (1 - q * 0.5))
        g.setColorAt(0.0, clear)
        g.setColorAt(0.5, mid)
        g.setColorAt(1.0, clear)
        p.fillRect(QRectF(r.left(), r.top(), w, band), QBrush(g))
    p.fillRect(r, scanline_brush(0.30 if not light else 0.10, light))
    f = QColor(16, 16, 16) if not light else QColor(255, 255, 255)   # flicker, smoothed
    f.setAlphaF(0.03 + 0.07 * flicker_noise(t))
    p.fillRect(r, f)


def sine_y(x: float, t: float, k: float = 1.0, height: float = 600.0) -> float:
    """rgbjoy's wave: y = H/2 + 60 sin((x + tick) / 200), tick = 4 px per 60 fps frame."""
    return height / 2 + 60 * k * math.sin((x + t * 240 * k) / (200 * k))


def paint_sine(p: QPainter, r: QRectF, t: float, brand: QColor, light: bool) -> None:
    k = look().factor
    w, h = r.width(), r.height()
    for layer, (alpha, dt, scale) in enumerate(((0.10, -1.7, 0.7), (0.28, 0.0, 1.0))):
        path = QPainterPath(QPointF(r.left(), r.bottom()))
        steps = max(32, int(w / (6 * k)))
        for i in range(steps + 1):
            x = w * i / steps
            y = h * (0.06 * (1 - layer)) + sine_y(x, (t + dt) * (0.8 if layer == 0 else 1.0), k * scale, h)
            path.lineTo(QPointF(r.left() + x, r.top() + y))
        path.lineTo(QPointF(r.right(), r.bottom()))
        path.closeSubpath()
        g = QLinearGradient(0, r.top() + h / 2 - 60 * k, 0, r.bottom())
        top, bottom = QColor(brand), QColor(brand)
        top.setAlphaF(alpha * (1.3 if light else 1.0))
        bottom.setAlphaF(alpha * 0.25)
        g.setColorAt(0, top)
        g.setColorAt(1, bottom)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        if layer == 1:
            edge = QColor(brand).lighter(140) if not light else QColor(brand)
            edge.setAlphaF(0.45)
            p.setPen(QPen(edge, max(1.0, 1.5 * k)))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)


# djekl's loader circles: duration (s) and delay (s); each grows in its first 10 %, holds, shrinks in the last
ACH_RINGS = ((10.0, 0.0), (9.5, 0.25), (9.0, 0.5), (8.5, 0.75), (8.0, 1.0))
ACH_CYCLE = 11.5


def ring_scale(t: float, duration: float, delay: float) -> float:
    q = ((t % ACH_CYCLE) - delay) / duration
    if q <= 0 or q >= 1:
        return 0.0
    if q < 0.1:
        return _smooth(q / 0.1)
    if q > 0.9:
        return _smooth((1 - q) / 0.1)
    return 1.0


def paint_achievement(p: QPainter, r: QRectF, t: float, brand: QColor, light: bool) -> None:
    ctr = QPointF(r.center().x(), r.top() + r.height() * 0.62)
    big = max(r.width(), r.height()) * 0.42
    shades = (brand.lighter(115), brand, brand.darker(135), brand, brand.lighter(115))
    p.setPen(Qt.NoPen)
    for i, ((dur, delay), col) in enumerate(zip(ACH_RINGS, shades)):
        k = ring_scale(t, dur, delay)
        if k <= 0.001:
            continue
        c = QColor(col)
        c.setAlphaF((0.10 if not light else 0.14) + 0.03 * i)
        rad = big * (1 - 0.16 * i) * k
        g = QRadialGradient(ctr, rad)
        edge = QColor(c)
        edge.setAlphaF(c.alphaF() * 0.35)
        g.setColorAt(0, c)
        g.setColorAt(0.85, c)
        g.setColorAt(1, edge)
        p.setBrush(QBrush(g))
        p.drawEllipse(ctr, rad, rad)


class BackdropPreview(QWidget):
    """A small live sample of the glass / CRT / sine / achievement backgrounds, for the Animation gallery."""

    def __init__(self, style: str, parent=None, height: int = 110):
        super().__init__(parent)
        self.style = style
        self.t0 = time.monotonic()
        self.setMinimumHeight(look().px(height))
        self._timer = motion.frame_timer(self, self.update)

    def showEvent(self, e) -> None:
        if not motion.reduced():
            self._timer.setInterval(motion.frame_ms())
            self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, look().px(10), look().px(10))
        p.setClipPath(path)
        lk = look()
        light = lk.theme == "light"
        p.fillRect(r, lk.color("bg"))
        t = 0.0 if motion.reduced() else time.monotonic() - self.t0
        if self.style == "glass":
            p.save()
            p.scale(0.35, 0.35)                     # the blobs are window-sized; show the whole scene
            paint_glass(p, QRectF(0, 0, r.width() / 0.35, r.height() / 0.35), t + 6, light)
            p.restore()
        elif self.style == "sine":
            paint_sine(p, r, t, lk.color("brand"), light)
        elif self.style == "achievement":
            paint_achievement(p, r, t * 1.5, lk.color("brand"), light)
        elif self.style == "crt":
            paint_crt(p, r, t * 2.5, lk.color("brand"), light)
            p.setPen(lk.color("brand"))
            from .fonts import mono_font

            p.setFont(mono_font(11 * lk.factor))
            p.drawText(r.adjusted(lk.px(10), lk.px(8), 0, 0), Qt.AlignLeft | Qt.AlignTop,
                       "HEROS v 1.0.0\n> loading mods" + ("_" if (t % 1.0) < 0.5 else " "))
        p.end()


class CrtOverlay(QWidget):
    """Scanlines over the whole window, with a soft line rolling down it (Settings -> CRT overlay).
    Mouse clicks go straight through; only the strip the line moves through is repainted each frame."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.host = host
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.t0 = time.monotonic()
        self.line_y = -100.0
        self._timer = motion.frame_timer(self, self._tick)
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.show()
        self.raise_()
        if not motion.reduced():
            self._timer.start()

    def _band(self, y: float) -> QRectF:
        k = look().factor
        return QRectF(0, y - 40 * k, self.width(), 48 * k)

    def _tick(self) -> None:
        t = time.monotonic() - self.t0
        old = self._band(self.line_y)
        self.line_y = self.height() * ((t / 7.0) % 1.15) - 20
        self.update(old.united(self._band(self.line_y)).toAlignedRect())

    def eventFilter(self, obj, ev) -> bool:
        try:
            if obj is self.host:
                if ev.type() == QEvent.Resize:
                    self.setGeometry(self.host.rect())
                elif ev.type() == QEvent.ChildAdded:
                    QTimer.singleShot(0, self._top)
        except RuntimeError:
            pass
        return False

    def _top(self) -> None:
        try:
            self.raise_()
        except RuntimeError:
            pass

    def stop(self) -> None:
        try:
            self._timer.stop()
            self.host.removeEventFilter(self)
            self.hide()
            self.deleteLater()
        except RuntimeError:
            pass

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        lk = look()
        light = lk.theme == "light"
        p.fillRect(e.rect(), scanline_brush(0.16 if not light else 0.06, light))
        band = self._band(self.line_y)
        g = QLinearGradient(0, band.top(), 0, band.bottom())
        c = QColor(lk.color("brand"))
        clear = QColor(c)
        clear.setAlphaF(0.0)
        c.setAlphaF(0.06)
        g.setColorAt(0.0, clear)
        g.setColorAt(0.85, c)
        g.setColorAt(1.0, clear)
        p.fillRect(band, QBrush(g))
        p.end()


class PopHook(QObject):
    """Clicking empty space over a bubble pops it (the backdrop itself sits under every widget)."""

    def __init__(self, backdrop: Backdrop):
        super().__init__(backdrop)
        self.backdrop = backdrop

    def eventFilter(self, obj, ev) -> bool:
        try:
            if ev.type() == QEvent.MouseButtonPress and config.style == "hbc" and config.pop \
                    and isinstance(obj, QWidget) and obj.window() is self.backdrop.window():
                gp = ev.globalPosition().toPoint()
                self.backdrop.pop_at(QPointF(self.backdrop.mapFromGlobal(gp)))
        except (RuntimeError, AttributeError):
            pass
        return False
