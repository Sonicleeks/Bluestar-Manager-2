"""Page, tab, button and dialog transitions.

transitions.dev — timings, distances, blur amounts and easing curves from Transitions.dev
(https://github.com/Jakubantalik/transitions.dev, (c) 2026 Jakub Antalik / Transitions.dev, used under its
license: free to use and modify inside your own product). The CSS originals are re-created here with Qt
painting, because Qt widgets have no CSS transitions:

  Page side-by-side  -> "slide": old page exits, new one enters, 8px travel, 3px cross-blur, 250ms
  Modal open/close   -> "scale": 0.96 -> 1 with fade, 250ms (also the dialog fade-in)
  Panel reveal       -> "rise":  translateY + fade + 2px cross-blur, 400ms
  Texts reveal-ish   -> "fade":  plain cross-fade with blur
  Like button pop    -> button "pop": 1 -> 0.82 -> 1, cubic-bezier(0.34, 1.96, 0.64, 1), 350ms
  (press feedback)   -> button "press": shrink to 0.96 while held, spring back with --ease-bounce
                        (drawn inside the button's own rect, so it can't move out of place)

Every one of them is skipped when Settings -> Reduce motion is on (their prefers-reduced-motion guard).
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractButton, QDialog, QTabBar, QWidget

from . import motion

# ---- transitions.dev motion tokens (from skills/transitions-dev/_root.css) ---------------------------- #
# transitions.dev
DURATION_QUICK = 150
DURATION_FAST = 250          # page slide, modal open, tabs sliding
DURATION_MEDIUM = 350        # like pop, toast
DURATION_SLOW = 400          # panel open
PAGE_DISTANCE = 8            # --page-slide-distance
PAGE_BLUR = 3                # --page-blur
PANEL_BLUR = 2               # --panel-blur
MODAL_SCALE = 0.96           # --modal-scale
PRESS_SCALE = 0.96
LIKE_DIP = 0.82              # t-like-pop keyframe 30%


def cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> Callable[[float], float]:
    """CSS cubic-bezier() as a function of progress (solves x(t) = p, returns y(t))."""
    def sample(a1, a2, t):
        return ((1 - 3 * a2 + 3 * a1) * t + (3 * a2 - 6 * a1)) * t * t + 3 * a1 * t

    def slope(a1, a2, t):
        return 3 * (1 - 3 * a2 + 3 * a1) * t * t + 2 * (3 * a2 - 6 * a1) * t + 3 * a1

    def f(p: float) -> float:
        if p <= 0:
            return 0.0
        if p >= 1:
            return 1.0
        t = p
        for _ in range(8):  # Newton
            x = sample(x1, x2, t) - p
            d = slope(x1, x2, t)
            if abs(x) < 1e-6:
                break
            if abs(d) < 1e-6:
                break
            t -= x / d
        if not 0 <= t <= 1 or abs(sample(x1, x2, t) - p) > 1e-4:  # bisection fallback
            lo, hi, t = 0.0, 1.0, p
            for _ in range(40):
                x = sample(x1, x2, t)
                if abs(x - p) < 1e-6:
                    break
                lo, hi = (t, hi) if x < p else (lo, t)
                t = (lo + hi) / 2
        return sample(y1, y2, t)

    return f


SMOOTH_OUT = cubic_bezier(0.22, 1, 0.36, 1)      # --ease-smooth-out
EASE_IN_OUT = cubic_bezier(0.42, 0, 0.58, 1)     # ease-in-out
BOUNCE = cubic_bezier(0.34, 1.36, 0.64, 1)       # --ease-bounce
LIKE_POP = cubic_bezier(0.34, 1.96, 0.64, 1)     # --like-pop-ease

PAGE_STYLES = {
    "Slide side by side": "slide",
    "Fade with blur": "fade",
    "Rise (panel reveal)": "rise",
    "Scale (modal)": "scale",
    "CRT reveal (wipes down)": "reveal",
    "None": "none",
}
BUTTON_STYLES = {"Press & bounce back": "press", "Pop (like button)": "pop", "None": "none"}
SPEEDS = {"Snappy (0.7×)": 0.7, "Normal": 1.0, "Relaxed (1.4×)": 1.4, "Slow (2×)": 2.0}
DISTANCES = {"Subtle (8px)": 8, "Medium (24px)": 24, "Large (60px)": 60}


class Config:
    page = "slide"
    tabs = True
    tab_style = "crossfade"
    buttons = "press"
    dialogs = True
    speed = 1.0
    distance = PAGE_DISTANCE


config = Config()


def configure(page: str = "slide", tabs: bool = True, buttons: str = "press", dialogs: bool = True,
              speed: float = 1.0, distance: int = PAGE_DISTANCE, tab_style: str = "crossfade") -> None:
    config.page = page if page in PAGE_STYLES.values() else "slide"
    config.tab_style = tab_style if tab_style in ("crossfade", "fade", "slide", "push", "rise", "drop", "zoom",
                                                  "flip", "reveal", "none") else "crossfade"
    config.tabs, config.dialogs = bool(tabs), bool(dialogs)
    config.buttons = buttons if buttons in BUTTON_STYLES.values() else "press"
    config.speed = max(0.3, min(3.0, float(speed or 1.0)))
    config.distance = int(distance or PAGE_DISTANCE)


def _ms(base: int) -> int:
    return max(1, int(base * config.speed))


def frame(style: str, p: float, direction: int, distance: float):
    """(old, new) states for progress p: each is (opacity, dx, dy, scale, blur fraction)."""
    if style == "slide":
        old = (1 - p, -direction * distance * p, 0.0, 1.0, p)
        new = (p, direction * distance * (1 - p), 0.0, 1.0, 1 - p)
    elif style == "rise":
        old = (1 - p, 0.0, -distance * 0.5 * p, 1.0, p)
        new = (p, 0.0, distance * 1.5 * (1 - p), 1.0, 1 - p)
    elif style == "scale":
        old = (1 - p, 0.0, 0.0, 1 - (1 - MODAL_SCALE) * p * 0.5, p)
        new = (p, 0.0, 0.0, MODAL_SCALE + (1 - MODAL_SCALE) * p, 1 - p)
    elif style == "crossfade":                     # plain dissolve, no blur
        old = (1 - p, 0.0, 0.0, 1.0, 0.0)
        new = (p, 0.0, 0.0, 1.0, 0.0)
    elif style == "push":                          # the new one pushes the old one out (full width)
        old = (1.0, -direction * distance * p, 0.0, 1.0, 0.0)
        new = (1.0, direction * distance * (1 - p), 0.0, 1.0, 0.0)
    elif style == "drop":                          # the new one drops in from above
        old = (1 - p, 0.0, distance * 0.6 * p, 1.0, p * 0.5)
        new = (min(1.0, p * 1.6), 0.0, -distance * 2.0 * (1 - p), 1.0, (1 - p) * 0.5)
    elif style == "zoom":                          # old grows and fades, new zooms in from small
        old = (1 - p, 0.0, 0.0, 1 + 0.08 * p, p)
        new = (p, 0.0, 0.0, 0.88 + 0.12 * p, 1 - p)
    elif style == "reveal":                        # HEROS terminal: the new page is drawn top to bottom
        old = (1.0, 0.0, 0.0, 1.0, 0.0, 1.0, 1.0)
        new = (1.0, 0.0, 0.0, 1.0, 0.0, 1.0, max(0.0, min(1.0, p)))
    elif style == "flip":                          # turns over like a card (squash, then unsquash)
        if p < 0.5:
            k = 1 - p * 2
            old = (1.0, 0.0, 0.0, 1.0, 0.0, max(0.001, k))
            new = (0.0, 0.0, 0.0, 1.0, 0.0, 0.001)
        else:
            k = (p - 0.5) * 2
            old = (0.0, 0.0, 0.0, 1.0, 0.0, 0.001)
            new = (1.0, 0.0, 0.0, 1.0, 0.0, max(0.001, k))
    else:  # fade (with a little blur)
        old = (1 - p, 0.0, 0.0, 1.0, p)
        new = (p, 0.0, 0.0, 1.0, 1 - p)
    return old, new


def _blurred(pix: QPixmap, radius: float) -> QPixmap:
    """Cheap blur: scale down and back up smoothly (good enough for a 2-3px cross-blur)."""
    if pix.isNull() or radius <= 0:
        return pix
    f = 1.0 / (1.0 + radius)
    # keep it small: it's drawn stretched over the sharp copy (with smooth scaling), which looks the same
    # and skips scaling a whole page back up - that was a noticeable hitch on every page change
    return pix.scaled(max(1, int(pix.width() * f)), max(1, int(pix.height() * f)),
                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


# --------------------------------------------------------------------------- #
# page / tab content transitions (snapshot overlay)
# --------------------------------------------------------------------------- #
class _Overlay(QWidget):
    def __init__(self, host: QWidget, old: QPixmap, style: str, direction: int):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(host.rect())
        self.old, self.new = old, None
        self.old_blur = self.new_blur = None
        self.style, self.direction, self.p = style, direction, 0.0
        blur = PAGE_BLUR if style == "slide" else PANEL_BLUR
        self.blur = blur
        self.old_blur = _blurred(old, blur)
        self.anim = None
        self.show()
        self.raise_()

    def set_new(self, pix: QPixmap) -> None:
        self.new, self.new_blur = pix, _blurred(pix, self.blur)

    def set_p(self, p: float) -> None:
        self.p = p
        self.update()

    def _draw(self, painter: QPainter, pix, pix_blur, state) -> None:
        if pix is None or pix.isNull():
            return
        opacity, dx, dy, scale, blur = state[:5]
        sx = state[5] if len(state) > 5 else 1.0      # extra horizontal squash (flip)
        reveal = state[6] if len(state) > 6 else 1.0  # how much of it is uncovered, from the top (reveal)
        if opacity <= 0.001 or reveal <= 0.0:
            return
        painter.save()
        if reveal < 1.0:
            painter.setClipRect(QRectF(0, 0, self.width(), self.height() * reveal))
        dpr = pix.devicePixelRatio() or 1.0
        w, h = pix.width() / dpr, pix.height() / dpr
        painter.translate(dx + w / 2, dy + h / 2)
        painter.scale(scale * sx, scale)
        target = QRectF(-w / 2, -h / 2, w, h)
        blur = max(0.0, min(1.0, blur))
        painter.setOpacity(opacity * (1 - blur))
        painter.drawPixmap(target, pix, QRectF(pix.rect()))
        if blur > 0.01 and pix_blur is not None:
            painter.setOpacity(opacity * blur)
            painter.drawPixmap(target, pix_blur, QRectF(pix_blur.rect()))
        painter.restore()

    def paintEvent(self, _e) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        dist = self.width() if self.style == "push" else config.distance
        old, new = frame(self.style, self.p, self.direction, dist)
        from .look import look

        painter.fillRect(self.rect(), look().color("bg"))
        self._draw(painter, self.old, self.old_blur, old)
        self._draw(painter, self.new, self.new_blur, new)
        if len(new) > 6 and 0.0 < new[6] < 1.0:      # the bright scan edge of the reveal
            y = self.height() * new[6]
            edge = look().color("brand")
            g = QLinearGradient(0, y - 18, 0, y + 2)
            clear = QColor(edge)
            clear.setAlphaF(0.0)
            edge.setAlphaF(0.45 * (1 - new[6]) + 0.15)
            g.setColorAt(0.0, clear)
            g.setColorAt(0.9, edge)
            g.setColorAt(1.0, clear)
            painter.fillRect(QRectF(0, y - 18, self.width(), 20), QBrush(g))
        painter.end()


class PageTransition:
    """Wraps one content swap: call begin() before replacing the widget, then end(new_widget)."""

    def __init__(self, host: QWidget, style: Optional[str] = None, direction: int = 1):
        self.host, self.direction = host, direction
        self.style = style or config.page
        self.overlay: Optional[_Overlay] = None

    def begin(self, old_widget: Optional[QWidget]) -> None:
        cancel(self.host)
        if self.style == "none" or motion.reduced() or old_widget is None or not self.host.isVisible():
            return
        try:
            old = old_widget.grab()
        except RuntimeError:
            return
        self.overlay = _Overlay(self.host, old, self.style, self.direction)
        self.host._page_transition = self

    def end(self, new_widget: QWidget) -> None:
        ov = self.overlay
        settle(self.host, new_widget)        # the new page at its real size, scaled and laid out, right now
        if ov is None:
            return
        try:
            ov.setGeometry(self.host.rect())
            ov.raise_()
            ov.set_new(new_widget.grab())
        except RuntimeError:
            return self.finish()
        dur = {"rise": DURATION_SLOW, "scale": DURATION_FAST, "push": 320, "drop": 360, "zoom": 300,
               "flip": 360, "crossfade": 240, "reveal": 520}.get(self.style, DURATION_FAST)
        ease = EASE_IN_OUT if self.style in ("fade", "crossfade", "flip") else SMOOTH_OUT
        ov.anim = motion.tween(ov, _ms(dur), ov.set_p, ease, self.finish)

    def finish(self) -> None:
        ov, self.overlay = self.overlay, None
        if ov is not None:
            try:
                if ov.anim is not None:
                    ov.anim.stop()
                ov.hide()
                ov.deleteLater()
            except RuntimeError:
                pass
        if getattr(self.host, "_page_transition", None) is self:
            self.host._page_transition = None


def settle(host: QWidget, widget: QWidget) -> None:
    """Lay a freshly built page out at its final size before it's shown or snapshotted.

    Without this, the first frame of a new page used Qt's default sizes (and card grids one column),
    and only snapped into place a moment later - or when you clicked it."""

    try:
        widget.ensurePolished()
        lay = host.layout()
        if lay is not None:
            lay.activate()
        if widget.parentWidget() is host and lay is not None:
            r = lay.contentsRect()
            widget.setGeometry(r if r.isValid() and not r.isEmpty() else host.rect())
        own = widget.layout()
        if own is not None:
            own.activate()
        QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)   # nested layouts, now
        QCoreApplication.sendPostedEvents(widget, 0)
        for grid in widget.findChildren(QWidget):
            reflow = getattr(grid, "reflow_now", None)
            if reflow is not None:
                reflow()
        QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
    except RuntimeError:
        pass


def cancel(host: QWidget) -> None:
    t = getattr(host, "_page_transition", None)
    if t is not None:
        t.finish()


TAB_STYLES = {"Cross-fade": "crossfade", "Fade with blur": "fade", "Slide": "slide", "Push": "push",
              "Rise": "rise", "Drop in": "drop", "Zoom": "zoom", "Flip": "flip",
              "CRT reveal": "reveal", "None": "none"}


def attach_tabs(tabs) -> None:
    """Animate a QTabWidget's pages when the tab changes (click, keyboard or code), in the style chosen in
    Settings -> Transitions -> Switching tabs.

    Only the page area animates - the tab bar (Content / Not managed / Local files...) stays put - and the
    new page is fully laid out before it's shown, so nothing pops in."""
    from PySide6.QtWidgets import QStackedWidget

    stack = tabs.findChild(QStackedWidget)
    host = stack if stack is not None else tabs
    state = {"prev": tabs.currentWidget(), "prev_i": tabs.currentIndex()}

    def changed(index: int) -> None:
        old, old_i = state["prev"], state["prev_i"]
        new = tabs.currentWidget()
        state["prev"], state["prev_i"] = new, index
        style = config.tab_style
        if not config.tabs or style == "none" or old is None or new is None or old is new or index < 0:
            settle(host, new) if new is not None else None
            return
        t = PageTransition(host, style, 1 if index > old_i else -1)
        try:
            old.setGeometry(new.geometry())      # snapshot the old page at the size it was shown at
        except RuntimeError:
            return
        t.begin(old)
        t.end(new)

    tabs.currentChanged.connect(changed)


