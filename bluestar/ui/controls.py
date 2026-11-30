"""Controls built on Qt-RoastedDuck-Widgets (rrd_widgets), made themeable and rescalable.

Every class here registers with the shared Look and implements `restyle(look)`,
which re-applies colours, fonts, heights, widths and corner radii from the current
theme and scale. That's what makes the whole UI rescale together.
"""
from __future__ import annotations

from typing import Callable, Iterable, Optional

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from rrd_widgets import (CheckboxWidget, ComboBoxWidget, DynamicBorderWidget, FlexibleSidebarButton, GlowButton,
                         Silder, SimpleButton_4, SimpleLineEdit_1, SlideShowWidget, SwitchButton_1, TipsStatus,
                         TipsWidget)
from rrd_widgets.components.widget.button.base_button import BaseHoveringButton

from .transitions import PressScale
from .look import Look, look

TRANSPARENT = QColor(0, 0, 0, 0)


def _min_text_width(widget, extra: int) -> int:
    w = widget.fontMetrics().horizontalAdvance(widget.text() or "") + extra
    if getattr(widget, "icon_name", None):
        w += _icon_px(widget) + (look().px(6) if widget.text() else 0)
    return w


def _icon_px(widget) -> int:
    return max(12, int(widget.fontMetrics().height() * 1.25))


def _paint_icon_text(widget, painter: QPainter, color: QColor, rect=None) -> None:
    """Draw [icon] text centred in the button, both in `color`."""
    from .icons import pixmap

    rect = rect or widget.rect()
    painter.save()
    painter.setFont(widget.font())
    painter.setPen(QColor(color))
    text = widget.text() or ""
    name = getattr(widget, "icon_name", None)
    if not name:
        painter.drawText(rect, Qt.AlignCenter, text)
        painter.restore()
        return
    size = _icon_px(widget)
    gap = look().px(6) if text else 0
    tw = widget.fontMetrics().horizontalAdvance(text)
    x = rect.x() + (rect.width() - (size + gap + tw)) // 2
    y = rect.y() + (rect.height() - size) // 2
    from . import iconfx

    iconfx.draw(painter, widget, name, QRectF(x, y, size, size),
                pixmap(name, size, QColor(color), getattr(widget, "icon_filled", False)))
    if text:
        painter.drawText(QRect(x + size + gap, rect.y(), tw + 4, rect.height()), Qt.AlignVCenter | Qt.AlignLeft, text)
    painter.restore()


# =========================================================================== #
# Buttons
# =========================================================================== #
class Button(PressScale, BaseHoveringButton):
    """Solid button (rrd BaseHoveringButton) with centred text.

    kind: "brand" (primary), "neutral", "ghost" or "danger".
    """

    def __init__(self, text: str = "", parent: Optional[QWidget] = None, kind: str = "neutral",
                 height: int = 36, expand: bool = False, font_pt: float = 10, icon: Optional[str] = None,
                 filled: bool = False):
        super().__init__(parent)
        self.click_toggle_enabled = False
        self.icon_name = icon
        self.icon_filled = filled
        self.kind = kind
        self.base_h = height
        self.font_pt = font_pt
        self.setText(text)
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding if expand else QSizePolicy.Preferred, QSizePolicy.Fixed)
        look().register(self)

    def restyle(self, lk: Look) -> None:
        c = lk.c
        bg, fg, hover = {
            "brand": (c["brand"], c["brand_fg"], c["brand_hover"]),
            "neutral": (c["button"], c["contrast"], c["hover"]),
            "ghost": (None, c["text"], c["raised"]),
            "danger": (c["button"], c["red"], c["hover"]),
        }.get(self.kind, (c["button"], c["contrast"], c["hover"]))
        if not self.isEnabled():
            bg, fg, hover = c["bg2"], c["muted"], c["bg2"]
        bgc = TRANSPARENT if bg is None else QColor(bg)
        self.setParams(font_color=QColor(fg), background_color=bgc, border_radius=lk.px(8),
                       hovering_color=QColor(hover))
        self.setFont(lk.font(self.font_pt, bold=True))
        self.setFixedHeight(lk.px(self.base_h))
        pad = lk.px(30) if self.text() else lk.px(16)
        self.setMinimumWidth(max(self.height(), _min_text_width(self, pad)))
        self.update()

    def setText(self, text: str) -> None:
        super().setText(text)
        if hasattr(self, "font_pt"):
            self.setMinimumWidth(_min_text_width(self, look().px(30) if text else look().px(16)))

    def set_icon(self, name: Optional[str], filled: bool = False) -> None:
        self.icon_name, self.icon_filled = name, filled
        self.restyle(look())

    def drawIcon(self, painter: QPainter) -> None:  # drawn together with the text instead
        pass

    def drawText(self, painter: QPainter) -> None:  # rrd draws left-aligned; centre icon + text
        _paint_icon_text(self, painter, QColor(self.font_color))

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.EnabledChange:
            self.restyle(look())


