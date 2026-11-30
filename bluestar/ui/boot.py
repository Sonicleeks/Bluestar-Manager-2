"""Boot animation shown while Play gets the mods ready and launches the game.

The sequence and CRT effects are a Qt port of the boot screen in Pip-Boy OS
(https://github.com/Danger2007/Pip-Boy-OS, MIT, (c) 2025 Kelmes, (c) 2026 Daniel
"Danger2007"; see NOTICE.md):

  1. memory text scrolls up the screen        (BootText)
  2. a header types out under a blinking block cursor, then scrolls away
                                              (BootCopyright)
  3. an "INITIATING..." screen with a 2D animation, then fade out (BootThumbs)

plus a moving scanline, static, scan lines and a vignette (Overlays).

None of Pip-Boy OS's Fallout art, text or fonts is used: the drawing (a spinning
ring with speed lines), the text and the colours are original, and everything is drawn with QPainter.
Live progress from the real work is typed into the header as it happens.
"""
from __future__ import annotations

import math
import random
import time
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from .. import __version__, games

COLORS = {"phosphor": "#3dff7a", "amber": "#ffb12e"}
MONO = ["JetBrains Mono", "Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Menlo", "Courier New", "monospace"]


def boot_color(setting: str) -> QColor:
    if setting == "accent":
        return QColor(games.active().accent.get("brand", COLORS["phosphor"]))
    return QColor(COLORS.get(setting, COLORS["phosphor"]))