# --------------------------------------------------------------------------- #
# buttons
# --------------------------------------------------------------------------- #
class PressScale:
    """Mixin for the app's painted buttons: draws the button scaled about its own centre while pressed.

    The scaling happens inside the button's own rectangle (a snapshot taken at press time, drawn smaller), so
    the button can't drift or jump - unlike a QGraphicsEffect, which Qt can draw at the wrong offset inside
    scroll areas and on high-DPI screens. Scale never goes above 1, so nothing is ever clipped."""

    _press_scale = 1.0
    _press_pix = None
    _press_snap = False
    _icon_t0 = None        # icon animation (iconfx) start time
    _icon_timer = None

    def set_press_scale(self, s: float) -> None:
        s = max(0.5, min(1.0, float(s)))
        if s < 0.999 and self._press_pix is None:
            self._press_snap = True
            try:
                self._press_pix = self.grab()   # the button exactly as it looks now
            finally:
                self._press_snap = False
        self._press_scale = s
        if s >= 0.999:
            self._press_pix = None
        self.update()

    def paintEvent(self, e) -> None:
        pix = self._press_pix
        if self._press_snap or pix is None or self._press_scale >= 0.999:
            return super().paintEvent(e)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        s = self._press_scale
        target = QRectF((w - w * s) / 2, (h - h * s) / 2, w * s, h * s)
        painter.drawPixmap(target, pix, QRectF(pix.rect()))
        painter.end()