class OutlineButton(PressScale, SimpleButton_4):
    """rrd SimpleButton_4: outlined, fills with colour on hover."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None, danger: bool = False,
                 height: int = 36, expand: bool = False, font_pt: float = 10, icon: Optional[str] = None,
                 filled: bool = False):
        super().__init__(parent)
        self.icon_name = icon
        self.icon_filled = filled
        self.danger = danger
        self.base_h = height
        self.font_pt = font_pt
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding if expand else QSizePolicy.Preferred, QSizePolicy.Fixed)
        look().register(self)

    def restyle(self, lk: Look) -> None:
        c = lk.c
        accent = c["red"] if self.danger else c["brand"]
        if self.isEnabled():
            self.setParams(text=self.text(), full_color=QColor(accent), font_anim_start_color=QColor(c["contrast"]),
                           font_anim_finish_color=QColor(c["brand_fg"] if not self.danger else "#ffffff"),
                           border_radius=lk.px(8))
        else:
            self.setParams(text=self.text(), full_color=QColor(c["divider"]), font_anim_start_color=QColor(c["muted"]),
                           font_anim_finish_color=QColor(c["muted"]), border_radius=lk.px(8))
        self.setFont(lk.font(self.font_pt, bold=True))
        self.setFixedHeight(lk.px(self.base_h))
        self.setMinimumWidth(_min_text_width(self, lk.px(30)))
        self.update()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.EnabledChange:
            self.restyle(look())

    def _SimpleButtonBase__drawText(self, painter: QPainter) -> None:  # noqa: N802 - overrides rrd's private method
        _paint_icon_text(self, painter, QColor(self.font_color))


class PlayStyle:
    """Settings -> Appearance -> Play button."""
    style = "glow"              # glow (rrd's rainbow ring) | solid | gradient
    colors = ("#e5843f", "#ff3d6e")
    direction = "horizontal"    # horizontal | diagonal | vertical
    animated = True
    size = "medium"             # small | medium | large | huge
    width = "auto"              # auto | wide | extra


play_style = PlayStyle()
PLAY_STYLES = {"Rainbow glow ring": "glow", "Solid colour": "solid", "Gradient": "gradient"}
PLAY_GRADIENTS = {"Game accent": "accent", "Sunset": ("#ff7e5f", "#feb47b"), "Ocean": ("#2193b0", "#6dd5ed"),
                  "Neon": ("#f72585", "#7209b7"), "Toxic": ("#a8ff78", "#20c997"), "Fire": ("#f12711", "#f5af19"),
                  "Ice": ("#83a4d4", "#b6fbff"), "Mono": ("#3a3d44", "#5b5f69"), "Custom colours": "custom"}
PLAY_DIRECTIONS = {"Left to right": "horizontal", "Diagonal": "diagonal", "Top to bottom": "vertical"}
PLAY_SIZES = {"Small": "small", "Medium": "medium", "Large": "large", "Huge": "huge"}
PLAY_WIDTHS = {"Fit the text": "auto", "Wide": "wide", "Extra wide": "extra"}
_PLAY_H = {"small": 0.8, "medium": 1.0, "large": 1.2, "huge": 1.45}
_PLAY_W = {"auto": 1.0, "wide": 1.6, "extra": 2.3}


def gradient_colors(gradient: str, color1: str = "#e5843f", color2: str = "#ff3d6e") -> tuple[str, str]:
    """The two colours of a preset (by its label), "accent", or the custom pair."""
    preset = PLAY_GRADIENTS.get(gradient, gradient)
    if preset == "accent":
        c = look().c
        return c["brand"], c["orange"]
    if isinstance(preset, tuple):
        return preset
    ok1, ok2 = QColor(color1), QColor(color2)
    return (ok1.name() if ok1.isValid() else "#e5843f", ok2.name() if ok2.isValid() else "#ff3d6e")


def configure_play(style: str = "glow", gradient: str = "accent", color1: str = "#e5843f",
                   color2: str = "#ff3d6e", direction: str = "horizontal", animated: bool = True,
                   size: str = "medium", width: str = "auto") -> None:
    play_style.style = style if style in PLAY_STYLES.values() else "glow"
    play_style.colors = gradient_colors(gradient, color1, color2)
    play_style.direction = direction if direction in PLAY_DIRECTIONS.values() else "horizontal"
    play_style.animated = bool(animated)
    play_style.size = size if size in _PLAY_H else "medium"
    play_style.width = width if width in _PLAY_W else "auto"


def _readable_on(colors) -> QColor:
    """White or near-black text, whichever reads better on the button's colours."""
    lum = sum(QColor(c).lightnessF() for c in colors) / max(1, len(colors))
    return QColor("#16181c") if lum > 0.62 else QColor("#ffffff")


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


class _PlayBase(GlowButton):
    """rrd's GlowButton, or a solid / gradient pill when Settings says so."""

    def paintEvent(self, e) -> None:
        if play_style.style == "glow":
            return super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        rad = float(self.border_radius or 0)
        c1, c2 = (QColor(c) for c in play_style.colors)
        if not self.isEnabled():
            brush = QBrush(look().color("bg2"))
        elif play_style.style == "solid":
            brush = QBrush(c1)
        else:
            w, h = r.width(), r.height()
            if play_style.direction == "vertical":
                x1, y1, x2, y2 = 0.0, 0.0, 0.0, h
            elif play_style.direction == "diagonal":
                x1, y1, x2, y2 = 0.0, 0.0, w, h
            else:
                x1, y1, x2, y2 = 0.0, 0.0, w, 0.0
            if play_style.animated:      # slide the gradient along (one full loop per GlowButton cycle)
                k = (self.offset / max(1, self.width())) * 2
                dx, dy = (x2 - x1) * k, (y2 - y1) * k
                x1, y1, x2, y2 = x1 + dx, y1 + dy, x2 + dx, y2 + dy
            g = QLinearGradient(x1, y1, x2, y2)
            g.setSpread(QLinearGradient.ReflectSpread)
            g.setColorAt(0.0, c1)
            g.setColorAt(1.0, c2)
            brush = QBrush(g)
        p.setPen(Qt.NoPen)
        p.setBrush(brush)
        p.drawRoundedRect(r, rad, rad)
        if self.isEnabled() and self.underMouse():
            p.setBrush(QColor(255, 255, 255, 30))
            p.drawRoundedRect(r, rad, rad)
        self.drawText(p)
        p.end()


class PlayButton(PressScale, _PlayBase):
    """rrd GlowButton: animated rainbow border on hover - or a solid / gradient button (Settings)."""

    def __init__(self, text: str = "Play", parent: Optional[QWidget] = None, height: int = 40):

        super().__init__(parent)
        self.icon_name = "play_arrow"
        self.icon_filled = True
        self.base_h = height
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        from . import magic

        self.shimmer = magic.Shimmer(self)   # Magic UI shimmer button (switch in Settings)
        look().register(self)

    def restyle(self, lk: Look) -> None:
        k = _PLAY_H.get(play_style.size, 1.0)
        fg = QColor(lk.c["contrast"]) if play_style.style == "glow" else _readable_on(play_style.colors)
        self.setParams(border_radius=lk.px(12 * k), font_color=fg)
        self.setFont(lk.font(11 * (0.85 + 0.15 * k), bold=True))
        self.setFixedHeight(lk.px(self.base_h * k))
        self.setMinimumWidth(int(_min_text_width(self, lk.px(44 * k)) * _PLAY_W.get(play_style.width, 1.0)))
        self.pixmap = QPixmap()  # regenerate the gradient at the new size
        self.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.pixmap = QPixmap()

    def drawText(self, painter: QPainter) -> None:
        _paint_icon_text(self, painter, QColor(self.font_color))


