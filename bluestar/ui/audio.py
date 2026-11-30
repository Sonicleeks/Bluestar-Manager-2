"""Sound previews and video embeds (Discover, the mod page).

  Player           one app-wide QMediaPlayer (QtMultimedia), so one clip plays at a time. It streams
                   GameBanana's preview clips (_aPreviewMedia._aMetadata._sAudioUrl, .ogg / .mp3).
  PlayPauseButton  a round play / pause button. The two symbols hand over the way BitChord Desktop
                   Revived's player does (github.com/Bntagaaa/BitChord-Desktop-Revived, GPL-3.0,
                   ui/player/ExpandedPlayPauseMotion.kt): a spring with damping ratio 0.68 and stiffness
                   170. The outgoing symbol shrinks to 35% and blurs out, the incoming one grows to 108%
                   and settles, and a press squeezes the button to 90%. While the clip loads, a spinner
                   takes the symbol's place; while it plays, a ring round the edge shows how far in it is.
  AudioThumb       stands in for a sound's missing preview picture: an equalizer that moves while it plays,
                   with the button in the middle.
  PreviewBar       the mod page's player: button, seek bar, time, volume.
  VideoCard        a YouTube link played in the page (QtWebEngine, youtube-nocookie embed), or its
                   thumbnail with a play mark that opens it in the browser when QtWebEngine isn't there.

This is a rewrite in Python / Qt painting. The Kotlin code is not copied.
"""
from __future__ import annotations

import math
import time
import webbrowser
from typing import Optional

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QSlider, QVBoxLayout, QWidget

from . import motion
from .look import look

try:                                    # QtMultimedia ships with PySide6; guarded for slim installs
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
except Exception:  # noqa: BLE001
    QAudioOutput = QMediaPlayer = None

# BitChord's ExpandedPlayPauseSpec (as behaviour)
DAMPING_RATIO = 0.68
STIFFNESS = 170.0
MIN_SCALE, MAX_SCALE = 0.35, 1.08
BLUR_FRACTION = 0.16
PRESS_SCALE = 0.90


def symbol_scale(weight: float) -> float:
    return max(MIN_SCALE, min(MAX_SCALE, weight))


def symbol_alpha(weight: float) -> float:
    w = max(0.0, min(1.0, weight))
    return w * w * (3 - 2 * w)


def symbol_blur(weight: float) -> float:
    return BLUR_FRACTION * (1 - max(0.0, min(1.0, weight)))


def spring_step(x: float, v: float, target: float, dt: float) -> tuple[float, float]:
    """The play/pause spring (mass 1): damping = 2 * ratio * sqrt(stiffness)."""
    c = 2 * DAMPING_RATIO * math.sqrt(STIFFNESS)
    steps = max(1, int(dt / 0.004))
    h = dt / steps
    for _ in range(steps):
        a = STIFFNESS * (target - x) - c * v
        v += a * h
        x += v * h
    return x, v


