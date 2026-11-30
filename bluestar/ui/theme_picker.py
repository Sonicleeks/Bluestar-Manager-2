"""The theme gallery in Settings: one small live preview per theme, click to use it."""
from __future__ import annotations

import math
from typing import Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import themes
from .look import PALETTES, look


class ThemeSwatch(QWidget):
    def __init__(self, theme: themes.Theme, on_pick: Callable[[str], None], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.theme = theme
        self.on_pick = on_pick
        self.selected = False
        self.hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{theme.name} - {theme.note}" if theme.note else theme.name)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover, True)
        look().register(self)

    def restyle(self, lk) -> None:
        self.setFixedSize(lk.px(150), lk.px(88))
        self.update()

    def enterEvent(self, e) -> None:
        self.hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.on_pick(self.theme.key)

    def paintEvent(self, _e) -> None:
        lk = look()
        mode = lk.theme
        c = themes.palette(self.theme.key, mode, PALETTES[mode], lk.accent)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        rad = lk.px(10)
        clip = QPainterPath()
        clip.addRoundedRect(r, rad, rad)
        p.setClipPath(clip)
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor(c["bg"]))
        g.setColorAt(1, QColor(c["bg2"]))
        p.fillRect(r, QBrush(g))
        brand = QColor(c["brand"])
        if self.theme.backdrop in ("hbc", "waves"):          # a hint of the animated background
            wave = QPainterPath(QPointF(r.left(), r.bottom()))
            for i in range(21):
                x = r.left() + r.width() * i / 20
                wave.lineTo(QPointF(x, r.bottom() - r.height() * (0.22 + 0.06 * math.sin(i * 0.9))))
            wave.lineTo(QPointF(r.right(), r.bottom()))
            wc = QColor(brand)
            wc.setAlphaF(0.30)
            p.setPen(Qt.NoPen)
            p.setBrush(wc)
            p.drawPath(wave)
        if self.theme.backdrop == "hbc":
            for bx, by, br in ((0.78, 0.30, 9), (0.88, 0.55, 5), (0.70, 0.62, 4)):
                bc = QColor(brand)
                bc.setAlphaF(0.25)
                p.setPen(QPen(QColor(255, 255, 255, 160), 1))
                p.setBrush(bc)
                p.drawEllipse(QPointF(r.left() + r.width() * bx, r.top() + r.height() * by), lk.px(br), lk.px(br))
        # a mini window: rail, a card with a title line and an accent button
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["bg2"]))
        p.drawRect(QRectF(r.left(), r.top(), lk.px(16), r.height()))
        card = QRectF(r.left() + lk.px(24), r.top() + lk.px(12), r.width() * 0.52, r.height() * 0.42)
        p.setBrush(QColor(c["raised"]))
        p.drawRoundedRect(card, lk.px(5), lk.px(5))
        p.setBrush(QColor(c["contrast"]))
        p.drawRoundedRect(QRectF(card.left() + lk.px(6), card.top() + lk.px(7), card.width() * 0.55, lk.px(4)), 2, 2)
        p.setBrush(QColor(c["muted"]))
        p.drawRoundedRect(QRectF(card.left() + lk.px(6), card.top() + lk.px(15), card.width() * 0.75, lk.px(3)), 2, 2)
        p.setBrush(brand)
        p.drawRoundedRect(QRectF(card.left() + lk.px(6), card.bottom() - lk.px(11), card.width() * 0.35, lk.px(6)),
                          3, 3)
        p.setClipping(False)
        p.setPen(QColor(c["contrast"]))
        f = lk.font(8.5, bold=True)
        p.setFont(f)
        p.drawText(QRectF(r.left() + lk.px(24), r.bottom() - lk.px(22), r.width() - lk.px(28), lk.px(18)),
                   Qt.AlignLeft | Qt.AlignVCenter, self.theme.name)
        edge = QColor(c["brand"]) if self.selected else QColor(c["divider"])
        if self.hover and not self.selected:
            edge = QColor(c["muted"])
        p.setPen(QPen(edge, lk.px(3) if self.selected else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, rad, rad)
        p.end()
