"""Notifications (Settings -> Notifications, Animation gallery): the classic toast, or two animated pop-ups
rewritten from CodePen pens (public pens are MIT licensed) as Qt painting, driven by the clock at the app's
frame rate:

  "xbox": the Xbox notification by internette (codepen.io/internette/pen/VLGmJm). A coloured circle grows,
      the logo pops in the middle and slides to the left while the circle stretches into a pill, then
      the text unrolls. It plays backwards to leave. Its 14 colours are kept. The logo can be an icon,
      your own picture, or nothing. The pen's steps (grow, then wait, then stretch) are blended into one
      continuous motion.
  "achievement": the Xbox One achievement banner by djekl (codepen.io/djekl/pen/jqVKXV). Five green circles
      ripple out one after another, the trophy pops, the banner opens wide, "Achievement unlocked" rises
      and fades, and the message slides up into place. It closes the same way.

Only one shows at a time; a few more wait their turn.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import motion
from .look import look

STYLES = {"Classic toast": "toast", "Xbox (circle to pill)": "xbox", "Achievement unlocked": "achievement"}
# internette's 14 swatches, in the pen's order
COLORS = {"Theme accent": "accent", "Light green": "#53af2c", "Teal": "#10745a", "Light blue": "#1781d3",
          "Navy": "#0f3392", "Magenta": "#b100f9", "Hot pink": "#de0972", "Red": "#de1615",
          "Green": "#117c19", "Light teal": "#31b4af", "Royal blue": "#233ef7", "Purple": "#7000f9",
          "Pink": "#fc66dc", "Dark red": "#a7071d", "Orange": "#fc572b", "Xbox green": "#107c10"}
MEDIA = {"Icon": "icon", "Picture": "picture", "Nothing": "none"}
ICONS = {"Trophy": "trophy", "Game pad": "sports_esports", "Puzzle piece (mod)": "extension", "Star": "star",
         "Bolt": "bolt", "Rocket": "rocket_launch", "Heart": "favorite", "Tick": "check_circle",
         "Party": "celebration"}
SECONDS = {"Short (3 s)": 3.0, "Normal (4.5 s)": 4.5, "Long (7 s)": 7.0, "Very long (10 s)": 10.0}
POSITIONS = {"Bottom middle": "bottom", "Top middle": "top", "Top right": "topright"}
EASES = {"Smooth": "smooth", "Bouncy": "bouncy", "Snappy": "snappy", "Gentle": "gentle", "Linear": "linear",
         "The app's feel (Animation gallery)": "feel"}
SPEEDS = {"Slow (0.6×)": 0.6, "Relaxed (0.8×)": 0.8, "Normal": 1.0, "Quick (1.3×)": 1.3, "Fast (1.7×)": 1.7}


class Config:
    style = "toast"
    color = "accent"
    media = "icon"
    icon = "trophy"
    picture = ""
    seconds = 4.5
    position = "bottom"
    title = ""               # first line ("" = the app's name / "Achievement unlocked")
    show_logo = True         # the trophy / icon / picture in the circle
    ease = "smooth"          # how the parts tween: smooth | bouncy | snappy | gentle | linear | feel
    speed = 1.0


config = Config()


def configure(style: str = "toast", color: str = "accent", media: str = "icon", icon: str = "trophy",
              picture: str = "", seconds: float = 4.5, position: str = "bottom", title: str = "",
              show_logo: bool = True, ease: str = "smooth", speed: float = 1.0) -> None:
    config.style = style if style in STYLES.values() else "toast"
    config.color = color if (color == "accent" or str(color).startswith("#")) else "accent"
    config.media = media if media in MEDIA.values() else "icon"
    config.icon = icon or "trophy"
    config.picture = picture or ""
    try:
        config.seconds = max(1.5, min(20.0, float(seconds)))
    except (TypeError, ValueError):
        config.seconds = 4.5
    config.position = position if position in POSITIONS.values() else "bottom"
    config.title = title or ""
    config.show_logo = bool(show_logo)
    config.ease = ease if ease in EASES.values() else "smooth"
    try:
        config.speed = max(0.3, min(3.0, float(speed)))
    except (TypeError, ValueError):
        config.speed = 1.0


# --------------------------------------------------------------------------- #
# timing maths (no Qt, tested)
# --------------------------------------------------------------------------- #
def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def smoother(x: float) -> float:
    x = _clamp(x)
    return x * x * x * (x * (x * 6 - 15) + 10)


def back_out(x: float, s: float = 1.2) -> float:
    """Ease out with a little overshoot (the pop), continuous at both ends."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    x -= 1
    return x * x * ((s + 1) * x + s) + 1