def fmt_time(ms: int) -> str:
    s = max(0, int(ms // 1000))
    return f"{s // 60}:{s % 60:02d}"


# --------------------------------------------------------------------------- #
# the player
# --------------------------------------------------------------------------- #
class Player(QObject):
    """One clip at a time. state: stopped | loading | playing | paused | error."""

    changed = Signal()

    _inst: Optional["Player"] = None

    @classmethod
    def get(cls) -> "Player":
        if cls._inst is None:
            cls._inst = Player()
        return cls._inst

    def __init__(self):
        super().__init__()
        self.url = ""
        self.state = "stopped"
        self.position = 0
        self.duration = 0
        self.error = ""
        self.volume = 0.7
        self.want = False                # we asked it to play (so "stopped while loading" means loading)
        self.mp = None
        self.out = None
        if QMediaPlayer is not None:
            try:
                self.mp = QMediaPlayer(self)
                self.out = QAudioOutput(self)
                self.out.setVolume(self.volume)
                self.mp.setAudioOutput(self.out)
                self.mp.playbackStateChanged.connect(lambda *_a: self._sync())
                self.mp.mediaStatusChanged.connect(lambda *_a: self._sync())
                self.mp.positionChanged.connect(self._pos)
                self.mp.durationChanged.connect(self._dur)
                self.mp.errorOccurred.connect(self._err)
            except Exception:  # noqa: BLE001 - no audio backend
                self.mp = None

    @property
    def available(self) -> bool:
        return self.mp is not None

    def state_for(self, url: str) -> str:
        return self.state if url and url == self.url else "stopped"

    def toggle(self, url: str) -> None:
        if not url:
            return
        if not self.available:
            webbrowser.open(url)           # no audio backend: let the system play it
            return
        if url == self.url and self.state in ("playing", "loading"):
            self.want = False
            self.mp.pause()
            self.state = "paused"
        elif url == self.url and self.state == "paused":
            self.want = True
            self.mp.play()
            self.state = "playing"
        else:
            self.want = False
            self.mp.stop()
            self.want = True
            self.url, self.position, self.duration, self.error = url, 0, 0, ""
            self.state = "loading"
            self.mp.setSource(QUrl(url) if "://" in url else QUrl.fromLocalFile(url))   # web clip or a file
            self.mp.play()
        self.changed.emit()

    def stop(self) -> None:
        self.want = False
        if self.mp is not None:
            self.mp.stop()
        self.state = "stopped"
        self.position = 0
        self.changed.emit()

    def seek(self, ms: int) -> None:
        if self.mp is not None:
            self.mp.setPosition(max(0, int(ms)))

    def set_volume(self, v: float) -> None:
        self.volume = max(0.0, min(1.0, float(v)))
        if self.out is not None:
            self.out.setVolume(self.volume)
        self.changed.emit()

    def progress(self, url: str) -> float:
        if url != self.url or not self.duration:
            return 0.0
        return max(0.0, min(1.0, self.position / self.duration))

    # ---- QMediaPlayer -> our state ----------------------------------------------------------------- #
    def _sync(self) -> None:
        mp = self.mp
        if mp is None:
            return
        ps = mp.playbackState()
        ms = mp.mediaStatus()
        if ms == QMediaPlayer.MediaStatus.EndOfMedia:
            self.state, self.position, self.want = "stopped", 0, False
        elif ms == QMediaPlayer.MediaStatus.InvalidMedia:
            self.state, self.want = "error", False
            self.error = self.error or "this clip can't be played"
        elif ps == QMediaPlayer.PlaybackState.StoppedState and self.want:
            self.state = "loading"
        elif ms in (QMediaPlayer.MediaStatus.LoadingMedia, QMediaPlayer.MediaStatus.StalledMedia) \
                and ps == QMediaPlayer.PlaybackState.PlayingState:
            self.state = "loading"
        elif ps == QMediaPlayer.PlaybackState.PlayingState:
            self.state = "playing"
        elif ps == QMediaPlayer.PlaybackState.PausedState:
            self.state = "paused"
        elif self.state != "error":
            self.state = "stopped"
        self.changed.emit()

    def _pos(self, ms: int) -> None:
        self.position = int(ms)
        if self.state == "loading" and ms > 0:
            self.state = "playing"
        self.changed.emit()

    def _dur(self, ms: int) -> None:
        self.duration = int(ms)
        self.changed.emit()

    def _err(self, *_a) -> None:
        self.error = self.mp.errorString() if self.mp is not None else "error"
        self.state, self.want = "error", False
        self.changed.emit()


# --------------------------------------------------------------------------- #
# the button
# --------------------------------------------------------------------------- #
class PlayPauseButton(QWidget):
    """Round play / pause for one clip (BitChord's play-pause hand-over)."""

    def __init__(self, url: str, size: int = 44, parent=None, ring: bool = True):
        super().__init__(parent)
        self.url = url
        self.base = size
        self.ring = ring
        self.phase = 0.0                 # 0 = play symbol, 1 = pause symbol
        self.vel = 0.0
        self.press = 1.0
        self.press_v = 0.0
        self.down = False
        self.hover = 0.0
        self.t0 = time.monotonic()
        self._last = self.t0
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Play the preview" if url else "No preview")
        self.player = Player.get()
        self.player.changed.connect(self._changed)
        self._timer = motion.frame_timer(self, self._tick)
        look().register(self)
        self._changed()

    def restyle(self, lk) -> None:
        self.setFixedSize(lk.px(self.base), lk.px(self.base))
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(look().px(self.base), look().px(self.base))

    def target(self) -> float:
        return 1.0 if self.player.state_for(self.url) in ("playing", "loading") else 0.0

    def _changed(self) -> None:
        try:
            if motion.reduced():
                self.phase = self.target()
            self._kick()
            st = self.player.state_for(self.url)
            self.setToolTip({"playing": "Pause", "loading": "Loading…", "error": "Couldn't play: " + self.player.error}
                            .get(st, "Play the preview"))
        except RuntimeError:
            pass

    def _kick(self) -> None:
        if not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.setInterval(motion.frame_ms())
            self._timer.start()
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = max(0.001, min(0.05, now - self._last))
        self._last = now
        tgt = self.target()
        self.phase, self.vel = spring_step(self.phase, self.vel, tgt, dt)
        press_t = PRESS_SCALE if self.down else 1.0
        self.press, self.press_v = spring_step(self.press, self.press_v, press_t, dt * 1.6)
        hover_t = 1.0 if self.underMouse() else 0.0
        self.hover += (hover_t - self.hover) * min(1.0, dt * 14)
        st = self.player.state_for(self.url)
        settled = abs(self.phase - tgt) < 1e-3 and abs(self.vel) < 1e-2 and abs(self.press - press_t) < 1e-3 \
            and abs(self.hover - hover_t) < 0.01
        if settled and st not in ("playing", "loading"):
            self.phase, self.vel, self.press = tgt, 0.0, press_t
            self._timer.stop()
        self.update()

    def enterEvent(self, e) -> None:
        self._kick()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._kick()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.down = True
            self._kick()
            e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self.down and e.button() == Qt.LeftButton:
            self.down = False
            self._kick()
            if self.rect().contains(e.position().toPoint()):
                self.player.toggle(self.url)
            e.accept()

    # ---- painting --------------------------------------------------------------------------------- #
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lk = look()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        c = r.center()
        p.translate(c)
        s = self.press * (1 + 0.04 * self.hover)
        p.scale(s, s)
        p.translate(-c)
        brand = lk.color("brand")
        bg = QColor(brand)
        if not self.url:
            bg = lk.color("divider")
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawEllipse(r)
        fg = lk.color("brand_fg") if self.url else lk.color("muted")
        st = self.player.state_for(self.url)
        rad = r.width() / 2
        if self.ring and st in ("playing", "paused") and self.player.duration:
            prog = self.player.progress(self.url)
            track = QColor(fg)
            track.setAlphaF(0.25)
            w = max(2.0, rad * 0.09)
            ring = r.adjusted(w / 2 + 1, w / 2 + 1, -w / 2 - 1, -w / 2 - 1)
            p.setPen(QPen(track, w))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(ring)
            p.setPen(QPen(fg, w, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, 90 * 16, int(-360 * 16 * prog))
        if st == "loading" and not motion.reduced():
            w = max(2.0, rad * 0.1)
            ring = r.adjusted(rad * 0.3, rad * 0.3, -rad * 0.3, -rad * 0.3)
            ang = (time.monotonic() - self.t0) * 360
            p.setPen(QPen(fg, w, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(ring, int(-ang * 16), 270 * 16)
            p.end()
            return
        glyph = rad * 0.9
        self._symbol(p, c, glyph, 1 - self.phase, fg, play=True)
        self._symbol(p, c, glyph, self.phase, fg, play=False)
        p.end()

    def _symbol(self, p: QPainter, c: QPointF, size: float, weight: float, color: QColor, play: bool) -> None:
        a = symbol_alpha(weight)
        if a <= 0.005:
            return
        sc = symbol_scale(weight)
        blur = symbol_blur(weight) * size
        path = self._path(size * sc, play)
        p.save()
        p.translate(c.x() + (size * 0.06 * sc if play else 0), c.y())   # a triangle looks centred a bit right
        for i, k in enumerate((1.0, 0.5, 0.25) if blur > 0.3 else (1.0,)):
            col = QColor(color)
            col.setAlphaF(a * k * (1.0 if i == 0 else 0.35))
            p.setPen(QPen(col, blur * i * 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin) if i else Qt.NoPen)
            p.setBrush(col if i == 0 else Qt.NoBrush)
            p.drawPath(path)
        p.restore()

    @staticmethod
    def _path(size: float, play: bool) -> QPainterPath:
        path = QPainterPath()
        h = size * 0.5
        if play:                            # rounded triangle
            pts = [QPointF(-h * 0.55, -h * 0.62), QPointF(h * 0.62, 0), QPointF(-h * 0.55, h * 0.62)]
            path.moveTo(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            path.closeSubpath()
        else:                               # two rounded bars
            bw, bh = h * 0.32, h * 1.15
            for x in (-h * 0.42, h * 0.1):
                path.addRoundedRect(QRectF(x, -bh / 2, bw, bh), bw * 0.3, bw * 0.3)
        return path


# --------------------------------------------------------------------------- #
# a sound's preview box (instead of "no preview")
# --------------------------------------------------------------------------- #
class AudioThumb(QWidget):
    """Equalizer backdrop + play / pause, the size of the preview picture it replaces."""

    def __init__(self, w: int, h: int, url: str, parent=None):
        super().__init__(parent)
        self.base = (w, h)
        self.url = url
        self.t0 = time.monotonic()
        self.button = PlayPauseButton(url, max(28, int(min(w, h) * 0.5)), self)
        self.player = Player.get()
        self.player.changed.connect(self._changed)
        self._timer = motion.frame_timer(self, self.update)
        self.levels = [0.2] * 12
        look().register(self)

    def restyle(self, lk) -> None:
        self.setFixedSize(lk.px(self.base[0]), lk.px(self.base[1]))
        self._place()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place()

    def _place(self) -> None:
        b = self.button
        b.move((self.width() - b.width()) // 2, (self.height() - b.height()) // 2)

    def _changed(self) -> None:
        try:
            playing = self.player.state_for(self.url) == "playing" and not motion.reduced()
            if playing and not self._timer.isActive():
                self._timer.setInterval(motion.frame_ms())
                self._timer.start()
            elif not playing:
                self._timer.stop()
            self.update()
        except RuntimeError:
            pass

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lk = look()
        r = QRectF(self.rect())
        rad = lk.px(8)
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        p.setClipPath(path)
        p.fillRect(r, lk.color("bg2") if lk.theme != "light" else lk.color("raised"))
        playing = self.player.state_for(self.url) == "playing"
        t = time.monotonic() - self.t0
        brand = lk.color("brand")
        n = len(self.levels)
        bw = r.width() / (n * 1.6)
        gap = (r.width() - n * bw) / (n + 1)
        prog = self.player.progress(self.url)
        for i in range(n):
            if playing:
                lv = 0.25 + 0.7 * (0.5 + 0.5 * math.sin(t * (3.1 + i * 0.37) + i * 1.7)) * \
                    (0.6 + 0.4 * math.sin(t * 1.3 + i))
            else:
                lv = 0.18 + 0.12 * (0.5 + 0.5 * math.sin(i * 1.9))      # a still waveform
            self.levels[i] += (lv - self.levels[i]) * 0.35
            h = r.height() * 0.8 * self.levels[i]
            x = r.left() + gap * (i + 1) + bw * i
            col = QColor(brand)
            col.setAlphaF(0.55 if (i + 0.5) / n <= prog else 0.22)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(col))
            p.drawRoundedRect(QRectF(x, r.center().y() - h / 2, bw, h), bw / 2, bw / 2)
        p.end()


# --------------------------------------------------------------------------- #
# the mod page's player
# --------------------------------------------------------------------------- #
class PreviewBar(QWidget):
    def __init__(self, url: str, parent=None):
        super().__init__(parent)
        from .controls import label

        self.url = url
        self.player = Player.get()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(look().px(10))
        self.button = PlayPauseButton(url, 40)
        lay.addWidget(self.button)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.sliderReleased.connect(self._seek)
        lay.addWidget(self.seek, 1)
        self.time = label("0:00 / 0:00", "muted")
        lay.addWidget(self.time)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(int(self.player.volume * 100))
        self.vol.setFixedWidth(look().px(90))
        self.vol.valueChanged.connect(lambda v: self.player.set_volume(v / 100))
        lay.addWidget(label("🔊", "muted"))
        lay.addWidget(self.vol)
        self.player.changed.connect(self._changed)
        self._changed()

    def _seek(self) -> None:
        if self.player.url == self.url and self.player.duration:
            self.player.seek(self.seek.value() / 1000 * self.player.duration)

    def _changed(self) -> None:
        try:
            mine = self.player.url == self.url
            pos = self.player.position if mine else 0
            dur = self.player.duration if mine else 0
            if not self.seek.isSliderDown():
                self.seek.setValue(int(1000 * pos / dur) if dur else 0)
            self.time.setText(f"{fmt_time(pos)} / {fmt_time(dur)}")
        except RuntimeError:
            pass


# --------------------------------------------------------------------------- #
# videos (YouTube embeds)
# --------------------------------------------------------------------------- #
def web_engine():
    """QWebEngineView, or None when QtWebEngine isn't installed (or failed to start)."""
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView

        return QWebEngineView
    except Exception:  # noqa: BLE001
        return None


def embed_url(video_id: str) -> str:
    return f"https://www.youtube-nocookie.com/embed/{video_id}?rel=0&modestbranding=1"


def thumb_url(video_id: str) -> str:
    return f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg"


class VideoCard(QWidget):
    """One embedded video. YouTube: played in the page when QtWebEngine is there; otherwise its
    thumbnail with a play mark, opening the video in the browser. Other links: a button."""

    def __init__(self, app, url: str, parent=None):
        super().__init__(parent)
        from ..api import gamebanana as gb
        from .controls import Button, Thumb, label

        self.url = url
        self.vid = gb.youtube_id(url)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        view_cls = web_engine() if self.vid else None
        self.view = None
        if view_cls is not None:
            self.view = view_cls()
            self.view.setMinimumHeight(look().px(300))
            self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.view.setUrl(QUrl(embed_url(self.vid)))
            lay.addWidget(self.view, 1)
        elif self.vid:
            self.thumb = Thumb(480, 270, text="YouTube video", fluid=True)
            self.thumb.setCursor(Qt.PointingHandCursor)
            self.thumb.mousePressEvent = lambda _e: webbrowser.open(url)
            app.images.load(thumb_url(self.vid), self.thumb.set_source)
            lay.addWidget(self.thumb, 0, Qt.AlignHCenter)
            lay.addWidget(label("QtWebEngine isn't installed, so the video opens in your browser.", "muted"))
        btn = Button("Open " + ("on YouTube" if self.vid else url[:60]), kind="ghost", icon="open_in_new")
        btn.clicked.connect(lambda *_a: webbrowser.open(url))
        lay.addWidget(btn, 0, Qt.AlignLeft)

    def stop(self) -> None:
        """Leaving the page: stop the video (QWebEngineView keeps playing otherwise)."""
        if self.view is not None:
            try:
                self.view.setUrl(QUrl("about:blank"))
            except RuntimeError:
                pass


__all__ = ["Player", "PlayPauseButton", "AudioThumb", "PreviewBar", "VideoCard", "web_engine", "embed_url",
           "thumb_url", "spring_step", "symbol_scale", "symbol_alpha", "symbol_blur", "fmt_time"]