class NavButton(PressScale, FlexibleSidebarButton):
    """rrd FlexibleSidebarButton for the navigation rail (left bar marks the current page)."""

    def __init__(self, icon_name: str, label: str, parent: Optional[QWidget] = None):
        super().__init__(parent=parent, text=label, icon=QIcon())
        self.icon_name, self.label = icon_name, label
        self.collapsed = False
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(label)
        look().register(self)

    def set_collapsed(self, collapsed: bool) -> None:
        self.collapsed = collapsed
        self.setText("" if collapsed else self.label)
        self.restyle(look())

    # -- background: hover light and the "current page" bar, both optional (Settings -> Appearance) ---- #
    hover_glow = 0.0     # 0..1, fades in/out
    bar = 1.0            # 0..1, the indicator grows in when the page becomes current

    def eventFilter(self, obj, event) -> bool:
        if obj is self and event.type() in (QEvent.HoverEnter, QEvent.HoverLeave):
            self._fade_hover(event.type() == QEvent.HoverEnter)
        if obj is self and event.type() == QEvent.MouseButtonRelease:
            # rrd latches is_clicked on every release, which left a light bar on buttons like "Collapse";
            # only set_active() decides which button shows the bar
            keep = self.is_clicked
            res = super().eventFilter(obj, event)
            self.is_clicked = keep
            return res
        return super().eventFilter(obj, event)

    def _fade_hover(self, on: bool) -> None:
        from . import motion

        goal = 1.0 if (on and nav_style.hover) else 0.0
        start = self.hover_glow
        if motion.reduced():
            self.hover_glow = goal
            self.update()
            return

        def step(p):
            self.hover_glow = start + (goal - start) * p
            self.update()

        motion.tween(self, 160, step, motion.ease_out)

    def drawBackground(self, painter: QPainter) -> None:
        painter.save()
        r = QRectF(self.rect())
        active = self.is_clicked and nav_style.indicator != "none"
        if active:
            painter.setBrush(self.background_color)
            painter.drawRect(r)
        if self.hover_glow > 0.01 and nav_style.hover:
            c = QColor(self.hovering_color)
            c.setAlphaF(c.alphaF() * self.hover_glow)
            painter.setBrush(c)
            painter.drawRect(r)
        if self.is_clicked and nav_style.indicator == "bar" and self.bar > 0.01:
            lk = look()
            h = (self.height() - 2 * self.border_radius) * min(1.2, self.bar)
            painter.setBrush(QColor(self.border_color))
            painter.drawRoundedRect(QRectF(0, (self.height() - h) / 2, lk.px(3), h), lk.px(1.5), lk.px(1.5))
        painter.restore()

    def drawIcon(self, painter: QPainter) -> None:
        pass

    def drawText(self, painter: QPainter) -> None:
        """Icon at the left (centred when the rail is collapsed), label after it."""

        lk = look()
        size = lk.px(22)
        painter.save()
        color = QColor(self.font_color)
        x = (self.width() - size) // 2 if self.collapsed else lk.px(14)
        self.draw_glyph(painter, x, (self.height() - size) // 2, size, color)
        if not self.collapsed:
            painter.setFont(self.font())
            painter.setPen(color)
            painter.drawText(QRect(x + size + lk.px(12), 0, self.width(), self.height()),
                             Qt.AlignVCenter | Qt.AlignLeft, self.label)
        painter.restore()

    dock = 0.0          # 0..1 hover magnification (Magic UI dock), springs on the feel

    def draw_glyph(self, painter: QPainter, x: int, y: int, size: int, color: QColor) -> None:
        from . import iconfx
        from .icons import pixmap

        grow = size * 0.28 * self.dock if self.dock > 0.001 else 0.0
        big = int(size + grow)
        iconfx.draw(painter, self, self.icon_name, QRectF(x - grow / 2, y - grow / 2, big, big),
                    pixmap(self.icon_name, big, color, self.is_clicked))

    def _dock_to(self, goal: float) -> None:
        from . import magic, motion

        if not magic.fx.dock or motion.reduced():
            if self.dock:
                self.dock = 0.0
                self.update()
            return
        start = self.dock

        def step(p):
            self.dock = max(0.0, start + (goal - start) * p)
            self.update()

        motion.feel_tween(self, step, max_ms=700)

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self._dock_to(1.0)

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self._dock_to(0.0)

    def set_active(self, active: bool) -> None:
        was = self.is_clicked
        self.is_clicked = active
        self.restyle(look())
        if active and not was:          # the bar springs in on the new page's button
            from . import motion

            self.bar = 0.0

            def step(p):
                self.bar = max(0.0, p)
                self.update()

            motion.feel_tween(self, step, max_ms=700)

    def restyle(self, lk: Look) -> None:
        c = lk.c
        self.setParams(font_color=QColor(c["brand"] if self.is_clicked else c["text"]),
                       background_color=QColor(c["raised"]) if self.is_clicked else TRANSPARENT,
                       border_radius=lk.px(8), border_color=QColor(c["brand"]),
                       hovering_color=QColor(c["raised"]),
                       text_padding=(0, 0, 0, lk.px(10) if not self.collapsed else lk.px(8)))
        self.setFont(lk.font(10.5, bold=self.is_clicked))
        self.setFixedHeight(lk.px(42))
        self.update()


class NavStyle:
    """Settings -> Appearance: the rail's hover light, its current-page indicator and the menu button."""
    hover = True                 # light up a rail button under the mouse
    indicator = "bar"            # bar | pill | none
    menu_anim = "morph"          # morph | spin | fade | none   (X <-> three bars)
    text_morph = True            # "Collapse" <-> "Expand" morphs letter by letter


nav_style = NavStyle()
MENU_ANIMS = {"Morph (X ↔ three bars)": "morph", "Morph and spin": "spin", "Cross-fade": "fade", "None": "none"}
NAV_INDICATORS = {"Bar on the left": "bar", "Highlight only": "pill", "None": "none"}


def configure_nav(hover: bool = True, indicator: str = "bar", menu_anim: str = "morph",
                  text_morph: bool = True) -> None:
    nav_style.hover = bool(hover)
    nav_style.indicator = indicator if indicator in NAV_INDICATORS.values() else "bar"
    nav_style.menu_anim = menu_anim if menu_anim in MENU_ANIMS.values() else "morph"
    nav_style.text_morph = bool(text_morph)


class MenuNavButton(NavButton):
    """The rail's collapse button: its glyph morphs between an X (rail open) and three bars (rail closed),
    and its label morphs between "Collapse" and "Expand". Both are options (Settings -> Appearance)."""

    def __init__(self, label: str, parent: Optional[QWidget] = None):
        super().__init__("menu", label, parent)
        self.morph = 1.0  # 1 = X (expanded), 0 = three bars (collapsed)
        self.spin = 0.0
        self.text_from = ""
        self.text_t = 1.0

    def set_label(self, text: str) -> None:
        """Change the label; it morphs from the old text when Text morph is on."""
        from . import motion

        old, self.label = self.label, text
        self.setToolTip(text)
        if not self.collapsed:
            self.setText(text)
        if old == text or not nav_style.text_morph or motion.reduced():
            self.text_t = 1.0
            self.update()
            return
        self.text_from, self.text_t = old, 0.0

        def step(p):
            self.text_t = p
            self.update()

        motion.tween(self, 420, step, motion.linear)

    def set_open(self, is_open: bool) -> None:
        from . import motion
        from .physics import feel

        start, end = self.morph, 1.0 if is_open else 0.0
        style = nav_style.menu_anim
        if motion.reduced() or style == "none":
            self.morph, self.spin = end, 0.0
            self.update()
            return
        spin0 = 0.0

        def step(p):
            self.morph = start + (end - start) * p
            if style == "spin":
                self.spin = spin0 + (180.0 if is_open else -180.0) * min(1.0, max(0.0, p))
            self.update()

        def done():
            self.spin = 0.0
            self.update()

        if style == "fade":
            motion.tween(self, 260, step, motion.ease_in_out, done)
        elif feel.name == "smooth":   # the default feel keeps the original wobbly morph
            motion.tween(self, 520, step, motion.spring(0.35, 1.6), done)
        else:
            motion.feel_tween(self, step, done)

    def draw_glyph(self, painter: QPainter, x: int, y: int, size: int, color: QColor) -> None:
        from .motion import paint_menu_morph

        c = QPointF(x + size / 2, y + size / 2)
        painter.save()
        if self.spin:
            painter.translate(c)
            painter.rotate(self.spin)
            painter.translate(-c)
        if nav_style.menu_anim == "fade":
            t = max(0.0, min(1.0, self.morph))
            for shape, alpha in ((0.0, 1 - t), (1.0, t)):
                if alpha > 0.01:
                    col = QColor(color)
                    col.setAlphaF(col.alphaF() * alpha)
                    paint_menu_morph(painter, c, size * 0.9, shape, col)
        else:
            paint_menu_morph(painter, c, size * 0.9, self.morph, color)
        painter.restore()

    def drawText(self, painter: QPainter) -> None:
        lk = look()
        size = lk.px(22)
        color = QColor(self.font_color)
        x = (self.width() - size) // 2 if self.collapsed else lk.px(14)
        painter.save()
        self.draw_glyph(painter, x, (self.height() - size) // 2, size, color)
        painter.restore()
        morphing = self.text_t < 1.0
        if self.collapsed and not morphing:
            return
        painter.save()
        painter.setFont(self.font())
        tx = lk.px(14) + size + lk.px(12)
        rect = QRect(tx, 0, max(0, self.width() - tx), self.height())
        if not morphing:
            painter.setPen(color)
            painter.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft, self.label)
        else:
            _paint_text_morph(painter, rect, self.text_from, self.label, self.text_t, color)
        painter.restore()


def _paint_text_morph(painter: QPainter, rect: QRect, old: str, new: str, t: float, color: QColor) -> None:
    """Letters of the old word fall away and the new word's letters rise in, one after another
    (letters both words share at the same place stay put)."""
    fm = painter.fontMetrics()
    base_y = rect.y() + (rect.height() + fm.ascent() - fm.descent()) / 2
    lift = fm.height() * 0.6
    n = max(len(old), len(new), 1)
    stagger = 0.35 / n

    def draw(word, outgoing):
        x = rect.x()
        for i, ch in enumerate(word):
            other = new if outgoing else old
            same = i < len(other) and other[i] == ch and old[:i] == new[:i]
            local = max(0.0, min(1.0, (t - i * stagger) / 0.65))
            e = local * local * (3 - 2 * local)
            if same:
                a, dy = (1.0, 0.0) if not outgoing else (0.0, 0.0)
            elif outgoing:
                a, dy = 1 - e, lift * e
            else:
                a, dy = e, -lift * (1 - e)
            if a > 0.01:
                c = QColor(color)
                c.setAlphaF(c.alphaF() * a)
                painter.setPen(c)
                painter.drawText(QPointF(x, base_y + dy), ch)
            x += fm.horizontalAdvance(ch)

    draw(old, True)
    draw(new, False)


# =========================================================================== #
# Inputs
# =========================================================================== #
class Switch(SwitchButton_1):
    """rrd SwitchButton_1 that can be set from code before it's shown."""

    def __init__(self, parent: Optional[QWidget] = None, checked: bool = False, width: int = 44, height: int = 24):
        super().__init__(parent)
        self.base_size = (width, height)
        self.setCursor(Qt.PointingHandCursor)
        self.setChecked(bool(checked))
        look().register(self)

    def animaParamsInit(self) -> None:
        self.start = self.height() // 2
        self.end = self.width() - 2 - self.start
        self._indicatorX = self.end if self.isChecked() else self.start

    def set_checked(self, checked: bool) -> None:
        self.setChecked(bool(checked))
        self.animaParamsInit()
        self.update()

    def restyle(self, lk: Look) -> None:
        c = lk.c
        self.setParams(indicator_color=QColor("#ffffff"), background_color=QColor(c["hover"]),
                       checked_background_color=QColor(c["brand"]), checked_indicator_color=QColor("#ffffff"))
        self.setFixedSize(lk.px(self.base_size[0]), lk.px(self.base_size[1]))
        self.animaParamsInit()
        self.update()


class Check(CheckboxWidget):
    """rrd CheckboxWidget with a programmatic setter."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None, checked: bool = False):
        super().__init__(parent, set_shadow=False)
        self.setText(text)
        self.button.setCursor(Qt.PointingHandCursor)
        self.set_checked(checked)
        look().register(self)

    def set_checked(self, checked: bool) -> None:
        self.button.is_clicked = bool(checked)
        self.button.update()

    def checked(self) -> bool:
        return bool(self.isClicked())

    def restyle(self, lk: Look) -> None:
        c = lk.c
        self.setParams(font_color=QColor(c["text"]), background_color=TRANSPARENT, border_width=0,
                       border_radius=lk.px(6), border_color=TRANSPARENT)
        self.setBoxParmas(item_width=lk.px(18), border_width=max(1, lk.px(1.5)), border_radius=lk.px(4),
                          border_color=QColor(c["muted"]), icon_color=QColor(c["brand"]))
        self.setFont(lk.font(10))
        box = lk.px(26)
        self.button.setFixedSize(box, box)
        self.setFixedHeight(box + lk.px(6))
        self.update()


class SearchEdit(SimpleLineEdit_1):
    """rrd SimpleLineEdit_1: animated underline when focused."""

    def __init__(self, placeholder: str = "", parent: Optional[QWidget] = None, width: Optional[int] = None,
                 icon: Optional[str] = "search"):
        super().__init__(parent)
        self.icon_name = icon
        self._icon_action = None
        self.base_w = width
        self.setPlaceholderText(placeholder)
        self.setFocusPolicy(Qt.StrongFocus)
        look().register(self)

    def restyle(self, lk: Look) -> None:
        c = lk.c
        self.setParams(font_color=QColor(c["contrast"]), anim_start_color=QColor(c["divider"]),
                       anim_finish_color=QColor(c["brand"]), background_color=QColor(c["raised"]))
        self.setFont(lk.font(10.5))
        self.setFixedHeight(lk.px(36))
        if self.base_w:
            self.setMinimumWidth(lk.px(self.base_w))
        # rounded like the drop-downs, text centred vertically, the same inner padding on both sides
        r = lk.px(8)
        self.setStyleSheet(f"SimpleLineEditBase{{color:{c['contrast']};border:none;border-radius:{r}px;"
                           f"padding-left:{lk.px(4)}px;padding-right:{lk.px(4)}px;"
                           f"background-color:{c['raised']};}}")
        self.border_radius = r
        self.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.setTextMargins(lk.px(4), 0, lk.px(4), 0)
        if self.icon_name:
            from .icons import icon

            if self._icon_action is not None:
                self.removeAction(self._icon_action)
            self._icon_action = self.addAction(icon(self.icon_name, "muted"), QLineEdit.LeadingPosition)


class Choice(ComboBoxWidget):
    """rrd ComboBoxWidget (animated pop-up list) with a `changed(str)` signal. Best for short lists."""

    changed = Signal(str)

    def __init__(self, parent: QWidget, items: Iterable[str] = (), current: Optional[str] = None, width: int = 180):
        super().__init__(parent)
        self.base_w = width
        self._last = ""
        self._open = False
        self.set_items(items, current)
        self.close_signal.connect(self._closed)
        # rrd's arrow is a black 16 px SVG (invisible on dark themes, not scaled): use the theme's chevron,
        # sized to the UI scale, that turns over while the list is open
        self.button.clicked.connect(lambda *_: self._set_open(True))
        self.editer.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.editer.setTextMargins(0, 0, 0, 0)
        look().register(self)

    def _set_open(self, is_open: bool) -> None:
        self._open = is_open
        self._paint_arrow(look())

    def set_items(self, items: Iterable[str], current: Optional[str] = None) -> None:
        items = list(items)
        self.items_list = items            # the choices' texts (Settings search reads them)
        self.clearAll()
        if items:
            self.addItems(items)
            if current in items:
                self.setCurrentText(current)
        self._last = self.curr_text()

    def value(self) -> str:
        return self.curr_text()

    def set_value(self, text: str) -> None:
        self.setCurrentText(text)
        self._last = self.curr_text()

    def _closed(self, text: str) -> None:
        self._set_open(False)
        if text != self._last:
            self._last = text
            self.changed.emit(text)

    def restyle(self, lk: Look) -> None:
        c = lk.c
        self.setParams(border_radius=lk.px(8), font_color=QColor(c["contrast"]), background_color=QColor(c["raised"]))
        self.setItemParams(border_radius=lk.px(6), item_spacing=lk.px(3), item_height=lk.px(30),
                           color_font=QColor(c["contrast"]), color_hover=QColor(c["hover"]),
                           color_border=QColor(c["brand"]), color_background=QColor(c["raised"]))
        self.setFont(lk.font(10))
        h = lk.px(36)
        self.setFixedSize(lk.px(self.base_w), h)
        self.hbox.setContentsMargins(lk.px(10), 0, lk.px(4), 0)
        self.editer.setFixedHeight(h)
        self.editer.setStyleSheet(f"SimpleLineEditBase{{color:{c['contrast']};border:none;padding-left:0px;"
                                  f"background-color:{c['raised']};}}")
        self.button.setFixedSize(h - lk.px(6), h - lk.px(6))
        self._paint_arrow(lk)

    def _paint_arrow(self, lk: Look) -> None:
        from .icons import icon

        self.button.setIcon(icon("expand_less" if self._open else "expand_more", "muted"))
        self.button.setIconSize(QSize(lk.px(18), lk.px(18)))

    def showEvent(self, event) -> None:
        super().showEvent(event)        # rrd resizes the parts here; put the scaled sizes back
        self.restyle(look())


class ScaleSlider(Silder):
    """rrd Silder (gradient slider). `settled(int)` fires once the value stops changing
    (the rrd slider handles the mouse itself, so QSlider's sliderReleased never fires)."""

    settled = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None, lo: int = 0, hi: int = 100, value: int = 50):
        super().__init__(Qt.Horizontal, parent)
        self.setRange(lo, hi)
        self.setValue(value)
        self.setCursor(Qt.PointingHandCursor)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(350)
        self._settle.timeout.connect(lambda: self.settled.emit(self.value()))
        self.valueChanged.connect(lambda _v: self._settle.start())
        look().register(self)

    def restyle(self, lk: Look) -> None:
        c = lk.c
        self.setParmas(color_groove_sub=QColor(c["brand"]), color_groove_add=QColor(c["button"]),
                       color_handle_inside=QColor(c["brand"]), color_handle_outside=QColor(c["contrast"]),
                       width_line=lk.px(6), radius_handle=lk.px(9), padding=lk.px(14))
        self.setFixedHeight(lk.px(32))
        self.setMinimumWidth(lk.px(220))


# =========================================================================== #
# Containers & display
# =========================================================================== #
def label(text: str = "", role: str = "", wrap: bool = False, parent: Optional[QWidget] = None) -> QLabel:
    lbl = QLabel(text, parent)
    if role:
        lbl.setObjectName(role)
    lbl.setWordWrap(wrap)
    lbl.setTextInteractionFlags(Qt.TextSelectableByMouse if wrap else Qt.NoTextInteraction)
    return lbl


class ElideLabel(QLabel):
    """One line of text that never asks for more width than it gets: it ends in "…" instead. Keeps card
    grids from widening (and re-flowing) when a long name arrives."""

    def __init__(self, text: str = "", role: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        if role:
            self.setObjectName(role)
        self._full = text
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(1)
        super().setText(text)

    def setText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def text_full(self) -> str:
        return self._full

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(1, self.width())))