def pop(x: float, s: float = 1.2) -> float:
    """Things that pop in (circle, logo, rings, trophy), in the chosen tween."""
    e = config.ease
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if e == "bouncy":
        return back_out(x, s * 2 + 0.6)
    if e == "snappy":
        return 1 - (1 - x) ** 3
    if e == "gentle":
        return smoother(x)
    if e == "linear":
        return x
    if e == "feel":
        from .physics import feel

        return feel.curve()[0](x)
    return back_out(x, s)


def glide(x: float) -> float:
    """Things that slide or stretch (pill width, logo slide, text), in the chosen tween."""
    e = config.ease
    x = _clamp(x)
    if x in (0.0, 1.0):
        return x
    if e == "bouncy":
        return back_out(x, 0.9)
    if e == "snappy":
        return 1 - (1 - x) ** 5
    if e == "linear":
        return x
    if e == "feel":
        from .physics import feel

        return feel.curve()[0](x)
    return smoother(x)


def seg(t: float, a: float, b: float) -> float:
    return _clamp((t - a) / (b - a)) if b > a else float(t >= b)


XBOX_IN = 1.7          # seconds to open (the pen takes 3 s; same steps, overlapped)
ACH_IN = 2.5


def xbox_state(t: float, hold: float) -> dict:
    """The Xbox notification at t seconds: circle scale, pill width (0 = circle, 1 = full), logo scale and
    position (0 = centre, 1 = left), text reveal. Leaving plays the opening backwards, a little faster."""
    if t > XBOX_IN + hold:                          # leaving: mirror time
        t = XBOX_IN - (t - XBOX_IN - hold) / 0.75
    t = max(0.0, t)
    return {
        "circle": pop(seg(t, 0.0, 0.5), 0.9),
        "logo": pop(seg(t, 0.2, 0.7), 1.4),
        "wide": glide(seg(t, 0.55, 1.3)),
        "slide": glide(seg(t, 0.6, 1.3)),
        "text": glide(seg(t, 1.0, 1.7)),
    }


def xbox_total(hold: float) -> float:
    return XBOX_IN + hold + XBOX_IN * 0.75


ACH_RINGS = ((0.00, "#139313"), (0.12, "#107C10"), (0.24, "#0d650d"), (0.36, "#107C10"), (0.48, "#139313"))


def achievement_state(t: float, hold: float) -> dict:
    """djekl's banner at t seconds: each ring's scale, trophy pop, banner width (0..1), the header's
    opacity and lift, the message's opacity and rise."""
    end = ACH_IN + hold
    leave = _clamp((t - end) / 1.2)                 # closing takes 1.2 s
    rings = []
    for delay, _c in ACH_RINGS:
        grow = pop(seg(t, delay, delay + 0.45), 0.6)
        shrink = 1 - smoother(seg(leave, 0.55 + delay * 0.4, 0.85 + delay * 0.4))
        rings.append(grow * shrink)
    trophy = pop(seg(t, 0.4, 0.85), 2.2) * (1 - smoother(seg(leave, 0.5, 0.8)))
    wide = glide(seg(t, 0.75, 1.45)) * (1 - smoother(seg(leave, 0.05, 0.55)))
    head_in = glide(seg(t, 1.2, 1.6))
    head_out = glide(seg(t, 1.9 + hold * 0.4, 2.5 + hold * 0.4))     # "Achievement unlocked" rises away
    msg_in = glide(seg(t, 1.6, 2.2))
    gone = smoother(seg(leave, 0.0, 0.3))
    # two lines while both show (header above, message below), then the message moves up to the middle
    # as the header leaves upwards - they never share a line, so they never overlap
    return {"rings": rings, "trophy": trophy, "wide": wide, "head": head_in * (1 - head_out) * (1 - gone),
            "head_y": -0.22 - 0.45 * head_out, "msg": msg_in * (1 - gone),
            "msg_y": 0.22 * (1 - head_out) + 0.35 * (1 - msg_in), "done": leave >= 1.0}


def achievement_total(hold: float) -> float:
    return ACH_IN + hold + 1.2


def color_for(kind: str = "ok") -> QColor:
    if kind == "error":
        return QColor("#de1615")
    if kind == "warn":
        return QColor("#fc572b")
    if config.color == "accent":
        return look().color("brand")
    return QColor(config.color)


