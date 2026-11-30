"""Loading animations and the liquid progress bubble (Settings -> Motion & effects, Animation gallery).

Rewritten from five CodePen pens (CodePen public pens are MIT licensed) as Qt painting. Every frame is
worked out from the clock, at the app's frame rate, so they run smoothly at any fps:

  Loading Animations - Gallery, by ash1198 (codepen.io/ash1198/pen/XJXVqMK): the 24 loaders below, with its
      size and speed controls.
  Device transformation loader, by jkantner (codepen.io/jkantner/pen/mdgejxq): "device" - a monitor that
      bounces, turns into a phone, then a tablet and back. Same keyframes and cubic-bezier timings.
  Progress bubble, by June Hanabi / junebug12851 (codepen.io/junebug12851/pen/mJZNqN): LiquidGauge - a
      bubble of rotating "water" that fills to the value, red -> orange -> green, with a glare. Here the
      colour blends instead of switching, and the level glides on a spring-like ease.
  Liquid Glass UI kit, by Margarita-the-solid (codepen.io/Margarita-the-solid/pen/NPRPBjd): "liquid" - its
      liquid-morph blob with the refraction highlight (its drifting background blobs are in backdrop.py).
  HEROS terminal, by macktropolis (codepen.io/macktropolis/pen/vNMRpK): the CRT background, overlay and
      page reveal live in backdrop.py and transitions.py.
  SVG text wave loading, by web-tiki (codepen.io/web-tiki/pen/YNKMpB): "textwave" - LOADING filled with a
      rolling wave (40-unit wavelength, moving one wavelength every 1.5 s) over a faint copy of the word.
  Fallout SVG roulette loader, by Adam Harrington (codepen.io/adamdharrington/pen/gvdjoP): "roulette" - the
      winged Fallout badge with a roulette wheel turning backwards once every 6 s and the ball going round
      the other way every 3 s, in its yellow / browns. Drawn here from shapes, not the pen's SVG paths.
  Glowing dots, by gravyraveydavey (codepen.io/gravyraveydavey/pen/rymqoB): "glowdots" - six glowing dots
      on a hexagon, every other one pulsing 100% <-> 50% each 0.4 s, the whole set fading in and out.
  Saving / saved, by borntofrappe (codepen.io/borntofrappe/pen/rNxmORz): "pencil" - a pencil writing three
      lines in a circle; as a saved check, the circle pops and a check springs in.

The last three also come as progress (lit pockets / dots / lines written so far) and saved-check versions,
for the save overlay (Settings -> Motion & effects).
"""
from __future__ import annotations

import math
import time
from typing import Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen, \
    QRadialGradient
from PySide6.QtWidgets import QWidget

from . import motion
from .look import look

LOADERS = {
    "Typing dots": "typing", "Spinner": "spinner", "Dual ring": "dualring", "Dots pulse": "dotspulse",
    "Dots bounce": "dotsbounce", "Indeterminate bar": "bar", "Bar stripes": "stripes", "Ripple": "ripple",
    "Pulse": "pulse", "Ring dash": "ringdash", "Infinity": "infinity", "Hourglass": "hourglass",
    "Radar sweep": "radar", "Equalizer": "equalizer", "Tiles 3×3": "tiles", "Coil": "coil", "Comet": "comet",
    "Arc spinner": "arc", "Skeleton line": "skelline", "Skeleton card": "skelcard", "Wave": "wave",
    "Flip 3D": "flip", "Triangle spin": "triangle", "Orbit": "orbit",
    "Device morph (jkantner)": "device", "Liquid glass blob": "liquid", "Progress bubble": "bubble",
    "Text wave (LOADING)": "textwave", "Fallout roulette": "roulette", "Glowing dots": "glowdots",
    "Pencil writing": "pencil",
}
PROGRESS = {"Ring": "ring", "Liquid bubble (junebug)": "bubble", "Fallout roulette": "roulette",
            "Glowing dots": "glowdots", "Pencil writing (borntofrappe)": "pencil"}
CHECKS = {"Circle check": "circle", "Pencil → check (borntofrappe)": "pencil", "Fallout badge": "roulette",
          "Glowing dots → check": "glowdots"}
SPEEDS = {"Slow (0.5×)": 0.5, "Relaxed (0.75×)": 0.75, "Normal": 1.0, "Quick (1.5×)": 1.5, "Fast (2×)": 2.0}
SIZES = {"Small": 0.8, "Normal": 1.0, "Large": 1.3, "Huge": 1.7}

# width / height of the box each one draws in (the rest are square)
ASPECT = {"typing": 2.6, "bar": 3.2, "stripes": 3.2, "infinity": 1.8, "equalizer": 1.3, "skelline": 3.2,
          "skelcard": 2.4, "wave": 2.2, "dotspulse": 2.4, "dotsbounce": 2.4, "textwave": 5.0, "roulette": 2.4}


class Config:
    style = "typing"
    speed = 1.0
    size = 1.0
    progress = "ring"
    check = "circle"


config = Config()


def configure(style: str = "typing", speed: float = 1.0, size: float = 1.0, progress: str = "ring",
              check: str = "circle") -> None:
    config.style = style if style in LOADERS.values() else "typing"
    try:
        config.speed = max(0.25, min(3.0, float(speed)))
    except (TypeError, ValueError):
        config.speed = 1.0
    try:
        config.size = max(0.5, min(2.5, float(size)))
    except (TypeError, ValueError):
        config.size = 1.0
    config.progress = progress if progress in PROGRESS.values() else "ring"
    config.check = check if check in CHECKS.values() else "circle"