class ClickLabel(QLabel):
    clicked = Signal()

    def __init__(self, text: str = "", role: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        if role:
            self.setObjectName(role)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class IconLabel(QWidget):
    """[icon] text - e.g. ♥ 12 likes, section titles, statuses. Rescales and recolours with the theme."""

    def __init__(self, icon_name: str, text: str = "", role: str = "", color: Optional[str] = None,
                 filled: bool = False, size: int = 18, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.icon_name, self.color, self.filled, self.base = icon_name, color, filled, size
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lay = lay
        self.icon_lbl = QLabel()
        self.text_lbl = label(text, role)
        lay.addWidget(self.icon_lbl)
        lay.addWidget(self.text_lbl)
        lay.addStretch(0)
        look().register(self)

    def setText(self, text: str) -> None:
        self.text_lbl.setText(text)

    def restyle(self, lk: Look) -> None:
        from .icons import pixmap

        color = self.color or {"muted": "muted", "brand": "brand", "green": "green", "orange": "orange",
                               "h1": "contrast", "h2": "contrast", "title": "contrast"}.get(
            self.text_lbl.objectName(), "text")
        px = lk.px(self.base)
        self.icon_lbl.setPixmap(pixmap(self.icon_name, px, color, self.filled))
        self.icon_lbl.setFixedSize(px, px)
        self.lay.setSpacing(lk.px(6))


class Card(QFrame):
    def __init__(self, parent: Optional[QWidget] = None, padding: int = 14, vertical: bool = True,
                 clickable: bool = False):
        super().__init__(parent)
        self.setObjectName("card")
        self.base_pad = padding
        self.lay = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        self.on_click = None
        if clickable:
            self.setCursor(Qt.PointingHandCursor)
            from . import magic

            magic.attach_hover(self)   # Magic card spotlight (style chosen in Settings)
        look().register(self)

    def restyle(self, lk: Look) -> None:
        p = lk.px(self.base_pad)
        self.lay.setContentsMargins(p, p, p, p)
        self.lay.setSpacing(lk.px(10))

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if self.on_click and e.button() == Qt.LeftButton:
            self.on_click()


def hbox(*widgets, spacing: int = 8, stretch_at: Optional[int] = None) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(look().px(spacing))
    for i, w in enumerate(widgets):
        if stretch_at == i:
            lay.addStretch(1)
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


class IconTile(QLabel):
    """Generated instance icon: coloured rounded square with the first letter."""

    def __init__(self, name: str, size: int = 48, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.name = name
        self.base = size
        look().register(self)

    def restyle(self, lk: Look) -> None:
        s = lk.px(self.base)
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, s, s, s * 0.22, s * 0.22)
        p.fillPath(path, QBrush(QColor(lk.tile_color(self.name))))
        p.setPen(QColor("#ffffff"))
        p.setFont(lk.font(self.base / 2.6, bold=True))
        p.drawText(QRect(0, 0, s, s), Qt.AlignCenter, (self.name.strip()[:1] or "?").upper())
        p.end()
        self.setPixmap(pm)
        self.setFixedSize(s, s)


class Thumb(QLabel):
    """Preview image box with a fixed aspect ratio that rescales.

    fluid=True (big previews): up to w x h, but shrinks with the window instead of pushing the page wider
    than the screen; the height follows the width so the picture keeps its shape."""

    def __init__(self, w: int, h: int, parent: Optional[QWidget] = None, text: str = "", fluid: bool = False):
        super().__init__(text, parent)
        self.setObjectName("thumb")
        self.setAlignment(Qt.AlignCenter)
        self.base = (w, h)
        self.fluid = fluid
        self._src: Optional[QPixmap] = None
        if fluid:
            sp = QSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
            sp.setHeightForWidth(True)
            self.setSizePolicy(sp)
        look().register(self)

    def set_source(self, pm: QPixmap) -> None:
        self._src = pm
        self._render()

    def _render(self) -> None:
        if self._src is not None and not self._src.isNull() and self.width() > 1 and self.height() > 1:
            dpr = self.devicePixelRatioF() if hasattr(self, "devicePixelRatioF") else 1.0
            size = QSize(int(self.width() * dpr), int(self.height() * dpr))
            pm = self._src.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)          # sharp on high-DPI screens
            self.setPixmap(pm)

    # fluid: never ask for more width than there is
    def hasHeightForWidth(self) -> bool:
        return self.fluid

    def heightForWidth(self, w: int) -> int:
        return int(w * self.base[1] / max(1, self.base[0]))

    def sizeHint(self) -> QSize:
        if self.fluid:
            lk = look()
            return QSize(lk.px(self.base[0]), lk.px(self.base[1]))
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        if self.fluid:
            return QSize(look().px(120), look().px(120 * self.base[1] / max(1, self.base[0])))
        return super().minimumSizeHint()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.fluid:
            want = self.heightForWidth(self.width())
            if abs(self.height() - want) > 1:
                self.setFixedHeight(want)
        self._render()

    def restyle(self, lk: Look) -> None:
        if self.fluid:
            self.setMaximumWidth(lk.px(self.base[0]))
            self.setMinimumWidth(lk.px(120))
            self.setFixedHeight(self.heightForWidth(max(1, min(self.width(), lk.px(self.base[0])))))
        else:
            self.setFixedSize(lk.px(self.base[0]), lk.px(self.base[1]))
        self._render()


class HeroCard(DynamicBorderWidget):
    """rrd DynamicBorderWidget: rotating gradient border around a text block."""

    def __init__(self, parent: Optional[QWidget] = None, height: int = 96):
        super().__init__(parent)
        self.base_h = height
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        from . import magic

        self.ambient = None
        if magic.fx.background != "none":   # animated background behind the text (Magic UI backgrounds)
            self.ambient = magic.Ambient(self, magic.fx.background, radius=None, inset=3)
            self.label.raise_()
        look().register(self)

    def setText(self, text: str) -> None:
        self.label.setText(text)

    def restyle(self, lk: Look) -> None:
        self.setFixedHeight(lk.px(self.base_h))
        self._apply(lk)

    def _apply(self, lk: Look) -> None:
        c = lk.c
        self.setParams(border_width=max(2, lk.px(3)), border_radius=lk.px(16), color_1=QColor(c["brand"]),
                       color_2=QColor(c["orange"]), font_color=QColor(c["contrast"]),
                       inside_background_color=QColor(c["raised"]))
        self.label.setFont(lk.font(11))
        self.label.setContentsMargins(lk.px(18), 0, lk.px(18), 0)
        self.label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._apply(look())  # setParams lays out the inner label from the current size


class Gallery(QWidget):
    """rrd SlideShowWidget (needs at least 3 images; it's laid out once at a fixed size)."""

    def __init__(self, pixmaps: list, parent: Optional[QWidget] = None, width: int = 760, height: int = 300):
        super().__init__(parent)
        lk = look()
        w, h = lk.px(width), lk.px(height)
        self.setFixedSize(w, h)
        self.show_widget = SlideShowWidget(self, middel_widget_size=QSize(int(w * 0.58), int(h * 0.88)),
                                           lr_widget_size=QSize(int(w * 0.34), int(h * 0.62)))
        for pm in pixmaps:
            self.show_widget.addPixmap(pm)
        self.show_widget.setGeometry(0, 0, w, h)


def toast(window: QWidget, text: str, kind: str = "ok") -> None:
    """rrd TipsWidget notification in the top-right corner (stacks, disappears by itself)."""
    lk = look()
    tip = TipsWidget(window)
    tip.status = {"ok": TipsStatus.Succeed, "warn": TipsStatus.Warning, "error": TipsStatus.Dangerous}[kind]
    tip.setText(text if len(text) < 70 else text[:67] + "…")
    tip.setFont(lk.font(10))
    tip.setFixedWidth(lk.px(420))
    tip.max_height = lk.px(36)
    live = [t for t in getattr(window, "_toasts", []) if _alive(t)]
    y = lk.px(16) + len(live) * lk.px(44)
    tip.move(window.width() - tip.width() - lk.px(20), y)
    live.append(tip)
    window._toasts = live
    tip.show()
    tip.raise_()


def _alive(w) -> bool:
    try:
        return w.isVisible()
    except RuntimeError:
        return False


class LayoutOptions:
    """Settings -> Appearance -> Layout."""
    fit = False              # pages that allow it fit the window (no scrolling; card grids page instead)
    card_width = 330         # loadout cards
    card_height = 0          # 0 = natural height


layout_opts = LayoutOptions()


def configure_layout(fit: bool = False, card_width: int = 330, card_height: int = 0) -> None:
    layout_opts.fit = bool(fit)
    layout_opts.card_width = max(200, min(800, int(card_width or 330)))
    layout_opts.card_height = 0 if not card_height else max(70, min(600, int(card_height)))


class Scroll(QScrollArea):
    """Vertical scroll area; put children in `.body` / `.lay`.

    fit_ok=True pages follow Settings -> Fit pages to the window: the page is then exactly the window's size
    (no scroll bar, the wheel does nothing) and the card grids on it show what fits, with page arrows."""

    def __init__(self, parent: Optional[QWidget] = None, spacing: int = 10, fit_ok: bool = False):
        super().__init__(parent)
        self.fit = bool(fit_ok and layout_opts.fit)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.body = QWidget()
        self.body.setObjectName("page")
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(0, 0, 0 if self.fit else look().px(6), 0)
        self.lay.setSpacing(look().px(spacing))
        # never wider than the window: long text is cut short or wrapped instead of stretching the page
        # sideways (and pictures shrink) - there's no sideways scrolling anyway
        self.body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        from . import motion

        motion.smooth_scroll(self)          # the wheel glides instead of jumping
        if self.fit:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)     # always the viewport's size
            self.lay.setSizeConstraint(QLayout.SetNoConstraint)    # ...even when the content would like more
        self.setWidget(self.body)

    def wheelEvent(self, e) -> None:
        if self.fit:
            e.ignore()
            return
        super().wheelEvent(e)

    def clear(self) -> None:
        while self.lay.count():
            item = self.lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _clear_layout(item.layout())
        self.verticalScrollBar().setValue(0)