class BootOverlay(QWidget):
    """Full-window overlay. Call log() with progress, finish(ok) when the work is done."""

    MEMORY_SECS = 1.1
    HOLD_SECS = 0.5
    SCROLL_SECS = 0.45
    EMBLEM_SECS = 1.9
    FADE_SECS = 0.45

    TIP_CPS = 48          # tip typing speed (characters per second, before the speed setting)
    TIP_READ_SECS = 4.2   # how long a finished tip stays before the next one
    TIP_MAX_WAIT = 3.0    # longest the boot waits for a tip to finish typing once the work is done

    def __init__(self, parent: QWidget, instance_name: str, mod_count: int, color: str = "phosphor",
                 speed: float = 1.0, tips: str = "both"):
        super().__init__(parent)
        self.game = games.active()
        self.color = boot_color(color)
        self.speed = max(0.25, min(4.0, speed))
        self.rng = random.Random()
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.BlankCursor)
        self.setGeometry(parent.rect())

        self.stage = "memory"
        self.stage_t = 0.0
        self.last = time.monotonic()
        self.work_done = False
        self.ok = True
        self.scan_y = 0.0

        title = (self.game.title or f"{self.game.short} Mod Manager").upper()
        self.header = [
            f"****** {title} BOOT V{__version__} ******",
            "",
            f" GAME ......... {self.game.name.upper()}",
            f" INSTANCE ..... {instance_name.upper()[:40]}",
            f" MODS ......... {mod_count} ENABLED",
            f" TARGET ....... {self.game.mods_label.upper()}",
            "",
        ]
        self.typed: list[str] = []
        self.chars = 0.0
        self.memory = self._memory_lines()
        self.static = [(self.rng.random(), self.rng.random()) for _ in range(500)]
        from .boot_tips import deck

        self.tips = deck(tips, self.rng)
        self.tip_i = 0
        self.tip_chars = 0.0
        self.tip_hold = 0.0
        self.tip_wait = 0.0

        from . import motion

        self.timer = motion.frame_timer(self, self._tick, start=True)   # the app's frame rate (60 fps default)
        self.show()
        self.raise_()
        self.setFocus()

    # ---- api ---------------------------------------------------------------- #
    def log(self, text: str) -> None:
        self.header.append(" > " + text.upper()[:70])

    def finish(self, ok: bool = True) -> None:
        self.work_done = True
        self.ok = ok
        if not ok:
            self._close()

    # ---- content ------------------------------------------------------------- #
    def _memory_lines(self) -> list[str]:
        verbs = ["MAP STORE OBJECT", "VERIFY ENTRY", "LINK FILE", "CHECK HASH", "MOUNT", "READ INDEX",
                 "SCAN FOLDER", "RESOLVE NAME", "OPEN VOLUME", "QUEUE"]
        out = []
        addr = self.rng.randrange(0x1000, 0xFFFF)
        for _ in range(70):
            addr += self.rng.randrange(4, 64)
            words = " ".join(f"{self.rng.randrange(0, 1 << 32):08X}" for _ in range(3))
            out.append(f"0x{addr:06X}  {words}  {self.rng.choice(verbs)}  {self.rng.randrange(0, 9)}")
        return out

    # ---- timing ---------------------------------------------------------------- #
    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, now - self.last) * self.speed
        self.last = now
        self.stage_t += dt
        self.scan_y = (self.scan_y + dt * 260) % max(1, self.height() + 120)
        if self.tips and self.stage != "memory":
            self._tick_tip(dt)
        if self.stage == "memory" and self.stage_t >= self.MEMORY_SECS:
            self._next("header")
        elif self.stage == "header":
            total = sum(len(line) + 1 for line in self.header)
            self.chars = min(total, self.chars + dt * 220)
            if self.chars >= total and self.work_done and self.stage_t > self.HOLD_SECS:
                self.tip_wait += dt
                if self._tip_done() or self.tip_wait >= self.TIP_MAX_WAIT:
                    self._next("scroll")
        elif self.stage == "scroll" and self.stage_t >= self.SCROLL_SECS:
            self._next("emblem")
        elif self.stage == "emblem" and self.stage_t >= self.EMBLEM_SECS:
            self._next("fade")
        elif self.stage == "fade" and self.stage_t >= self.FADE_SECS:
            self._close()
            return
        if self.parent() is not None and self.geometry() != self.parent().rect():
            self.setGeometry(self.parent().rect())
        self.update()

    def _tick_tip(self, dt: float) -> None:
        text = self.tips[self.tip_i % len(self.tips)][1]
        if self.tip_chars < len(text):
            self.tip_chars = min(len(text), self.tip_chars + dt * self.TIP_CPS)
        else:
            self.tip_hold += dt
            if self.tip_hold >= self.TIP_READ_SECS and self.stage == "header":   # only rotate while waiting
                self.tip_i += 1
                self.tip_chars = self.tip_hold = 0.0

    def _tip_done(self) -> bool:
        if not self.tips:
            return True
        return self.tip_chars >= len(self.tips[self.tip_i % len(self.tips)][1])

    def _next(self, stage: str) -> None:
        self.stage = stage
        self.stage_t = 0.0

    def _close(self) -> None:
        self.timer.stop()
        self.hide()
        self.deleteLater()

    def mousePressEvent(self, e) -> None:
        self._skip()

    def keyPressEvent(self, e) -> None:
        self._skip()

    def _skip(self) -> None:
        if self.work_done:
            self._next("fade")
        else:
            self.speed = 4.0  # can't skip the real work, but stop waiting on the animation

    # ---- drawing -------------------------------------------------------------- #
    def _font(self, px: int, bold: bool = False) -> QFont:
        f = QFont()
        f.setFamilies(MONO)
        f.setStyleHint(QFont.Monospace)
        f.setPixelSize(max(8, px))
        f.setBold(bold)
        return f

    def _glow_text(self, p: QPainter, x: float, y: float, text: str, alpha: int = 255) -> None:
        c = QColor(self.color)
        c.setAlpha(min(alpha, 60))
        p.setPen(c)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawText(QPointF(x + dx, y + dy), text)
        c.setAlpha(alpha)
        p.setPen(c)
        p.drawText(QPointF(x, y), text)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(4, 8, 6))
        unit = max(10, min(w, h) // 46)
        fade = 1.0
        if self.stage == "fade":
            fade = max(0.0, 1.0 - self.stage_t / self.FADE_SECS)
        if self.stage == "memory":
            self._draw_memory(p, w, h, unit)
        elif self.stage in ("header", "scroll"):
            self._draw_header(p, w, h, unit)
        else:
            self._draw_emblem(p, w, h, unit, fade)
        if self.tips and self.stage != "memory":
            self._draw_tip(p, w, h, unit, fade)
        self._draw_crt(p, w, h, fade)
        p.end()

    def _draw_memory(self, p: QPainter, w: int, h: int, unit: int) -> None:
        p.setFont(self._font(int(unit * 0.8)))
        line_h = unit * 1.05
        progress = self.stage_t / self.MEMORY_SECS
        y0 = h - progress * (len(self.memory) * line_h + h)
        for i, line in enumerate(self.memory):
            y = y0 + i * line_h
            if -line_h < y < h + line_h:
                self._glow_text(p, unit, y, line, 200)

    def _draw_header(self, p: QPainter, w: int, h: int, unit: int) -> None:
        p.setFont(self._font(unit, bold=True))
        line_h = unit * 1.5
        offset = 0.0
        if self.stage == "scroll":
            offset = (self.stage_t / self.SCROLL_SECS) * (len(self.header) * line_h + unit * 3)
        remaining = int(self.chars)
        x0, y0 = unit * 2, unit * 3 - offset
        cursor_at: Optional[QPointF] = None
        metrics = p.fontMetrics()
        for i, line in enumerate(self.header):
            shown = line[:max(0, remaining)]
            remaining -= len(line) + 1
            y = y0 + i * line_h
            if shown:
                self._glow_text(p, x0, y, shown)
            if remaining < 0 and cursor_at is None:
                cursor_at = QPointF(x0 + metrics.horizontalAdvance(shown), y)
        if cursor_at is None:
            cursor_at = QPointF(x0, y0 + len(self.header) * line_h)
        if self.stage == "header" and int(self.stage_t * 2.4) % 2 == 0:
            p.fillRect(QRectF(cursor_at.x() + 2, cursor_at.y() - unit * 0.85, unit * 0.6, unit), self.color)

    @staticmethod
    def _wrap(text: str, metrics, width: float) -> list[str]:
        lines, cur = [], ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            if cur and metrics.horizontalAdvance(trial) > width:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        return lines + ([cur] if cur else [])

    def _draw_tip(self, p: QPainter, w: int, h: int, unit: int, fade: float) -> None:
        """A transmission box along the bottom: who's talking, then their tip typing out."""
        from .boot_tips import EGGMAN

        speaker, text = self.tips[self.tip_i % len(self.tips)]
        alpha = int(255 * fade)
        box_w = min(w - unit * 4, unit * 58)
        x0 = (w - box_w) / 2
        p.setFont(self._font(int(unit * 0.95)))
        metrics = p.fontMetrics()
        lines = self._wrap(text, metrics, box_w - unit * 2)
        line_h = unit * 1.35
        box_h = unit * 3.0 + line_h * max(3, len(lines))
        y0 = h - box_h - unit * 1.6
        c = QColor(self.color)
        c.setAlpha(int(alpha * 0.85))
        bg = QColor(4, 8, 6, int(alpha * 0.9))
        p.setPen(QPen(c, max(1, unit // 8)))
        p.setBrush(bg)
        p.drawRect(QRectF(x0, y0, box_w, box_h))
        # header: TIP for Tails, an angrier INCOMING TRANSMISSION for Eggman (it flickers)
        evil = speaker == EGGMAN
        tag = f"!! INCOMING TRANSMISSION // {speaker} !!" if evil else f"TIP // {speaker}"
        p.setFont(self._font(int(unit * 0.85), bold=True))
        flicker = 1.0 if not evil else (0.55 + 0.45 * (math.sin(self.stage_t * 11) > -0.3))
        tw = p.fontMetrics().horizontalAdvance(tag)
        p.fillRect(QRectF(x0, y0, tw + unit * 1.6, unit * 1.5), c)
        p.setPen(QColor(4, 8, 6, int(alpha * flicker)))
        p.drawText(QPointF(x0 + unit * 0.8, y0 + unit * 1.1), tag)
        # the tip itself, typed
        p.setFont(self._font(int(unit * 0.95)))
        remaining = int(self.tip_chars)
        y = y0 + unit * 2.9
        for line in lines:
            shown = line[:max(0, remaining)]
            remaining -= len(line) + 1
            if shown:
                self._glow_text(p, x0 + unit, y, shown, alpha)
            if remaining < 0:
                if int(self.stage_t * 2.4) % 2 == 0:
                    cx = x0 + unit + metrics.horizontalAdvance(shown) + 2
                    p.fillRect(QRectF(cx, y - unit * 0.8, unit * 0.5, unit * 0.9), c)
                break
            y += line_h

    def _draw_emblem(self, p: QPainter, w: int, h: int, unit: int, fade: float) -> None:
        t = self.stage_t if self.stage == "emblem" else self.EMBLEM_SECS
        cx, cy = w / 2, h / 2 - unit * 2
        r = min(w, h) * 0.16
        alpha = int(255 * fade)
        self._draw_ring(p, cx, cy, r, t, alpha)
        # blinking INITIATING... and a progress bar
        p.setFont(self._font(int(unit * 1.1), bold=True))
        label = "INITIATING..."
        blink = int(150 + 105 * math.sin(t * 6))
        tw = p.fontMetrics().horizontalAdvance(label)
        self._glow_text(p, cx - tw / 2, cy + r + unit * 3.2, label, int(blink * fade))
        bar_w, bar_h = r * 2.4, unit * 0.55
        bx, by = cx - bar_w / 2, cy + r + unit * 4.4
        c = QColor(self.color)
        c.setAlpha(alpha)
        p.setPen(QPen(c, max(1, unit // 8)))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(bx, by, bar_w, bar_h))
        frac = min(1.0, t / (self.EMBLEM_SECS * 0.9))
        p.fillRect(QRectF(bx + 2, by + 2, (bar_w - 4) * frac, bar_h - 4), c)

    def _draw_ring(self, p: QPainter, cx: float, cy: float, r: float, t: float, alpha: int) -> None:
        """A ring spinning like a coin, with speed lines rushing past."""
        line = QColor(self.color)
        for k in range(26):
            seed = (k * 7919) % 97 / 97
            ang = seed * math.tau
            dist = ((t * 1.6 + seed) % 1.0) * r * 3.2 + r * 0.9
            ln = r * (0.25 + seed * 0.5)
            c = QColor(line)
            c.setAlpha(int(alpha * (0.25 + 0.5 * seed)))
            p.setPen(QPen(c, max(1.5, r * 0.018)))
            p.drawLine(QPointF(cx + math.cos(ang) * dist, cy + math.sin(ang) * dist),
                       QPointF(cx + math.cos(ang) * (dist + ln), cy + math.sin(ang) * (dist + ln)))
        spin = abs(math.cos(t * 5.5))
        rx = max(r * 0.08, r * spin)
        c = QColor(line)
        c.setAlpha(alpha)
        p.setPen(QPen(c, max(3.0, r * 0.16)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), rx, r)
        shine = QColor("#ffffff")
        shine.setAlpha(int(alpha * 0.55 * spin))
        p.setPen(QPen(shine, max(1.5, r * 0.04)))
        p.drawArc(QRectF(cx - rx * 0.8, cy - r * 0.8, rx * 1.6, r * 1.6), 100 * 16, 50 * 16)

    def _draw_crt(self, p: QPainter, w: int, h: int, fade: float) -> None:
        # scan lines
        dark = QColor(0, 0, 0, 70)
        for y in range(0, h, 3):
            p.fillRect(0, y, w, 1, dark)
        # moving bright band
        band = QColor(self.color)
        band.setAlpha(int(18 * fade))
        p.fillRect(QRectF(0, self.scan_y - 120, w, 90), band)
        # static
        dot = QColor(self.color)
        dot.setAlpha(int(55 * fade))
        p.setPen(dot)
        jitter = self.rng.random()
        for x, y in self.static[: 260 + int(240 * self.rng.random())]:
            p.drawPoint(QPointF(((x + jitter) % 1.0) * w, ((y + jitter * 0.7) % 1.0) * h))
        # vignette
        g = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.72)
        g.setColorAt(0.55, QColor(0, 0, 0, 0))
        g.setColorAt(1.0, QColor(0, 0, 0, 210))
        p.fillRect(self.rect(), g)
        if fade < 1.0:
            p.fillRect(self.rect(), QColor(0, 0, 0, int(255 * (1 - fade) * 0.6)))