# --------------------------------------------------------------------------- #
# small maths (kept free of Qt so they can be tested)
# --------------------------------------------------------------------------- #
def smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def smoother(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * x * (x * (x * 6 - 15) + 10)


def wave01(t: float) -> float:
    """0 -> 1 -> 0 once per unit of t, with no corners (a cosine)."""
    return 0.5 - 0.5 * math.cos(t * 2 * math.pi)


def lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def mix(c1: QColor, c2: QColor, k: float) -> QColor:
    k = max(0.0, min(1.0, k))
    return QColor.fromRgbF(lerp(c1.redF(), c2.redF(), k), lerp(c1.greenF(), c2.greenF(), k),
                           lerp(c1.blueF(), c2.blueF(), k), lerp(c1.alphaF(), c2.alphaF(), k))


def alpha(c: QColor, a: float) -> QColor:
    c = QColor(c)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def ring_dash(p: float) -> tuple[float, float]:
    """Ring dash: (start, end) of the arc in degrees within one cycle. The head runs ahead, the tail catches
    up, and they meet at both ends of the cycle, so the next cycle carries on with no jump."""
    head = 300 * smoother(p / 0.6)
    tail = 300 * smoother((p - 0.4) / 0.6)
    return tail, head


# ---- keyframes (CSS @keyframes, per property, each segment with its own timing function) ---------------- #
_EASES: dict = {}


def _ease(name: Optional[str]) -> Callable[[float], float]:
    from .transitions import cubic_bezier

    if name not in _EASES:
        _EASES[name] = {"in": cubic_bezier(0.33, 0, 0.67, 0), "out": cubic_bezier(0.33, 1, 0.67, 1),
                        "inout": cubic_bezier(0.65, 0, 0.35, 1)}.get(name, lambda p: p)
    return _EASES[name]


def keyframe_value(frames: list, prop: str, base: float, pct: float) -> float:
    """Value of `prop` at `pct` (0..100). frames: [(pct, {prop: value}, timing)], timing = in | out |
    step-start | step-end | None (linear). Like CSS, a keyframe that doesn't name the property is skipped,
    and 0 / 100 fall back to the element's own value."""
    pts = [(at, vals[prop], timing) for at, vals, timing in frames if prop in vals]
    if not pts or pts[0][0] > 0:
        pts.insert(0, (0.0, base, None))
    if pts[-1][0] < 100:
        pts.append((100.0, base, None))
    for (a, va, timing), (b, vb, _t) in zip(pts, pts[1:]):
        if a <= pct <= b:
            if b <= a:
                return vb
            k = (pct - a) / (b - a)
            if timing == "step-start":
                return vb if k > 0 else va
            if timing == "step-end":
                return va if k < 1 else vb
            if prop == "vis":                    # visibility: visible while either end is visible
                if k >= 1:
                    return vb
                return va if va == vb else (1.0 if max(va, vb) > 0 else 0.0)
            return lerp(va, vb, _ease(timing)(k))
    return pts[-1][1]


# jkantner's "device" loader, in em (the box is 4em square). base values, then keyframes.
_IN, _OUT = "in", "out"
DEVICE = {
    "a": ({"left": 0, "top": 0, "w": 4, "h": 2.5, "ty": 0, "vis": 1}, [
        (0, {"left": 0, "w": 4, "h": 2.5, "ty": 0}, _IN), (12.5, {"left": 0, "w": 4, "h": 2.5, "ty": 1.5}, _OUT),
        (25, {"left": 0, "w": 4, "h": 2.5, "ty": 0.375}, _IN), (37.5, {"left": 0, "w": 4, "h": 2.5, "ty": 1.5}, _OUT),
        (50, {"left": 1, "w": 2, "h": 3, "ty": 0.125}, _IN), (62.5, {"left": 1, "w": 2, "h": 3, "ty": 1}, _OUT),
        (75, {"left": 1, "w": 2, "h": 2, "ty": 0.625}, _IN), (87.5, {"left": 1, "w": 2, "h": 2, "ty": 1.375}, _OUT),
        (100, {"left": 0, "w": 4, "h": 2.5, "ty": 0}, None)]),
    "a1": ({"left": 1.5, "top": 2.25, "w": 1, "h": 0.25, "ty": 0, "vis": 0}, [
        (0, {"left": 1.5, "w": 1, "ty": 0, "vis": 0}, "step-end"), (12.5, {"left": 1.5, "w": 1, "ty": 0, "vis": 1}, _OUT),
        (25, {"left": 1.5, "w": 1, "ty": -0.5, "vis": 1}, _OUT), (37.5, {"left": 1.5, "w": 1, "ty": -0.5, "vis": 1}, _OUT),
        (50, {"left": 0.875, "w": 0.25, "ty": 0, "vis": 1}, _OUT), (62.5, {"left": 0.875, "w": 0.25, "ty": 0, "vis": 1}, _OUT),
        (75, {"left": 0.875, "w": 0.25, "ty": -0.5, "vis": 0}, _OUT),
        (100, {"left": 0.875, "w": 0.25, "ty": -0.5, "vis": 0}, None)]),
    "a2": ({"top": 0.625, "w": 0.25, "h": 0.75, "tx": 0, "ty": 0, "vis": 0}, [
        (0, {"tx": 0, "ty": 0.375, "vis": 0}, "step-end"), (62.5, {"tx": 0, "ty": 0.375, "vis": 1}, _OUT),
        (75, {"tx": 0.375, "ty": 0, "vis": 1}, _OUT), (87.5, {"tx": 0.375, "ty": 0, "vis": 1}, _OUT),
        (100, {"tx": 0, "ty": 0.25, "vis": 1}, None)]),
    "b": ({"left": 1.875, "top": 2.25, "w": 0.25, "h": 1, "ty": 0, "vis": 1}, [
        (0, {"ty": 0, "vis": 1}, _IN), (10, {"ty": 0.75, "vis": 1}, "step-start"),
        (12.5, {"ty": 0.75, "vis": 1}, "step-start"), (25, {"ty": 0.75, "vis": 0}, "step-start"),
        (87.5, {"ty": 0.75, "vis": 0}, _OUT), (100, {"ty": 0, "vis": 1}, None)]),
    "c": ({"left": 1, "top": 3, "w": 2, "h": 0.25, "ty": 0, "vis": 1}, [
        (0, {"ty": 0, "vis": 1, "w": 2, "left": 1}, _IN), (10, {"ty": 0.75, "vis": 1, "w": 2}, "step-start"),
        (12.5, {"ty": 0.75, "vis": 1, "w": 2}, "step-start"),
        (25, {"left": 1, "w": 2, "ty": 0.75, "vis": 0}, "step-start"),
        (87.5, {"left": 1.5, "w": 1, "ty": 0.75, "vis": 0}, _OUT), (100, {"ty": 0, "vis": 1, "w": 2, "left": 1}, None)]),
    "d": ({"left": 1.25, "top": 0.75, "w": 1.5, "h": 0.875, "ty": 0, "vis": 0}, [
        (0, {"ty": 0.25, "vis": 0}, "step-end"), (62.5, {"ty": 0.25, "vis": 1}, _OUT), (75, {"ty": -0.75}, _IN),
        (87.5, {"ty": 0}, _OUT), (100, {"ty": -0.75}, None)]),
    "e": ({"left": 1.25, "top": 1.625, "w": 1.5, "h": 0.875, "ty": 0, "vis": 0}, [
        (0, {"ty": 1.5, "vis": 0}, "step-end"), (62.5, {"ty": 1.5, "vis": 1}, _OUT), (75, {"ty": 0.75}, _IN),
        (87.5, {"ty": 1.5}, _OUT), (100, {"ty": 0}, None)]),
    "f": ({"left": 1, "top": 3.75, "w": 2, "h": 0.25, "op": 0.5, "blur": 0.375}, [
        (0, {"blur": 0.375}, _IN), (12.5, {"blur": 0.1875, "op": 0.5}, _OUT), (25, {"blur": 0.375, "op": 0}, None),
        (100, {"blur": 0.375, "op": 0}, None)]),
    "g": ({"left": 0, "top": 3.75, "w": 4, "h": 0.25, "op": 0, "blur": 0.375}, [
        (0, {"op": 0, "blur": 0.1875}, _OUT), (12.5, {"op": 0, "blur": 0.1875}, _OUT),
        (25, {"op": 0.5, "blur": 0.375}, _IN), (37.5, {"op": 0.5, "blur": 0.1875, "left": 0, "w": 4}, _OUT),
        (50, {"op": 0.5, "blur": 0.375, "left": 1, "w": 2}, _IN), (62.5, {"op": 0.5, "blur": 0.1875, "left": 1, "w": 2}, _OUT),
        (75, {"op": 0.5, "blur": 0.375, "left": 1, "w": 2}, _IN), (87.5, {"op": 0.5, "blur": 0.1875, "left": 1, "w": 2}, _OUT),
        (100, {"op": 0.5, "blur": 0.375, "left": 1, "w": 2}, None)]),
}
DEVICE_SECONDS = 3.0


def device_state(part: str, pct: float) -> dict:
    base, frames = DEVICE[part]
    return {k: keyframe_value(frames, k, v, pct) for k, v in base.items()}


# Margarita-the-solid's liquid-morph: border-radius "h1 h2 h3 h4 / v1 v2 v3 v4" in % at 0 / 25 / 50 / 75 %
MORPH = [
    (60, 40, 30, 70, 60, 30, 70, 40),
    (30, 60, 70, 40, 50, 60, 30, 60),
    (50, 60, 30, 60, 40, 40, 70, 60),
    (60, 40, 60, 30, 60, 70, 40, 50),
]


def morph_radii(p: float) -> tuple:
    """The blob's eight radii at p (0..1, looping), eased between keyframes so it never jerks."""
    p = (p % 1.0) * len(MORPH)
    i = int(p) % len(MORPH)
    a, b = MORPH[i], MORPH[(i + 1) % len(MORPH)]
    k = smooth(p - int(p))
    return tuple(lerp(x, y, k) for x, y in zip(a, b))


def gauge_color(value: float) -> QColor:
    """junebug's bubble: red when low, orange in the middle, green when nearly done (blended, not stepped)."""
    red, orange, green = QColor("#e74c3c"), QColor("#f39c12"), QColor("#2ecc71")
    v = max(0.0, min(100.0, value)) / 100
    if v < 0.5:
        return mix(red, orange, smooth((v - 0.2) / 0.3))
    return mix(orange, green, smooth((v - 0.55) / 0.3))


# --------------------------------------------------------------------------- #
# painting: one function per loader. r = the box, t = seconds (already scaled by speed), c = colour
# --------------------------------------------------------------------------- #
def _pen(c: QColor, w: float, cap=Qt.RoundCap) -> QPen:
    return QPen(c, max(1.0, w), Qt.SolidLine, cap)


def _sq(r: QRectF) -> QRectF:
    s = min(r.width(), r.height())
    return QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s)


def _spinner(p, r, t, c, lk):
    s = _sq(r)
    w = s.width() * 0.11
    a = s.adjusted(w, w, -w, -w)
    p.setPen(_pen(alpha(c, 0.18), w))
    p.drawEllipse(a)
    p.setPen(_pen(c, w))
    p.drawArc(a, int((90 - t / 0.8 * 360) * 16), -90 * 16)