def _clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear_layout(item.layout())


class ResponsiveGrid(QWidget):
    """Cards that reflow into as many columns as fit (and re-flow when the UI rescales).

    fit=True (inside a fitting Scroll): only the rows that fit the space are shown, and arrows page through
    the rest, so nothing ever scrolls or pushes the page longer while images load."""

    def __init__(self, parent: Optional[QWidget] = None, min_col: int = 300, max_cols: int = 6,
                 fit: bool = False):
        super().__init__(parent)
        self.min_col = min_col
        self.max_cols = max_cols
        self.fit = bool(fit)
        self.page = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.items: list[QWidget] = []
        self._cols = 0
        self._key = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self.reflow)
        self.pager = None
        if self.fit:
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            # never let the cards' layout force the grid taller than the room it was given
            self.grid.setSizeConstraint(QLayout.SetNoConstraint)
            self.pager = QWidget(self)
            pl = QHBoxLayout(self.pager)
            pl.setContentsMargins(0, 0, 0, 0)
            self._prev = Button("", kind="ghost", height=28, icon="arrow_back")
            self._next = Button("", kind="ghost", height=28, icon="play_arrow")
            self._page_lbl = label("", "muted")
            self._prev.clicked.connect(lambda *_: self.turn(-1))
            self._next.clicked.connect(lambda *_: self.turn(1))
            pl.addStretch(1)
            for w in (self._prev, self._page_lbl, self._next):
                pl.addWidget(w)
            self.pager.hide()
        look().register(self)

    def set_widgets(self, widgets: list[QWidget]) -> None:
        for w in self.items:
            w.deleteLater()
        self.items = list(widgets)
        self._cols = 0
        self._key = None
        self.page = 0
        self.reflow()
        from .motion import cascade

        cascade([w for w in self.items if not w.isHidden()])

    def turn(self, step: int) -> None:
        self.page += step
        self._key = None
        self.reflow()
        from .motion import cascade

        cascade([w for w in self.items if not w.isHidden()])

    # in fit mode the grid takes whatever room is left instead of asking for more
    def sizeHint(self) -> QSize:
        if self.fit:
            return QSize(super().sizeHint().width(), self._row_h())
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        if self.fit:
            return QSize(0, self._row_h() + self._pager_h())
        return super().minimumSizeHint()

    def _row_h(self) -> int:
        # a card's real height: its size hint, or more if it's been given a fixed / minimum height
        hs = [max(int(w.sizeHint().height()), int(w.minimumHeight())) for w in self.items[:6]]
        return max(hs) if hs else look().px(60)

    def _pager_h(self) -> int:
        return look().px(34) if self.fit else 0

    def restyle(self, lk: Look) -> None:
        self.grid.setSpacing(lk.px(12))
        self._cols = 0
        self._key = None
        self._timer.start()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.pager is not None:
            ph = self._pager_h()
            self.pager.setGeometry(0, self.height() - ph, self.width(), ph)
        # re-flow straight away (not on a timer): otherwise a new page showed its cards in one column for a
        # moment and only snapped into place later
        self.reflow_now()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.reflow_now()

    def reflow_now(self) -> None:
        self._timer.stop()
        self.reflow()

    def reflow(self) -> None:
        cols = max(1, min(self.max_cols, self.width() // max(1, look().px(self.min_col))))
        cap, pages = len(self.items), 1
        if self.fit and self.items:
            sp = max(0, self.grid.spacing())
            avail = self.height() - self._pager_h()
            rows = max(1, (avail + sp) // max(1, self._row_h() + sp))
            cap = max(1, rows * cols)
            pages = max(1, -(-len(self.items) // cap))
            self.page = max(0, min(self.page, pages - 1))
        key = (cols, cap, self.page, len(self.items))
        if key == self._key and self.grid.count() == min(cap, len(self.items)):
            return
        self._key, self._cols = key, cols
        while self.grid.count():
            self.grid.takeAt(0)
        for c in range(self.max_cols):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)
        first = self.page * cap
        shown = self.items[first:first + cap]
        for i, w in enumerate(shown):
            self.grid.addWidget(w, i // cols, i % cols)
        if self.fit:
            for w in self.items:
                w.setVisible(w in shown)
            self.grid.setRowStretch(max(1, -(-len(shown) // cols)), 1)     # rows stay at the top
            self.grid.setContentsMargins(0, 0, 0, self._pager_h())
            if self.pager is not None:
                self.pager.setVisible(pages > 1)
                self._page_lbl.setText(f"{self.page + 1} / {pages}")
                self._prev.setEnabled(self.page > 0)
                self._next.setEnabled(self.page < pages - 1)
                self.pager.raise_()


class Chevron(QWidget):
    """A chevron that turns between pointing down (open) and right (closed)."""

    def __init__(self, parent: Optional[QWidget] = None, open_: bool = True):
        super().__init__(parent)
        self.angle = 0.0 if open_ else -90.0
        look().register(self)

    def restyle(self, lk: Look) -> None:
        self.setFixedSize(lk.px(22), lk.px(22))
        self.update()

    def set_open(self, open_: bool, animate: bool = True) -> None:
        from . import motion

        goal = 0.0 if open_ else -90.0
        start = self.angle
        if not animate or motion.reduced():
            self.angle = goal
            self.update()
            return

        def step(p):
            self.angle = start + (goal - start) * p
            self.update()

        motion.feel_tween(self, step, max_ms=500)

    def paintEvent(self, _e) -> None:
        lk = look()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        p.translate(c)
        p.rotate(self.angle)
        s = self.width() * 0.22
        path = QPainterPath(QPointF(-s, -s * 0.5))
        path.lineTo(QPointF(0, s * 0.5))
        path.lineTo(QPointF(s, -s * 0.5))
        p.setPen(QPen(lk.color("muted"), max(1.5, lk.px(2)), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()


class Collapsible:
    """A section heading you can click to fold its card away (and back), animated.

    heading: any widget (shown with a chevron at the right); body: the widget that folds."""

    def __init__(self, heading: QWidget, body: QWidget, open_: bool = True,
                 on_change: Optional[Callable[[bool], None]] = None):
        self.body, self.on_change = body, on_change
        self.is_open = open_
        self.head = _ClickRow()
        lay = QHBoxLayout(self.head)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(heading)
        lay.addStretch(1)
        self.chevron = Chevron(open_=open_)
        lay.addWidget(self.chevron)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setToolTip("Click to fold / unfold")
        self.head.clicked = self.toggle
        if not open_:
            body.hide()

    def toggle(self) -> None:
        self.set_open(not self.is_open)

    def set_open(self, open_: bool, animate: bool = True) -> None:
        from . import motion

        if open_ == self.is_open:
            return
        self.is_open = open_
        self.chevron.set_open(open_, animate)
        body = self.body
        if self.on_change:
            self.on_change(open_)
        old = getattr(body, "_fold_anim", None)
        if old is not None:
            try:
                old.stop()
            except RuntimeError:
                pass
        full = 16777215
        if not animate or motion.reduced():
            body.setMaximumHeight(full)
            body.setVisible(open_)
            return
        if open_:
            body.setMaximumHeight(0)
            body.show()
            target = max(1, body.sizeHint().height())

            def step(p):
                body.setMaximumHeight(max(0, int(target * p)))

            def done():
                body.setMaximumHeight(full)
        else:
            start = max(1, body.height())

            def step(p):
                body.setMaximumHeight(max(0, int(start * (1 - p))))

            def done():
                body.hide()
                body.setMaximumHeight(full)
        body._fold_anim = motion.tween(body, 260, step, motion.ease_in_out, done)


class _ClickRow(QWidget):
    clicked = None

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if e.button() == Qt.LeftButton and callable(self.clicked):
            self.clicked()