# --------------------------------------------------------------------------- #
# drawing helpers
# --------------------------------------------------------------------------- #
def trophy_path(c: QPointF, s: float) -> QPainterPath:
    """A simple trophy (cup, handles, stem, base) about c, s wide - drawn here, not taken from a font."""
    p = QPainterPath()
    w, h = s, s
    x0, y0 = c.x() - w / 2, c.y() - h / 2
    cup = QPainterPath(QPointF(x0 + w * 0.22, y0 + h * 0.08))
    cup.lineTo(x0 + w * 0.78, y0 + h * 0.08)
    cup.cubicTo(QPointF(x0 + w * 0.78, y0 + h * 0.45), QPointF(x0 + w * 0.66, y0 + h * 0.6),
                QPointF(x0 + w * 0.5, y0 + h * 0.6))
    cup.cubicTo(QPointF(x0 + w * 0.34, y0 + h * 0.6), QPointF(x0 + w * 0.22, y0 + h * 0.45),
                QPointF(x0 + w * 0.22, y0 + h * 0.08))
    cup.closeSubpath()
    p.addPath(cup)
    p.addRect(QRectF(x0 + w * 0.45, y0 + h * 0.58, w * 0.1, h * 0.18))
    p.addRoundedRect(QRectF(x0 + w * 0.3, y0 + h * 0.76, w * 0.4, h * 0.14), w * 0.03, w * 0.03)
    return p


def trophy_handles(c: QPointF, s: float) -> QPainterPath:
    p = QPainterPath()
    x0, y0 = c.x() - s / 2, c.y() - s / 2
    for side in (-1, 1):
        cx = x0 + s * (0.5 + side * 0.28)
        p.moveTo(cx, y0 + s * 0.14)
        p.cubicTo(QPointF(cx + side * s * 0.2, y0 + s * 0.14), QPointF(cx + side * s * 0.2, y0 + s * 0.4),
                  QPointF(cx - side * s * 0.04, y0 + s * 0.42))
    return p


_PICS: dict = {}


def _picture(path: str) -> Optional[QPixmap]:
    if not path:
        return None
    if path not in _PICS:
        pm = QPixmap(path) if Path(path).is_file() else QPixmap()
        _PICS[path] = None if pm.isNull() else pm
    return _PICS[path]


