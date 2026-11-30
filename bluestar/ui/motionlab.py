"""Live previews for Settings -> Motion & effects and the Animation gallery.

FeelPreview draws the chosen spring's curve (value over time, like Motion's spring visualiser) and runs a ball
along it, so you can see and compare how each feel moves before choosing it.
"""
from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import motion
from .look import look
from .physics import Spring, feel


class FeelPreview(QWidget):
    """Left: the spring's curve with a moving dot. Right: a ball sliding and a square scaling on the spring."""

    def __init__(self, parent: Optional[QWidget] = None, spring: Optional[Spring] = None, height: int = 140):
        super().__init__(parent)
        self.spring = spring
        self.t0 = None
        self.base_h = height
        self.setMinimumHeight(look().px(height))
        self.setMinimumWidth(look().px(320))
        self._timer = motion.frame_timer(self, self._tick)

    def current(self) -> Spring:
        return self.spring or feel.spring

    def set_spring(self, spring: Optional[Spring]) -> None:
        self.spring = spring
        self.replay()

    def replay(self) -> None:
        self.t0 = time.monotonic()
        if motion.reduced():
            self.t0 = None
            self.update()
            return
        self._timer.start()
        self.update()

    def _tick(self) -> None:
        if self.t0 is None or time.monotonic() - self.t0 > self.current().settle_time() + 0.6:
            self._timer.stop()
        self.update()

    def progress_value(self) -> float:
        sp = self.current()
        if self.t0 is None:
            return 1.0
        t = time.monotonic() - self.t0 - 0.15
        return 0.0 if t < 0 else sp.position(min(t, sp.settle_time()))

    def paintEvent(self, _e) -> None:
        lk = look()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        brand, muted = lk.color("brand"), lk.color("muted")
        plot = QRectF(r.left() + lk.px(8), r.top() + lk.px(12), r.width() * 0.5 - lk.px(16), r.height() - lk.px(24))
        sp = self.current()
        dur = max(0.05, sp.settle_time())
        top = max(1.0, 1.0 + sp.overshoot())
        lo = min(0.0, min(sp.position(dur * i / 60) for i in range(61)))

        def y_of(v):
            return plot.bottom() - (v - lo) / (top - lo) * plot.height()

        grid = QColor(muted)
        grid.setAlphaF(0.3)
        p.setPen(QPen(grid, 1, Qt.DashLine))
        p.drawLine(QPointF(plot.left(), y_of(1)), QPointF(plot.right(), y_of(1)))
        p.drawLine(QPointF(plot.left(), y_of(0)), QPointF(plot.right(), y_of(0)))
        path = QPainterPath(QPointF(plot.left(), y_of(0)))
        n = 80
        for i in range(1, n + 1):
            path.lineTo(QPointF(plot.left() + plot.width() * i / n, y_of(sp.position(dur * i / n))))
        p.setPen(QPen(brand, lk.px(2)))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setPen(muted)
        p.setFont(lk.font(8))
        p.drawText(QRectF(plot.left(), plot.bottom() - lk.px(2), plot.width(), lk.px(14)), Qt.AlignRight,
                   f"{int(dur * 1000)} ms · overshoot {sp.overshoot() * 100:.0f}% · ratio {sp.damping_ratio:.2f}")
        if self.t0 is not None:
            t = min(max(0.0, time.monotonic() - self.t0 - 0.15), dur)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(brand))
            p.drawEllipse(QPointF(plot.left() + plot.width() * t / dur, y_of(sp.position(t))), lk.px(4), lk.px(4))

        # stage on the right: a ball sliding and a square scaling up
        v = self.progress_value()
        stage = QRectF(r.width() * 0.5 + lk.px(8), r.top() + lk.px(8), r.width() * 0.5 - lk.px(16),
                       r.height() - lk.px(16))
        track = QColor(muted)
        track.setAlphaF(0.2)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(track))
        ty = stage.top() + stage.height() * 0.3
        p.drawRoundedRect(QRectF(stage.left(), ty - lk.px(3), stage.width(), lk.px(6)), lk.px(3), lk.px(3))
        ball = lk.px(11)
        bx = stage.left() + ball + (stage.width() - 2 * ball) * v
        p.setBrush(QBrush(brand))
        p.drawEllipse(QPointF(bx, ty), ball, ball)
        side = stage.height() * 0.42
        s = max(0.0, v)
        sq = QRectF(0, 0, side * s, side * s)
        sq.moveCenter(QPointF(stage.center().x(), stage.top() + stage.height() * 0.74))
        p.drawRoundedRect(sq, lk.px(6) * s, lk.px(6) * s)
        p.end()