def _dualring(p, r, t, c, lk):
    s = _sq(r)
    w = s.width() * 0.09
    a = s.adjusted(w, w, -w, -w)
    ang = t / 1.1 * 360
    p.setPen(_pen(c, w))
    for off in (0, 180):
        p.drawArc(a, int((45 - ang + off) * 16), -90 * 16)
    b = s.adjusted(s.width() * 0.3, s.width() * 0.3, -s.width() * 0.3, -s.width() * 0.3)
    p.setPen(_pen(alpha(c, 0.55), w * 0.8))
    for off in (90, 270):
        p.drawArc(b, int((45 + ang * 1.4 + off) * 16), -90 * 16)


def _dots(r, n=3):
    d = min(r.height(), r.width() / (n * 1.9))
    gap = (r.width() - n * d) / (n + 1)
    return d, [QPointF(r.left() + gap * (i + 1) + d * (i + 0.5), r.center().y()) for i in range(n)]


def _dotspulse(p, r, t, c, lk):
    d, pts = _dots(r)
    p.setPen(Qt.NoPen)
    for i, pt in enumerate(pts):
        k = wave01(t / 1.2 - i * 0.16)
        p.setBrush(alpha(c, 0.3 + 0.7 * k))
        rad = d / 2 * (0.6 + 0.4 * k)
        p.drawEllipse(pt, rad, rad)


def _dotsbounce(p, r, t, c, lk):
    d, pts = _dots(r)
    d *= 0.8
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    for i, pt in enumerate(pts):
        ph = (t / 0.9 - i * 0.14) % 1.0
        h = math.sin(ph * math.pi) ** 1.6              # a smooth hop with a soft landing
        squash = 1 + 0.18 * max(0.0, 1 - ph * 8) + 0.18 * max(0.0, ph * 8 - 7)
        p.drawEllipse(QPointF(pt.x(), pt.y() + r.height() * 0.18 - h * r.height() * 0.42),
                      d / 2 * squash, d / 2 / squash)


def _track(p, r, c):
    h = min(r.height() * 0.32, r.width() * 0.1)
    bar = QRectF(r.left(), r.center().y() - h / 2, r.width(), h)
    p.setPen(Qt.NoPen)
    p.setBrush(alpha(c, 0.18))
    p.drawRoundedRect(bar, h / 2, h / 2)
    return bar


def _bar(p, r, t, c, lk):
    bar = _track(p, r, c)
    path = QPainterPath()
    path.addRoundedRect(bar, bar.height() / 2, bar.height() / 2)
    p.save()
    p.setClipPath(path)
    ph = (t / 1.5) % 1.0
    x0 = lerp(-0.45, 1.05, smoother(ph))           # glides across, slowing in and out
    w = 0.25 + 0.2 * math.sin(ph * math.pi)          # stretches mid-flight
    seg = QRectF(bar.left() + bar.width() * x0, bar.top(), bar.width() * w, bar.height())
    g = QLinearGradient(seg.topLeft(), seg.topRight())
    g.setColorAt(0, alpha(c, 0.4))
    g.setColorAt(0.5, c)
    g.setColorAt(1, alpha(c, 0.4))
    p.setBrush(QBrush(g))
    p.drawRoundedRect(seg, bar.height() / 2, bar.height() / 2)
    p.restore()


def _stripes(p, r, t, c, lk):
    bar = _track(p, r, c)
    path = QPainterPath()
    path.addRoundedRect(bar, bar.height() / 2, bar.height() / 2)
    p.save()
    p.setClipPath(path)
    p.fillRect(bar, alpha(c, 0.75))
    sw = bar.height() * 1.1
    off = (t / 0.9 % 1.0) * sw * 2
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 70))
    x = bar.left() - bar.height() - sw * 2 + off
    while x < bar.right() + sw:
        poly = QPainterPath(QPointF(x, bar.bottom()))
        poly.lineTo(x + sw, bar.bottom())
        poly.lineTo(x + sw + bar.height(), bar.top())
        poly.lineTo(x + bar.height(), bar.top())
        poly.closeSubpath()
        p.drawPath(poly)
        x += sw * 2
    p.restore()


def _ripple(p, r, t, c, lk):
    s = _sq(r)
    p.setBrush(Qt.NoBrush)
    for i in range(2):
        ph = (t / 1.4 - i * 0.5) % 1.0
        k = 1 - (1 - ph) ** 3                         # ease-out growth
        rad = s.width() / 2 * k
        p.setPen(_pen(alpha(c, (1 - ph) ** 1.5), s.width() * 0.06 * (1 - 0.5 * ph)))
        p.drawEllipse(s.center(), rad, rad)


def _pulse(p, r, t, c, lk):
    s = _sq(r)
    ph = (t / 1.2) % 1.0
    p.setPen(Qt.NoPen)
    k = 1 - (1 - ph) ** 2
    p.setBrush(alpha(c, 0.55 * (1 - ph)))
    p.drawEllipse(s.center(), s.width() / 2 * k, s.width() / 2 * k)
    core = s.width() * (0.2 + 0.04 * wave01(t / 1.2))
    p.setBrush(c)
    p.drawEllipse(s.center(), core, core)


def _ringdash(p, r, t, c, lk):
    s = _sq(r)
    w = s.width() * 0.1
    a = s.adjusted(w, w, -w, -w)
    period = 1.4
    n, ph = divmod(t / period, 1.0)
    start, end = ring_dash(ph)
    base = n * 300 + t / 2.2 * 360
    span = max(6.0, end - start)
    p.setPen(_pen(c, w))
    p.drawArc(a, int((90 - base - start) * 16), int(-span * 16))


def _infinity_pt(r, u):
    return QPointF(r.center().x() + math.cos(u) * r.width() * 0.44,
                   r.center().y() + math.sin(u) * math.cos(u) * r.height() * 0.8)


def _infinity(p, r, t, c, lk):
    path = QPainterPath(_infinity_pt(r, 0))
    for i in range(1, 81):
        path.lineTo(_infinity_pt(r, i / 80 * 2 * math.pi))
    w = r.height() * 0.11
    p.setPen(_pen(alpha(c, 0.18), w))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    head = t / 1.8 * 2 * math.pi
    p.setPen(Qt.NoPen)
    for i in range(18):
        u = head - i * 0.09
        p.setBrush(alpha(c, (1 - i / 18) ** 1.4))
        rad = w * 0.55 * (1 - i / 30)
        p.drawEllipse(_infinity_pt(r, u), rad, rad)


def _hourglass(p, r, t, c, lk):
    s = _sq(r)
    period = 2.4
    ph = (t / period) % 1.0
    flip = smoother((ph - 0.78) / 0.22)               # turns over at the end of each cycle
    sand = smooth(ph / 0.75)
    p.save()
    p.translate(s.center())
    p.rotate(180 * flip)
    hw, hh = s.width() * 0.3, s.height() * 0.4
    neck = s.width() * 0.04
    glass = QPainterPath(QPointF(-hw, -hh))
    glass.lineTo(hw, -hh)
    glass.lineTo(neck, 0)
    glass.lineTo(hw, hh)
    glass.lineTo(-hw, hh)
    glass.lineTo(-neck, 0)
    glass.closeSubpath()
    p.setPen(_pen(c, s.width() * 0.06, Qt.FlatCap))
    p.setBrush(Qt.NoBrush)
    p.drawPath(glass)
    p.setPen(Qt.NoPen)
    p.setBrush(alpha(c, 0.8))
    top = (1 - sand) * 0.85
    if top > 0.01:                                   # sand left in the top bulb
        y = -top * hh
        x = neck + (hw - neck) * top
        tri = QPainterPath(QPointF(-x, y))
        tri.lineTo(x, y)
        tri.lineTo(neck, 0)
        tri.lineTo(-neck, 0)
        tri.closeSubpath()
        p.drawPath(tri)
    bot = sand * 0.85
    if bot > 0.01:                                   # a growing heap below
        y = hh - bot * hh
        x = hw - (hw - neck) * (1 - bot) * 0.2
        heap = QPainterPath(QPointF(-x, hh))
        heap.lineTo(x, hh)
        heap.lineTo(x * 0.7, y + hh * 0.15)
        heap.quadTo(0, y - hh * 0.05, -x * 0.7, y + hh * 0.15)
        heap.closeSubpath()
        p.drawPath(heap)
    if 0.02 < ph < 0.74:                             # the falling stream
        p.setPen(_pen(alpha(c, 0.8), s.width() * 0.025))
        p.drawLine(QPointF(0, 0), QPointF(0, hh - bot * hh))
    p.restore()