def draw_media(p: QPainter, c: QPointF, size: float, media: str, icon: str, picture: str,
               fg: QColor = QColor(255, 255, 255)) -> None:
    """The logo: icon, your picture (cropped round), or nothing."""
    if size < 1 or media == "none":
        return
    if media == "picture":
        pm = _picture(picture)
        if pm is not None:
            p.save()
            clip = QPainterPath()
            clip.addEllipse(c, size / 2, size / 2)
            p.setClipPath(clip)
            sc = max(size / pm.width(), size / pm.height())
            w, h = pm.width() * sc, pm.height() * sc
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(c.x() - w / 2, c.y() - h / 2, w, h), pm, QRectF(pm.rect()))
            p.restore()
            return
    if icon == "trophy" or media == "picture":      # no picture chosen yet: fall back to the trophy
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        p.drawPath(trophy_path(c, size * 0.8))
        p.setPen(QPen(fg, max(1.0, size * 0.07), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(trophy_handles(c, size * 0.8))
        return
    from .icons import pixmap

    px = pixmap(icon, max(8, int(size * 0.78)), fg)
    d = px.devicePixelRatio() or 1.0
    p.drawPixmap(QPointF(c.x() - px.width() / d / 2, c.y() - px.height() / d / 2), px)


# --------------------------------------------------------------------------- #
# the pop-up
# --------------------------------------------------------------------------- #
class Popup(QWidget):
    """One animated notification, painted over its host (clicks go through). Removes itself when done."""

    def __init__(self, host: QWidget, text: str, kind: str = "ok", style: Optional[str] = None,
                 title: Optional[str] = None, anchor: Optional[str] = None, on_done=None):
        super().__init__(host)
        self.host, self.text, self.kind = host, text, kind
        self.style = style or config.style
        if self.style == "toast":
            self.style = "xbox"
        self.title = title if title is not None else (config.title or ("Achievement unlocked"
                                                                       if self.style == "achievement" else ""))
        self.anchor = anchor or config.position
        self.on_done = on_done
        self.speed = config.speed
        self.hold = config.seconds * self.speed       # the hold stays the chosen seconds at any speed
        self.color = color_for(kind)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.t0 = time.monotonic()
        self._timer = motion.frame_timer(self, self._tick)
        host.installEventFilter(self)
        self._place()
        self.show()
        self.raise_()
        if motion.reduced():                         # no motion: show it opened, then go
            self.t0 -= (XBOX_IN if self.style == "xbox" else ACH_IN)
        self._timer.start()

    # ---- size and place --------------------------------------------------------------------------- #
    def h(self) -> float:
        return look().px(72 if self.style == "xbox" else 80)

    def logo(self) -> bool:
        return config.show_logo and config.media != "none"

    def fonts(self):
        """(first line, message) fonts - the same ones the text is drawn with, so the width fits it."""
        lk = look()
        if self.style == "achievement":
            return lk.font(12, bold=True), lk.font(11)
        return lk.font(9, bold=True), lk.font(11, bold=not self.title)

    def left(self) -> float:
        """Where the text starts inside the pill: after the circle, or a little in when there's no logo."""
        if self.style == "xbox" and not self.logo():
            return self.h() * 0.45
        return self.h() * 1.1

    def text_width(self) -> float:
        tf, mf = self.fonts()
        return max(QFontMetricsF(tf).horizontalAdvance(self.title or ""),
                   QFontMetricsF(mf).horizontalAdvance(self.text))

    def full_width(self) -> float:
        """The pill stretches to fit the whole text (up to the window's width)."""
        lk = look()
        least = self.h() * (3.2 if self.logo() or self.style == "achievement" else 2.2)
        want = self.left() + self.text_width() + lk.px(30)
        return max(least, min(self.host.width() - lk.px(40), want))

    def _place(self) -> None:
        lk = look()
        w, h = int(self.full_width() + lk.px(30)), int(self.h() + lk.px(30))
        hw = self.host.width()
        if self.anchor == "topright":
            x, y = hw - w - lk.px(8), lk.px(8)
        elif self.anchor == "top":
            x, y = (hw - w) // 2, lk.px(8)
        else:
            x, y = (hw - w) // 2, self.host.height() - h - lk.px(24)
        self.setGeometry(int(x), int(y), w, h)

    def eventFilter(self, obj, ev) -> bool:
        from PySide6.QtCore import QEvent

        try:
            if obj is self.host and ev.type() == QEvent.Resize:
                self._place()
        except RuntimeError:
            pass
        return False

    def elapsed(self) -> float:
        return (time.monotonic() - self.t0) * self.speed

    def total(self) -> float:
        return xbox_total(self.hold) if self.style == "xbox" else achievement_total(self.hold)

    def _tick(self) -> None:
        if self.elapsed() >= self.total():
            self.close_now()
            return
        self.update()

    def close_now(self) -> None:
        try:
            self._timer.stop()
            self.host.removeEventFilter(self)
            self.hide()
            self.deleteLater()
        except RuntimeError:
            pass
        if self.on_done is not None:
            cb, self.on_done = self.on_done, None
            cb()

    # ---- painting --------------------------------------------------------------------------------- #
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.style == "achievement":
            self._paint_achievement(p)
        else:
            self._paint_xbox(p)
        p.end()

    def _shadow(self, p: QPainter, r: QRectF, rad: float, a: float) -> None:
        for i in range(4):
            g = QColor(0, 0, 0)
            g.setAlphaF(0.06 * a)
            k = look().px(2 + i * 3)
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(r.adjusted(-k, -k + look().px(3), k, k + look().px(3)), rad + k, rad + k)

    def _texts(self, p: QPainter, box: QRectF, title_a: float, msg_a: float, title_dy: float = 0.0,
               msg_dy: float = 0.0, clip_w: Optional[float] = None) -> None:
        p.save()
        if clip_w is not None:
            p.setClipRect(QRectF(box.left(), self.rect().top(), clip_w, self.height()))
        white = QColor(255, 255, 255)
        if self.title:
            white.setAlphaF(_clamp(title_a) * 0.85)
            p.setPen(white)
            p.setFont(self.fonts()[0])
            p.drawText(box.adjusted(0, title_dy, 0, -box.height() / 2 + title_dy), Qt.AlignLeft | Qt.AlignBottom,
                       self.title)
            sub = box.adjusted(0, box.height() / 2 + msg_dy, 0, msg_dy)
            align = Qt.AlignLeft | Qt.AlignTop
        else:
            sub, align = box.translated(0, msg_dy), Qt.AlignLeft | Qt.AlignVCenter
        white.setAlphaF(_clamp(msg_a))
        p.setPen(white)
        f = self.fonts()[1]
        p.setFont(f)
        fm = QFontMetricsF(f)
        p.drawText(sub, align, fm.elidedText(self.text, Qt.ElideRight, box.width()))
        p.restore()

    def _paint_xbox(self, p: QPainter) -> None:
        st = xbox_state(self.elapsed(), self.hold)
        h = self.h()
        full = self.full_width()
        cx, cy = self.width() / 2, self.height() / 2
        if self.anchor == "topright":
            cx = self.width() - look().px(15) - full / 2
        d = h * st["circle"]
        if d < 1:
            return
        w = d + (full - h) * st["wide"]
        r = QRectF(cx - w / 2, cy - d / 2, w, d)
        self._shadow(p, r, d / 2, st["circle"])
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawRoundedRect(r, d / 2, d / 2)
        logo = h * 0.75 * st["logo"]
        lx = cx + (r.left() + h / 2 - cx) * st["slide"]
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(r, d / 2, d / 2)
        p.setClipPath(clip)
        if self.logo():
            draw_media(p, QPointF(lx, cy), logo, config.media, config.icon, config.picture)
        p.restore()
        if st["text"] > 0:
            left = self.left()
            box = QRectF(r.left() + left, cy - h * 0.36, full - left - look().px(22), h * 0.72)
            self._texts(p, box, st["text"], st["text"], clip_w=box.width() * st["text"])

    def _paint_achievement(self, p: QPainter) -> None:
        st = achievement_state(self.elapsed(), self.hold)
        h = self.h()
        full = self.full_width()
        cx, cy = self.width() / 2, self.height() / 2
        if self.anchor == "topright":
            cx = self.width() - look().px(15) - full / 2
        base = self.color if config.color != "accent" or self.kind != "ok" else QColor("#107C10")
        w = h + (full - h) * st["wide"]
        r = QRectF(cx - w / 2, cy - h / 2, w, h)
        left_c = QPointF(r.left() + h / 2, cy)
        if st["wide"] > 0.001:
            self._shadow(p, r, h / 2, st["wide"])
            p.setPen(Qt.NoPen)
            p.setBrush(base)
            p.drawRoundedRect(r, h / 2, h / 2)
        shades = (base.lighter(118), base, base.darker(130), base, base.lighter(118))
        p.setPen(Qt.NoPen)
        for k, col in zip(st["rings"], shades):
            if k > 0.001:
                p.setBrush(col)
                p.drawEllipse(left_c, h / 2 * k, h / 2 * k)
        if self.logo():
            draw_media(p, left_c, h * 0.62 * st["trophy"], config.media, config.icon, config.picture)
        if st["wide"] > 0.05:
            box = QRectF(r.left() + h * 1.1, cy - h * 0.38, full - h * 1.1 - look().px(22), h * 0.76)
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(r, h / 2, h / 2)
            p.setClipPath(clip)
            tf, mf = self.fonts()
            line = h * 0.34
            head = QColor(255, 255, 255)
            head.setAlphaF(_clamp(st["head"]))
            if head.alphaF() > 0.001:
                p.setPen(head)
                p.setFont(tf)
                p.drawText(QRectF(box.left(), cy + h * st["head_y"] - line / 2, box.width(), line), Qt.AlignCenter,
                           QFontMetricsF(tf).elidedText(self.title, Qt.ElideRight, box.width()))
            msg = QColor(255, 255, 255)
            msg.setAlphaF(_clamp(st["msg"]))
            p.setPen(msg)
            p.setFont(mf)
            text = QFontMetricsF(mf).elidedText(self.text, Qt.ElideRight, box.width())
            p.drawText(QRectF(box.left(), cy + h * st["msg_y"] - line / 2, box.width(), line), Qt.AlignCenter, text)
            p.restore()


# --------------------------------------------------------------------------- #
# queue: one at a time per window
# --------------------------------------------------------------------------- #
def show(window: QWidget, text: str, kind: str = "ok", style: Optional[str] = None,
         title: Optional[str] = None) -> None:
    style = style or config.style
    if style == "toast":
        from .controls import toast

        toast(window, text, kind)
        return
    q = getattr(window, "_notify_queue", None)
    if q is None:
        q = window._notify_queue = []
    if len(q) >= 4:                              # don't build up a long line: keep the newest
        q.pop(1)
    q.append((text, kind, style, title))
    if len(q) == 1:
        _next(window)


def _next(window: QWidget) -> None:
    q = getattr(window, "_notify_queue", [])
    if not q:
        return
    text, kind, style, title = q[0]

    def done():
        try:
            q.pop(0)
        except IndexError:
            pass
        _next(window)

    Popup(window, text, kind, style, title, on_done=done)


def demo(host: QWidget, style: str) -> Popup:
    """For the gallery: plays inside the demo card."""
    return Popup(host, "12 mods installed - ready to play", "ok", style, anchor="bottom")


__all__ = ["STYLES", "COLORS", "MEDIA", "ICONS", "SECONDS", "POSITIONS", "configure", "config", "show",
           "Popup", "demo", "xbox_state", "achievement_state", "xbox_total", "achievement_total"]