def _scalable(w) -> bool:
    return hasattr(w, "set_press_scale")


def _run(w: QWidget, ms: int, step, ease, done=None) -> None:
    old = getattr(w, "_press_anim", None)
    if old is not None:
        try:
            old.stop()
        except RuntimeError:
            pass
    w._press_anim = motion.tween(w, ms, step, ease, done)


def _settle(w) -> None:
    try:
        w.set_press_scale(1.0)
    except RuntimeError:
        pass


def press(w: QWidget) -> None:
    if config.buttons != "press" or motion.reduced() or not _scalable(w):
        return
    start = w._press_scale
    _run(w, _ms(100), lambda p: w.set_press_scale(start + (PRESS_SCALE - start) * p), SMOOTH_OUT)


def release(w: QWidget) -> None:
    if not _scalable(w):
        return
    if motion.reduced() or config.buttons == "none":
        _settle(w)
        return
    if config.buttons == "press":
        start = w._press_scale
        if start >= 0.999:
            return
        # spring back on the chosen feel (Motion spring; --ease-bounce if the feel is "smooth"). Any overshoot
        # past 1 is clamped, so the button never grows out of its slot
        from .physics import feel

        if feel.instant:
            _settle(w)
            return
        if feel.name == "smooth":
            ease, ms = BOUNCE, _ms(DURATION_MEDIUM)
        else:
            ease, ms = feel.curve(900)
            ms = _ms(ms)
        _run(w, ms, lambda p: w.set_press_scale(start + (1 - start) * p), ease, lambda: _settle(w))
    elif config.buttons == "pop":
        def step(p):  # keyframes 0% 1 -> 30% 0.82 -> 100% 1, on the like-pop curve
            if p < 0.3:
                w.set_press_scale(1 - (1 - LIKE_DIP) * SMOOTH_OUT(p / 0.3))
            else:
                w.set_press_scale(LIKE_DIP + (1 - LIKE_DIP) * LIKE_POP((p - 0.3) / 0.7))

        _run(w, _ms(DURATION_MEDIUM), step, motion.linear, lambda: _settle(w))