def _radar(p, r, t, c, lk):
    s = _sq(r).adjusted(1, 1, -1, -1)
    ctr = s.center()
    p.setPen(_pen(alpha(c, 0.35), s.width() * 0.03))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(s)
    p.drawEllipse(ctr, s.width() * 0.25, s.width() * 0.25)
    p.drawLine(QPointF(s.left(), ctr.y()), QPointF(s.right(), ctr.y()))
    p.drawLine(QPointF(ctr.x(), s.top()), QPointF(ctr.x(), s.bottom()))
    ang = (t / 1.8 * 360) % 360
    g = QConicalGradient(ctr, -ang)
    g.setColorAt(0.0, alpha(c, 0.75))
    g.setColorAt(0.25, alpha(c, 0.0))
    g.setColorAt(1.0, alpha(c, 0.0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(s)
    for bx, by, at in ((0.3, -0.2, 40), (-0.25, 0.3, 200), (0.1, 0.35, 120)):
        since = ((ang - at) % 360) / 360               # bright as the sweep passes, then fades
        p.setBrush(alpha(c, max(0.0, 1 - since * 1.6)))
        p.drawEllipse(QPointF(ctr.x() + bx * s.width(), ctr.y() + by * s.width()), s.width() * 0.04,
                      s.width() * 0.04)


def _equalizer(p, r, t, c, lk):
    n = 5
    w = r.width() / (n * 1.6)
    gap = (r.width() - n * w) / (n - 1)
    p.setPen(Qt.NoPen)
    for i in range(n):
        k = 0.25 + 0.75 * wave01(t * (0.9 + 0.17 * i) + i * 0.23) * (0.7 + 0.3 * wave01(t * 0.4 + i * 0.5))
        h = r.height() * k
        bar = QRectF(r.left() + i * (w + gap), r.bottom() - h, w, h)
        g = QLinearGradient(bar.topLeft(), bar.bottomLeft())
        g.setColorAt(0, c)
        g.setColorAt(1, alpha(c, 0.5))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(bar, w / 2, w / 2)


def _typing(p, r, t, c, lk):
    d, pts = _dots(r)
    p.setPen(Qt.NoPen)
    for i, pt in enumerate(pts):
        k = wave01(t / 1.2 - i * 0.18)
        p.setBrush(alpha(c, 0.25 + 0.75 * k))
        rad = d / 2 * (0.45 + 0.55 * k)
        p.drawEllipse(QPointF(pt.x(), pt.y() - k * r.height() * 0.12), rad, rad)


def _tiles(p, r, t, c, lk):
    s = _sq(r)
    cell = s.width() / 3
    p.setPen(Qt.NoPen)
    for i in range(3):
        for j in range(3):
            k = wave01(t / 1.4 - (i + j) * 0.1)
            sz = cell * (0.35 + 0.5 * k)
            ctr = QPointF(s.left() + cell * (j + 0.5), s.top() + cell * (i + 0.5))
            p.setBrush(alpha(c, 0.25 + 0.75 * k))
            p.drawRoundedRect(QRectF(ctr.x() - sz / 2, ctr.y() - sz / 2, sz, sz), sz * 0.2, sz * 0.2)


def _coil(p, r, t, c, lk):
    s = _sq(r)
    w = s.width() * 0.07
    for i, (inset, speed, span) in enumerate(((0.06, 1.0, 250), (0.2, -1.4, 200), (0.34, 1.9, 150))):
        a = s.adjusted(s.width() * inset, s.width() * inset, -s.width() * inset, -s.width() * inset)
        breathe = span * (0.65 + 0.35 * wave01(t / 1.6 + i * 0.2))
        p.setPen(_pen(alpha(c, 1 - i * 0.25), w))
        p.drawArc(a, int((t * 360 * speed / 1.3 + i * 40) * 16), int(breathe * 16))


def _comet(p, r, t, c, lk):
    s = _sq(r)
    rad = s.width() * 0.38
    head = t / 1.0 * 2 * math.pi
    p.setPen(_pen(alpha(c, 0.12), s.width() * 0.05))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(s.center(), rad, rad)
    p.setPen(Qt.NoPen)
    for i in range(22):
        u = head - i * 0.11
        k = 1 - i / 22
        p.setBrush(alpha(c, k ** 1.6))
        d = s.width() * 0.08 * (0.35 + 0.65 * k)
        p.drawEllipse(QPointF(s.center().x() + math.cos(u) * rad, s.center().y() + math.sin(u) * rad), d, d)


def _arc(p, r, t, c, lk):
    s = _sq(r)
    w = s.width() * 0.11
    a = s.adjusted(w, w, -w, -w)
    ang = (t / 0.9 * 360) % 360
    g = QConicalGradient(a.center(), -ang)          # bright at the head, fading along the tail behind it
    g.setColorAt(0.0, c)
    g.setColorAt(250 / 360, alpha(c, 0.0))
    g.setColorAt(1.0, alpha(c, 0.0))
    p.setPen(QPen(QBrush(g), w, Qt.SolidLine, Qt.FlatCap))
    p.setBrush(Qt.NoBrush)
    p.drawArc(a, int(-ang * 16), int(250 * 16))
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    head = math.radians(-ang)
    p.drawEllipse(QPointF(a.center().x() + math.cos(head) * a.width() / 2,
                          a.center().y() - math.sin(head) * a.height() / 2), w / 2, w / 2)


def _shimmer_brush(r, t, c):
    span = r.width()
    x = r.left() + lerp(-span, 2 * span, (t / 1.6) % 1.0)
    g = QLinearGradient(QPointF(x - span * 0.4, 0), QPointF(x + span * 0.4, 0))
    base = alpha(c, 0.16)
    g.setColorAt(0, base)
    g.setColorAt(0.5, alpha(c, 0.42))
    g.setColorAt(1, base)
    return QBrush(g)


def _skelline(p, r, t, c, lk):
    h = r.height() / 4.2
    p.setPen(Qt.NoPen)
    p.setBrush(_shimmer_brush(r, t, c))
    for i, w in enumerate((1.0, 0.85, 0.6)):
        p.drawRoundedRect(QRectF(r.left(), r.top() + i * h * 1.55, r.width() * w, h), h / 2, h / 2)


def _skelcard(p, r, t, c, lk):
    p.setPen(Qt.NoPen)
    p.setBrush(_shimmer_brush(r, t, c))
    av = r.height() * 0.42
    p.drawEllipse(QRectF(r.left(), r.top(), av, av))
    lh = av * 0.28
    p.drawRoundedRect(QRectF(r.left() + av * 1.25, r.top() + av * 0.12, r.width() * 0.5, lh), lh / 2, lh / 2)
    p.drawRoundedRect(QRectF(r.left() + av * 1.25, r.top() + av * 0.6, r.width() * 0.32, lh), lh / 2, lh / 2)
    p.drawRoundedRect(QRectF(r.left(), r.top() + av * 1.3, r.width(), r.height() - av * 1.3), lh, lh)


def _wave(p, r, t, c, lk):
    n = 5
    d = min(r.height() * 0.3, r.width() / (n * 1.7))
    gap = (r.width() - n * d) / (n + 1)
    p.setPen(Qt.NoPen)
    for i in range(n):
        y = math.sin((t / 1.1 - i * 0.12) * 2 * math.pi)
        p.setBrush(alpha(c, 0.55 + 0.45 * (0.5 - 0.5 * y)))
        p.drawEllipse(QPointF(r.left() + gap * (i + 1) + d * (i + 0.5), r.center().y() + y * r.height() * 0.28),
                      d / 2, d / 2)


def _flip(p, r, t, c, lk):
    s = _sq(r)
    ph = (t / 1.8) % 1.0
    half = ph < 0.5
    k = smoother((ph % 0.5) * 2)
    ang = k * math.pi
    sx, sy = (1.0, math.cos(ang)) if half else (math.cos(ang), 1.0)
    side = (k > 0.5) != (not half)                 # which face is showing
    sz = s.width() * 0.62
    p.save()
    p.translate(s.center())
    p.scale(max(0.02, abs(sx)), max(0.02, abs(sy)))
    shade = 0.75 + 0.25 * max(abs(sx), abs(sy)) if half else 0.75 + 0.25 * abs(sx)
    p.setPen(Qt.NoPen)
    p.setBrush(mix(QColor(0, 0, 0), c, shade) if side else alpha(c, shade * 0.75))
    p.drawRoundedRect(QRectF(-sz / 2, -sz / 2, sz, sz), sz * 0.14, sz * 0.14)
    p.restore()


def _triangle(p, r, t, c, lk):
    s = _sq(r)
    ph = t / 1.3
    n, k = divmod(ph, 1.0)
    ang = (n + smoother(k)) * 120                   # turns a third, rests, turns again
    rad = s.width() * 0.4
    p.save()
    p.translate(s.center().x(), s.center().y() + rad * 0.12)
    p.rotate(ang)
    tri = QPainterPath()
    for i in range(3):
        a = math.radians(-90 + i * 120)
        pt = QPointF(math.cos(a) * rad, math.sin(a) * rad)
        tri.moveTo(pt) if i == 0 else tri.lineTo(pt)
    tri.closeSubpath()
    p.setPen(QPen(c, s.width() * 0.08, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(alpha(c, 0.15 + 0.2 * wave01(k)))
    p.drawPath(tri)
    p.restore()


def _orbit(p, r, t, c, lk):
    s = _sq(r)
    ctr = s.center()
    p.setPen(_pen(alpha(c, 0.18), s.width() * 0.025))
    p.setBrush(Qt.NoBrush)
    for rx, ry in ((0.44, 0.18), (0.3, 0.3)):
        p.drawEllipse(ctr, s.width() * rx, s.width() * ry)
    bodies = []
    for rx, ry, per, size in ((0.44, 0.18, 2.2, 0.08), (0.3, 0.3, 1.3, 0.06)):
        u = t / per * 2 * math.pi
        depth = math.sin(u)
        bodies.append((depth, QPointF(ctr.x() + math.cos(u) * s.width() * rx, ctr.y() + depth * s.width() * ry),
                       s.width() * size * (0.8 + 0.2 * depth)))
    p.setPen(Qt.NoPen)
    behind = [b for b in bodies if b[0] < 0]
    front = [b for b in bodies if b[0] >= 0]
    for d, pt, sz in behind:
        p.setBrush(alpha(c, 0.55))
        p.drawEllipse(pt, sz, sz)
    core = QRadialGradient(QPointF(ctr.x() - s.width() * 0.04, ctr.y() - s.width() * 0.04), s.width() * 0.16)
    core.setColorAt(0, c.lighter(140))
    core.setColorAt(1, c)
    p.setBrush(QBrush(core))
    p.drawEllipse(ctr, s.width() * 0.12, s.width() * 0.12)
    for d, pt, sz in front:
        p.setBrush(c)
        p.drawEllipse(pt, sz, sz)


def _device(p, r, t, c, lk):
    s = _sq(r)
    em = s.width() / 4
    pct = ((t / DEVICE_SECONDS) % 1.0) * 100
    fg = lk.color("contrast")
    body = mix(lk.color("bg"), c, 0.55)
    ox, oy = s.left(), s.top()

    def shadow(part):
        st = device_state(part, pct)
        if st["op"] <= 0.01:
            return
        b = st["blur"] * em
        rect = QRectF(ox + st["left"] * em - b, oy + st["top"] * em - b, st["w"] * em + 2 * b, st["h"] * em + 2 * b)
        g = QRadialGradient(QPointF(0, 0), 1.0)
        g.setColorAt(0, alpha(fg, st["op"]))
        g.setColorAt(1, alpha(fg, 0))
        p.save()
        p.translate(rect.center())
        p.scale(rect.width() / 2, rect.height() / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(0, 0), 1.0, 1.0)
        p.restore()

    def bar(rect):
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        p.drawRoundedRect(rect, em * 0.125, em * 0.125)

    def panel(rect, radii):
        """A body-coloured shape with a 0.25em fg border inside (the pen's inset box-shadow)."""
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        p.drawPath(_rounded(rect, *radii))
        inner = rect.adjusted(em * 0.25, em * 0.25, -em * 0.25, -em * 0.25)
        if inner.width() > 0 and inner.height() > 0:
            p.setBrush(body)
            p.drawPath(_rounded(inner, *(max(0.0, x - em * 0.25) for x in radii)))

    shadow("f")
    shadow("g")
    for part in ("b", "c"):
        st = device_state(part, pct)
        if st["vis"] >= 0.5:
            bar(QRectF(ox + st["left"] * em, oy + (st["top"] + st["ty"]) * em, st["w"] * em, st["h"] * em))
    for part, radii in (("d", (0.375, 0.375, 0, 0)), ("e", (0, 0, 0.375, 0.375))):
        st = device_state(part, pct)
        if st["vis"] >= 0.5:
            panel(QRectF(ox + st["left"] * em, oy + (st["top"] + st["ty"]) * em, st["w"] * em, st["h"] * em),
                  tuple(x * em for x in radii))
    a = device_state("a", pct)
    ax, ay = ox + a["left"] * em, oy + (a["top"] + a["ty"]) * em
    panel(QRectF(ax, ay, a["w"] * em, a["h"] * em), (0.375 * em,) * 4)
    a1 = device_state("a1", pct)
    if a1["vis"] >= 0.5:
        bar(QRectF(ax + a1["left"] * em, ay + (a1["top"] + a1["ty"]) * em, a1["w"] * em, a1["h"] * em))
    a2 = device_state("a2", pct)
    if a2["vis"] >= 0.5:
        bar(QRectF(ax + (a["w"] - a2["w"] + a2["tx"]) * em, ay + (a2["top"] + a2["ty"]) * em,
                   a2["w"] * em, a2["h"] * em))


def _rounded(rect: QRectF, tl: float, tr: float, br: float, bl: float, tlv=None, trv=None, brv=None,
             blv=None) -> QPainterPath:
    """A rectangle with its own (elliptical) radius at each corner - CSS border-radius."""
    tlv = tl if tlv is None else tlv
    trv = tr if trv is None else trv
    brv = br if brv is None else brv
    blv = bl if blv is None else blv
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    path = QPainterPath(QPointF(x + tl, y))
    path.lineTo(x + w - tr, y)
    if tr > 0 and trv > 0:
        path.arcTo(QRectF(x + w - 2 * tr, y, 2 * tr, 2 * trv), 90, -90)
    path.lineTo(x + w, y + h - brv)
    if br > 0 and brv > 0:
        path.arcTo(QRectF(x + w - 2 * br, y + h - 2 * brv, 2 * br, 2 * brv), 0, -90)
    path.lineTo(x + bl, y + h)
    if bl > 0 and blv > 0:
        path.arcTo(QRectF(x, y + h - 2 * blv, 2 * bl, 2 * blv), 270, -90)
    path.lineTo(x, y + tlv)
    if tl > 0 and tlv > 0:
        path.arcTo(QRectF(x, y, 2 * tl, 2 * tlv), 180, -90)
    path.closeSubpath()
    return path


def blob_path(rect: QRectF, radii: tuple) -> QPainterPath:
    """CSS border-radius "h1 h2 h3 h4 / v1 v2 v3 v4" (percent), scaled down like CSS when they overlap."""
    h1, h2, h3, h4, v1, v2, v3, v4 = radii
    f = min(1.0, 100 / max(1e-6, h1 + h2), 100 / max(1e-6, h4 + h3), 100 / max(1e-6, v1 + v4),
            100 / max(1e-6, v2 + v3))
    w, h = rect.width() / 100 * f, rect.height() / 100 * f
    return _rounded(rect, h1 * w, h2 * w, h3 * w, h4 * w, v1 * h, v2 * h, v3 * h, v4 * h)


def _liquid(p, r, t, c, lk):
    s = _sq(r)
    k = s.width() * 0.08
    box = s.adjusted(k, k, -k, -k)
    float_y = math.sin(t / 3.0 * 2 * math.pi) * s.height() * 0.035       # the kit's "float"
    sx = 1 + 0.04 * math.sin(t / 2.2 * 2 * math.pi)                       # and its "tension"
    p.save()
    p.translate(box.center().x(), box.center().y() + float_y)
    p.scale(sx, 2 - sx)
    p.translate(-box.center().x(), -box.center().y())
    path = blob_path(box, morph_radii(t / 6.0))
    g = QLinearGradient(box.topLeft(), box.bottomRight())
    g.setColorAt(0, c.lighter(135))
    g.setColorAt(1, mix(c, QColor("#b490f5"), 0.45))
    p.setPen(QPen(QColor(255, 255, 255, 120), max(1.0, s.width() * 0.02)))
    p.setBrush(QBrush(g))
    p.drawPath(path)
    p.setClipPath(path)
    ref = QConicalGradient(box.center(), t / 8.0 * 360)               # the kit's "refraction" sweep
    a = 0.15 + 0.2 * wave01(t / 8.0)
    ref.setColorAt(0.0, QColor(255, 255, 255, int(255 * a)))
    ref.setColorAt(0.25, QColor(255, 255, 255, 0))
    ref.setColorAt(0.5, QColor(255, 255, 255, int(255 * a * 0.6)))
    ref.setColorAt(0.75, QColor(255, 255, 255, 0))
    ref.setColorAt(1.0, QColor(255, 255, 255, int(255 * a)))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(ref))
    p.drawRect(box)
    sheen = QLinearGradient(box.topLeft(), box.center())               # --reflection-top
    sheen.setColorAt(0, QColor(255, 255, 255, 100))
    sheen.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(QBrush(sheen))
    p.drawRect(box)
    p.restore()


def _bubble(p, r, t, c, lk):
    value = 100 * smoother(wave01(t / 6.0))       # fills and drains, for a loading loop
    paint_gauge(p, _sq(r), value, t, lk, text=False)


def wave_path(r: QRectF, level: float, offset: float, wavelength: float, amp: float) -> QPainterPath:
    """A filled wave (smooth quadratic humps) whose surface sits at `level` (0 = top, 1 = bottom)."""
    y = r.top() + r.height() * level
    x = r.left() - wavelength * 2 + (offset % wavelength)
    path = QPainterPath(QPointF(x, y))
    half = wavelength / 2
    up = True
    while x < r.right() + wavelength:
        path.quadTo(QPointF(x + half / 2, y + (-amp if up else amp)), QPointF(x + half, y))
        x += half
        up = not up
    path.lineTo(x, r.bottom() + 1)
    path.lineTo(r.left() - wavelength * 2, r.bottom() + 1)
    path.closeSubpath()
    return path


TEXTWAVE_WORD = "LOADING"


def _textwave(p, r, t, c, lk):
    f = QFont(lk.font(10, bold=True))
    f.setPixelSize(max(6, int(r.height() * 0.85)))
    f.setLetterSpacing(QFont.PercentageSpacing, 104)
    word = QPainterPath()
    word.addText(QPointF(0, 0), f, TEXTWAVE_WORD)
    b = word.boundingRect()
    k = min(1.0, r.width() * 0.96 / max(1.0, b.width()))
    p.save()
    p.translate(r.center().x() - b.center().x() * k, r.center().y() - b.center().y() * k)
    p.scale(k, k)
    p.setPen(Qt.NoPen)
    p.setBrush(alpha(c, 0.14))                      # the faint copy underneath (fill-opacity 0.1)
    p.drawPath(word)
    p.setClipPath(word)
    unit = b.width() / 100                          # the pen's 100-unit-wide viewBox
    g = QLinearGradient(QPointF(0, b.top()), QPointF(0, b.bottom()))
    g.setColorAt(0.05, c.lighter(125))
    g.setColorAt(0.95, c.darker(160))
    level = 0.45 + 0.06 * math.sin(t / 3.2 * 2 * math.pi)   # breathes a little
    p.setBrush(QBrush(g))
    p.setOpacity(0.85)
    p.drawPath(wave_path(b, level, t / 1.5 * 40 * unit, 40 * unit, b.height() * 0.09))
    p.restore()


# ---- Fallout roulette (adamdharrington) -------------------------------------------------------------- #
FO_YELLOW, FO_DARK, FO_BROWN, FO_BLACK = "#FBB844", "#664F2D", "#96692D", "#16110a"
FO_W, FO_H = 442.5, 184.667            # the pen's viewBox
FO_C = QPointF(221.0, 92.33)
FO_BARS = ((61.0, 381.0, 47.33), (0.0, 442.5, 92.33), (61.0, 381.0, 127.33))
FO_POCKETS = 24


def back_out(x: float, s: float = 1.70158) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    x -= 1
    return x * x * ((s + 1) * x + s) + 1


def _wing(x0: float, x1: float, yc: float, h: float) -> QPainterPath:
    """A bar with pointed, softened ends - the badge's wing stripes."""
    path = QPainterPath(QPointF(x0, yc))
    path.quadTo(QPointF(x0 + h * 0.35, yc - h * 0.5), QPointF(x0 + h * 0.9, yc - h * 0.5))
    path.lineTo(x1 - h * 0.9, yc - h * 0.5)
    path.quadTo(QPointF(x1 - h * 0.35, yc - h * 0.5), QPointF(x1, yc))
    path.quadTo(QPointF(x1 - h * 0.35, yc + h * 0.5), QPointF(x1 - h * 0.9, yc + h * 0.5))
    path.lineTo(x0 + h * 0.9, yc + h * 0.5)
    path.quadTo(QPointF(x0 + h * 0.35, yc + h * 0.5), QPointF(x0, yc))
    path.closeSubpath()
    return path


def fallout_pockets_lit(value: Optional[float]) -> int:
    return FO_POCKETS if value is None else max(0, min(FO_POCKETS, int(round(FO_POCKETS * value / 100))))


def paint_fallout(p: QPainter, r: QRectF, wheel_deg: float, ball_deg: float, value: Optional[float] = None,
                  check: float = 0.0, pop: float = 1.0) -> None:
    """The badge: wings, disc, roulette wheel (pockets, spokes, hub) and the ball. value (0-100) lights that
    share of the pockets (progress); check (0-1) draws a check over the hub (saved)."""
    k = min(r.width() / FO_W, r.height() / FO_H) * pop
    if k <= 0:
        return
    p.save()
    p.translate(r.center().x(), r.center().y())
    p.scale(k, k)
    p.translate(-FO_W / 2, -FO_H / 2)
    yellow, dark, brown, black = QColor(FO_YELLOW), QColor(FO_DARK), QColor(FO_BROWN), QColor(FO_BLACK)
    p.setPen(Qt.NoPen)
    for x0, x1, yc in FO_BARS:
        p.setBrush(black)
        p.drawPath(_wing(x0, x1, yc, 22))
        p.setBrush(yellow)
        p.drawPath(_wing(x0 + 2.5, x1 - 2.5, yc, 18))
    p.setBrush(black)
    p.drawEllipse(FO_C, 92.3, 92.3)
    p.setBrush(yellow)
    p.drawEllipse(FO_C, 88.0, 88.0)
    p.setBrush(black)
    p.drawEllipse(FO_C, 80.0, 80.0)
    lit = fallout_pockets_lit(value)
    p.save()
    p.translate(FO_C)
    p.rotate(wheel_deg)
    rect = QRectF(-77, -77, 154, 154)
    span = 360.0 / FO_POCKETS
    for i in range(FO_POCKETS):
        if value is not None:
            col = yellow if i < lit else (dark if i % 2 else brown)
        else:
            col = dark if i % 2 else brown
        path = QPainterPath(QPointF(0, 0))
        path.arcTo(rect, 90 - i * span, -span)
        path.closeSubpath()
        p.setBrush(col)
        p.drawPath(path)
    p.setPen(QPen(yellow, 1.6))
    for i in range(FO_POCKETS):
        a = math.radians(90 - i * span)
        p.drawLine(QPointF(math.cos(a) * 56, -math.sin(a) * 56), QPointF(math.cos(a) * 77, -math.sin(a) * 77))
    p.setPen(Qt.NoPen)
    p.setBrush(yellow)
    p.drawEllipse(QPointF(0, 0), 56, 56)
    p.setBrush(dark)
    for i in range(4):                              # the "strips": four spokes
        p.save()
        p.rotate(i * 45)
        p.drawRoundedRect(QRectF(-48, -3, 96, 6), 3, 3)
        p.restore()
    p.drawEllipse(QPointF(0, 0), 15, 15)
    p.setBrush(yellow)
    p.drawEllipse(QPointF(0, 0), 7, 7)
    p.restore()
    a = math.radians(ball_deg - 90)                  # the ball, on the pockets
    ball = QPointF(FO_C.x() + math.cos(a) * 67, FO_C.y() + math.sin(a) * 67)
    p.setBrush(black)
    p.drawEllipse(ball, 6.2, 6.2)
    p.setBrush(yellow)
    p.drawEllipse(ball, 4.75, 4.75)
    if value is not None:
        f = QFont(p.font())
        f.setPixelSize(22)
        f.setBold(True)
        p.setFont(f)
        p.setPen(black)
        p.drawText(QRectF(FO_C.x() - 40, FO_C.y() - 14, 80, 28), Qt.AlignCenter, f"{int(round(value))}%")
    if check > 0:
        path = QPainterPath(QPointF(FO_C.x() - 26, FO_C.y() + 2))
        path.lineTo(FO_C.x() - 7, FO_C.y() + 21)
        path.lineTo(FO_C.x() + 30, FO_C.y() - 22)
        part = QPainterPath(path.pointAtPercent(0))
        for i in range(1, 25):
            part.lineTo(path.pointAtPercent(min(1.0, check) * i / 24))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(black, 20, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(part)
        p.setPen(QPen(yellow, 12, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(part)
    p.restore()


def _roulette(p, r, t, c, lk):
    paint_fallout(p, r, -t / 6.0 * 360, t / 3.0 * 360)


# ---- glowing dots (gravyraveydavey) ------------------------------------------------------------------ #
# (x, y) in the pen's 50 x 50 box, round the hexagon; True = ":before" dots, False = ":after" (antiphase)
GLOW_DOTS = ((25, 5, True), (45, 15, False), (45, 35, True), (25, 45, False), (5, 35, True), (5, 15, False))
CHECK_PTS = ((12, 26), (17, 31), (22, 36), (28, 29), (34, 22), (40, 15))


def glow_scale(t: float, before: bool) -> float:
    """1 -> 0.5 -> 1 every 0.8 s (0.4 s each way, eased); the :after dots start at 0.5."""
    w = 0.5 + 0.5 * math.cos(math.pi * t / 0.4)
    return 0.5 + 0.5 * (w if before else 1 - w)


def glow_fade(t: float) -> float:
    """The set fades in, stays, and fades out again at the end of each 5 s cycle (alternate)."""
    q = t % 5.0
    if q < 0.5:
        return smooth(q / 0.5)
    if q > 4.5:
        return smooth((5.0 - q) / 0.5)
    return 1.0


def paint_glowdots(p: QPainter, r: QRectF, t: float, c: QColor, value: Optional[float] = None,
                   check: float = 0.0, fade: bool = True) -> None:
    s = min(r.width(), r.height()) / 50.0
    ox, oy = r.center().x() - 25 * s, r.center().y() - 25 * s
    base = mix(QColor(255, 255, 255), c, 0.3)
    alpha_all = glow_fade(t) if fade and value is None and check <= 0 else 1.0
    lit = None if value is None else value / 100 * len(GLOW_DOTS)
    p.setPen(Qt.NoPen)
    for i, (x, y, before) in enumerate(GLOW_DOTS):
        if check > 0:                                     # the dots glide onto the check's line
            k = smoother(min(1.0, check * 1.6 - i * 0.06))
            x = x + (CHECK_PTS[i][0] - x) * k
            y = y + (CHECK_PTS[i][1] - y) * k
        a = alpha_all
        if lit is not None:
            a *= 0.18 + 0.82 * max(0.0, min(1.0, lit - i))
        sc = glow_scale(t, before) if check <= 0 else 1.0
        rad = 5 * s * sc
        pt = QPointF(ox + x * s, oy + y * s)
        g = QRadialGradient(pt, rad * 3.2)
        halo = QColor(base)
        halo.setAlphaF(0.55 * a)
        g.setColorAt(0.0, halo)
        halo2 = QColor(base)
        halo2.setAlphaF(0.0)
        g.setColorAt(1.0, halo2)
        p.setBrush(QBrush(g))
        p.drawEllipse(pt, rad * 3.2, rad * 3.2)
        dot = QColor(base)
        dot.setAlphaF(a)
        p.setBrush(dot)
        p.drawEllipse(pt, rad, rad)
    if check > 0.62:                                      # then a glowing line joins them
        k = smoother((check - 0.62) / 0.38)
        path = QPainterPath(QPointF(ox + CHECK_PTS[0][0] * s, oy + CHECK_PTS[0][1] * s))
        for x, y in CHECK_PTS[1:]:
            path.lineTo(ox + x * s, oy + y * s)
        part = QPainterPath(path.pointAtPercent(0))
        for i in range(1, 25):
            part.lineTo(path.pointAtPercent(k * i / 24))
        glow = QColor(base)
        glow.setAlphaF(0.35)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(glow, 9 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(part)
        p.setPen(QPen(base, 3.5 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(part)
    if value is not None:
        f = QFont(p.font())
        f.setPixelSize(max(8, int(9 * s)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(base)
        p.drawText(QRectF(ox, oy + 18 * s, 50 * s, 14 * s), Qt.AlignCenter, f"{int(round(value))}%")


def _glowdots(p, r, t, c, lk):
    paint_glowdots(p, r, t, c)


# ---- pencil (borntofrappe) --------------------------------------------------------------------------- #
PENCIL_LINES = (-20.0, 0.0, 20.0)


def pencil_state(t: float) -> tuple[float, int, float, float]:
    """The looping "saving": (lines done as a 0..3 float, current line, pencil x, pencil y) - each line is
    written left to right in 0.75 s, the pencil glides back for the next in 0.25 s, then all fades."""
    q = t % 3.6
    if q >= 3.0:
        return 3.0, 2, 24.0, 20.0
    line = int(q)
    f = q - line
    if f < 0.75:
        k = smoother(f / 0.75)
        return line + k, line, -20 + 44 * k, PENCIL_LINES[line]
    k = smoother((f - 0.75) / 0.25)
    nxt = min(2, line + 1)
    return line + 1.0, line, 24 - 44 * k, PENCIL_LINES[line] + (PENCIL_LINES[nxt] - PENCIL_LINES[line]) * k


def _pencil_shape() -> QPainterPath:
    """The pen's pencil: tip up-left at (-22,-18), then down to the eraser end."""
    path = QPainterPath(QPointF(-22, -18))
    path.lineTo(-12, -6)
    path.lineTo(-12, 36)
    path.lineTo(-32, 36)
    path.lineTo(-32, -6)
    path.closeSubpath()
    return path


def paint_pencil(p: QPainter, r: QRectF, t: float, c: QColor, lk, done: Optional[float] = None,
                 check: float = 0.0, fade: float = 1.0) -> None:
    """done = lines written (0..3) for progress; check (0..1) = the saved animation."""
    s = min(r.width(), r.height()) / 104.0
    fg = lk.color("contrast")
    green = lk.color("green") if check > 0 else c
    p.save()
    p.translate(r.center())
    if check > 0:                                          # circle pops, then the check springs in, untilting
        pop = back_out(min(1.0, check / 0.35))
        p.scale(s * pop, s * pop)
        p.rotate(-30 * (1 - min(1.0, check / 0.35)))
        p.setPen(QPen(green, 8, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(0, 0), 46, 46)
        k = max(0.0, (check - 0.35) / 0.65)
        if k > 0:
            p.rotate(-30 * (1 - back_out(k)))
            p.scale(back_out(k), back_out(k))
            path = QPainterPath(QPointF(-20, 0))
            path.lineTo(-5, 15)
            path.lineTo(20, -10)
            p.setPen(QPen(green, 10, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        p.restore()
        return
    p.scale(s, s)
    p.rotate(-30)
    if done is None:
        done, line, px, py = pencil_state(t)
        a = 1.0 if t % 3.6 < 3.0 else 1 - smooth(((t % 3.6) - 3.0) / 0.6)
    else:
        line = min(2, int(done))
        f = min(1.0, done - line) if done < 3 else 1.0
        px, py, a = -20 + 44 * f, PENCIL_LINES[line], 1.0
    p.setOpacity(p.opacity() * a * fade)
    p.setPen(QPen(c, 8, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(0, 0), 46, 46)
    p.setPen(QPen(fg, 5, Qt.SolidLine, Qt.RoundCap))
    for i, y in enumerate(PENCIL_LINES):
        k = max(0.0, min(1.0, done - i))
        if k > 0:
            p.drawLine(QPointF(-20, y), QPointF(-20 + 40 * k, y))
    p.translate(px + 22 - 2, py + 18 - 2)                  # tip on the line's end
    p.setPen(QPen(fg, 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(lk.color("raised"))
    p.drawPath(_pencil_shape())
    p.drawLine(QPointF(-12, 0), QPointF(-32, 0))
    p.restore()


def _pencil(p, r, t, c, lk):
    paint_pencil(p, r, t, c, lk)


PAINTERS: dict = {
    "spinner": _spinner, "dualring": _dualring, "dotspulse": _dotspulse, "dotsbounce": _dotsbounce, "bar": _bar,
    "stripes": _stripes, "ripple": _ripple, "pulse": _pulse, "ringdash": _ringdash, "infinity": _infinity,
    "hourglass": _hourglass, "radar": _radar, "equalizer": _equalizer, "typing": _typing, "tiles": _tiles,
    "coil": _coil, "comet": _comet, "arc": _arc, "skelline": _skelline, "skelcard": _skelcard, "wave": _wave,
    "flip": _flip, "triangle": _triangle, "orbit": _orbit, "device": _device, "liquid": _liquid,
    "bubble": _bubble, "textwave": _textwave, "roulette": _roulette, "glowdots": _glowdots, "pencil": _pencil,
}


def paint(p: QPainter, style: str, r: QRectF, t: float, color: Optional[QColor] = None) -> None:
    lk = look()
    PAINTERS.get(style, _typing)(p, r, t, QColor(color) if color is not None else lk.color("brand"), lk)


# --------------------------------------------------------------------------- #
# junebug's progress bubble
# --------------------------------------------------------------------------- #
def paint_gauge(p: QPainter, s: QRectF, value: float, t: float, lk, text: bool = True) -> None:
    """A round bubble of rotating water filled to `value` %, with a glare (junebug12851/mJZNqN)."""
    border = max(1.5, s.width() * 0.035)
    circle = s.adjusted(border, border, -border, -border)
    clip = QPainterPath()
    clip.addEllipse(circle)
    col = gauge_color(value)
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(alpha(lk.color("bg2") if lk.theme != "light" else lk.color("raised"), 0.85))
    p.drawEllipse(circle)
    p.setClipPath(clip)
    d = circle.width()
    level = circle.bottom() - d * max(0.0, min(100.0, value)) / 100
    for layer, (speed, off, a) in enumerate(((10.0, 0.37, 0.45), (7.0, 0.0, 1.0))):
        side = d * 2                                  # the pen's 200% square with 40% corners
        ang = (t / speed * 360 + off * 360) * (1 if layer else -1)
        p.save()
        p.translate(circle.center().x(), level + side / 2 - d * 0.04 * (layer + 1))
        p.rotate(ang)
        g = QLinearGradient(QPointF(0, -side / 2), QPointF(0, side / 2))
        g.setColorAt(0, alpha(col.lighter(120), a))
        g.setColorAt(0.25, alpha(col, a))
        g.setColorAt(1, alpha(col.darker(130), a))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(-side / 2, -side / 2, side, side), side * 0.4, side * 0.4)
        p.restore()
    glare = QRadialGradient(QPointF(circle.left() + d * 0.3, circle.top() + d * 0.25), d * 0.35)
    glare.setColorAt(0, QColor(255, 255, 255, 110))
    glare.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(QBrush(glare))
    p.drawEllipse(circle)
    p.restore()
    p.setPen(QPen(alpha(col, 0.9), border))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(circle)
    if text:
        f = QFont(p.font())
        f.setPixelSize(max(8, int(d * 0.22)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(0, 0, 0, 90))
        p.drawText(circle.translated(0, max(1.0, d * 0.012)), Qt.AlignCenter, f"{int(round(value))}%")
        p.setPen(QColor(255, 255, 255))
        p.drawText(circle, Qt.AlignCenter, f"{int(round(value))}%")


class _Ticking(QWidget):
    """Repaints every frame while shown; stops when hidden or Reduce motion is on."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.t0 = time.monotonic()
        self._timer = motion.frame_timer(self, self.update)

    def now(self) -> float:
        return 0.35 if motion.reduced() else time.monotonic() - self.t0

    def showEvent(self, e) -> None:
        if not motion.reduced():
            self._timer.setInterval(motion.frame_ms())
            self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        super().hideEvent(e)


class LiquidGauge(_Ticking):
    """Drop-in for magic.CircularProgress: .value, set_value(v)."""

    def __init__(self, parent=None, size: int = 96):
        super().__init__(parent)
        self.value = 0.0
        self.shown = 0.0
        self.setFixedSize(look().px(size), look().px(size))

    def set_value(self, v: float) -> None:
        v = max(0.0, min(100.0, float(v)))
        start, self.value = self.shown, v
        if motion.reduced():
            self.shown = v
            self.update()
            return

        def step(k):
            self.shown = start + (v - start) * k
            self.update()

        motion.tween(self, 1000, step, motion.ease_out)       # the pen's 1s level change, eased

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_gauge(p, QRectF(self.rect()), self.shown, self.now(), look())
        p.end()


class Loader(_Ticking):
    """One loading animation. style / speed / size follow Settings unless given."""

    def __init__(self, parent=None, style: Optional[str] = None, size: Optional[int] = None,
                 speed: Optional[float] = None, color_key: str = "brand"):
        super().__init__(parent)
        self._style, self._size, self._speed, self.color_key = style, size, speed, color_key
        look().register(self)

    @property
    def style(self) -> str:
        return self._style or config.style

    def set_style(self, style: Optional[str]) -> None:
        self._style = style
        self.restyle(look())

    def restyle(self, lk) -> None:
        base = self._size if self._size is not None else 18 * config.size
        h = lk.px(base)
        self.setFixedSize(int(h * ASPECT.get(self.style, 1.0)), int(h))
        self.update()

    def now(self) -> float:
        return super().now() * (self._speed if self._speed is not None else config.speed)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint(p, self.style, QRectF(self.rect()).adjusted(1, 1, -1, -1), self.now(), look().color(self.color_key))
        p.end()


class StyledProgress(_Ticking):
    """Progress as the Fallout wheel, the glowing dots or the pencil (drop-in for CircularProgress)."""

    def __init__(self, parent=None, size: int = 96, style: str = "roulette"):
        super().__init__(parent)
        self.style = style
        self.value = 0.0
        self.shown = 0.0
        w = size * (ASPECT.get(style, 1.0) if style == "roulette" else 1.0)
        self.setFixedSize(look().px(w), look().px(size))

    def set_value(self, v: float) -> None:
        v = max(0.0, min(100.0, float(v)))
        start, self.value = self.shown, v
        if motion.reduced():
            self.shown = v
            self.update()
            return

        def step(k):
            self.shown = start + (v - start) * k
            self.update()

        motion.tween(self, 700, step, motion.ease_out)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lk = look()
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        t = self.now()
        c = lk.color("brand")
        if self.style == "roulette":
            paint_fallout(p, r, -t / 6.0 * 360, t / 3.0 * 360, value=self.shown)
        elif self.style == "glowdots":
            paint_glowdots(p, r, t, c, value=self.shown)
        elif self.style == "pencil":
            paint_pencil(p, r, t, c, lk, done=3.0 * self.shown / 100)
        p.end()


class StyledCheck(QWidget):
    """The saved check in the pencil / Fallout / glowing-dots styles (drop-in for magic.CheckMark)."""

    def __init__(self, parent=None, size: int = 72, style: str = "pencil"):
        super().__init__(parent)
        self.style = style
        self.p = 0.0
        w = size * (ASPECT.get(style, 1.0) if style == "roulette" else 1.0)
        self.setFixedSize(look().px(w), look().px(size))

    def play(self, done=None) -> None:
        if motion.reduced():
            self.p = 1.0
            self.update()
            if done:
                done()
            return
        motion.tween(self, 1100, self._set, motion.linear, done)

    def _set(self, p: float) -> None:
        self.p = p
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lk = look()
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        c = lk.color("brand")
        k = max(0.0001, self.p)
        if self.style == "roulette":                      # the badge pops, the wheel settles, a check draws
            pop = back_out(min(1.0, k / 0.4))
            paint_fallout(p, r, 200 * (1 - smoother(k)), 340 * smoother(k), check=max(0.0, (k - 0.45) / 0.55),
                          pop=pop)
        elif self.style == "glowdots":
            paint_glowdots(p, r, k * 0.8, c, check=k)
        else:
            paint_pencil(p, r, 0.0, c, lk, check=k)
        p.end()


def progress_widget(parent=None, size: int = 96) -> QWidget:
    """The progress shown while options are saved: ring, bubble, Fallout wheel, glowing dots or pencil."""
    if config.progress == "bubble":
        return LiquidGauge(parent, size)
    if config.progress in ("roulette", "glowdots", "pencil"):
        return StyledProgress(parent, size, config.progress)
    from .magic import CircularProgress

    return CircularProgress(parent, size)


def check_widget(parent=None, size: int = 72) -> QWidget:
    """The saved check after options are applied (Settings)."""
    if config.check in ("pencil", "roulette", "glowdots"):
        return StyledCheck(parent, size, config.check)
    from .magic import CheckMark

    return CheckMark(parent, size)


__all__ = ["LOADERS", "PROGRESS", "SPEEDS", "SIZES", "configure", "config", "Loader", "LiquidGauge", "paint",
           "paint_gauge", "progress_widget", "check_widget", "StyledProgress", "StyledCheck", "CHECKS", "paint_fallout",
           "paint_glowdots", "paint_pencil", "pencil_state", "glow_scale", "glow_fade", "fallout_pockets_lit", "keyframe_value", "device_state", "morph_radii", "gauge_color",
           "ring_dash", "blob_path"]