# --------------------------------------------------------------------------- #
# dialogs
# --------------------------------------------------------------------------- #
def dialog_open(d: QWidget) -> None:
    """Modal open: fade the window in (top-level windows can't be scaled, so this is the opacity half)."""
    if not config.dialogs or motion.reduced():
        return
    d.setWindowOpacity(0.0)
    motion.tween(d, _ms(DURATION_FAST), d.setWindowOpacity, SMOOTH_OUT, lambda: d.setWindowOpacity(1.0))


# --------------------------------------------------------------------------- #
# app-wide hook
# --------------------------------------------------------------------------- #
class Hooks(QObject):
    """Installed on the QApplication: every button gets press feedback, every dialog fades in."""

    def eventFilter(self, obj, ev) -> bool:
        try:
            t = ev.type()
            if t == QEvent.MouseButtonPress and isinstance(obj, QAbstractButton) and not isinstance(obj, QTabBar) \
                    and obj.isEnabled() and ev.button() == Qt.LeftButton:
                press(obj)
            elif t == QEvent.MouseButtonRelease and isinstance(obj, QAbstractButton) and obj.isEnabled() \
                    and ev.button() == Qt.LeftButton:
                release(obj)
            elif t == QEvent.Show and isinstance(obj, QDialog) and obj.isWindow():
                dialog_open(obj)
        except RuntimeError:
            pass
        return False


def install(app) -> Hooks:
    hooks = Hooks(app)
    app.installEventFilter(hooks)
    return hooks


__all__ = ["configure", "config", "PageTransition", "attach_tabs", "TAB_STYLES", "install", "cubic_bezier", "frame",
           "PAGE_STYLES", "BUTTON_STYLES", "SPEEDS", "DISTANCES"]
