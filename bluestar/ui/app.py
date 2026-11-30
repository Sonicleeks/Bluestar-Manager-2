"""Main window (port of the Modrinth App shell, built with Qt-RoastedDuck-Widgets)."""
from __future__ import annotations

import gc
import sys
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QEasingCurve, QObject, QTimer, QVariantAnimation, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar,
                               QVBoxLayout, QWidget)

from .. import __version__, event, games, launcher
from ..error import BluestarError
from ..state import State
from ..util import fmt_size
from . import magic, motion, transitions
from .physics import feel
from .controls import Button, ClickLabel, MenuNavButton, NavButton, PlayButton, label
from .images import ImageCache
from .look import Look, look, set_look


class Bridge(QObject):
    """Runs callables on the GUI thread (worker threads emit, Qt queues)."""

    call = Signal(object)

    def __init__(self, on_error: Callable[[Exception], None]):
        super().__init__()
        self.on_error = on_error
        self.call.connect(self._run)

    @Slot(object)
    def _run(self, fn) -> None:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            self.on_error(e)


def is_text_problem(p: str) -> bool:
    """Problems from merging Blue Star text changes (see InstanceManager.rebuild_text)."""
    return p.lower().startswith("text changes")


def app_title() -> str:
    """Bluestar Manager 2 (Sonic Racing: CrossWorlds)."""
    g = games.active()
    return g.title or f"{g.short} Mod Manager"


class Page(QWidget):
    title = ""
    nav = ""

    def __init__(self, app: "MainWindow", **_kw):
        super().__init__()
        self.setObjectName("page")
        self.app = app
        self.core = app.core
        self.lay = QVBoxLayout(self)
        p = look().px
        self.lay.setContentsMargins(p(20), p(6), p(20), p(10))
        self.lay.setSpacing(p(12))

    def on_event(self, kind: str, payload: dict) -> None:
        pass


class MainWindow(QMainWindow):
    def __init__(self, core: Optional[State] = None):
        super().__init__()
        self.core = core or State.get()
        s = self.core.settings
        from . import fonts

        fonts.load()
        fonts.set_mode(s.ui_font, s.custom_font_family, s.custom_font_file)
        lk = Look(s.theme, s.ui_scale, s.auto_scale, accent=games.active().accent, color_theme=s.color_theme)
        set_look(lk)
        motion.set_reduce_motion(s.reduce_motion)
        motion.set_celebrations(s.celebrations)
        self.apply_transition_settings()
        self.apply_effect_settings(refresh=False)
        self._hooks = transitions.install(QApplication.instance())
        self._magic_hooks = magic.install(QApplication.instance())
        from . import iconfx

        self._icon_hooks = iconfx.install(QApplication.instance())
        self._theme = (lk.theme, lk.color_theme)
        self.setWindowTitle(f"{app_title()} {__version__}")
        self.resize(1280, 800)
        self.setMinimumSize(900, 600)

        self.bridge = Bridge(self.show_error)
        self.images = ImageCache(self)
        self._busy = 0
        self._mutating = False
        self.history: list[tuple[str, dict]] = []
        self.page: Optional[Page] = None
        self.page_name = ""
        self.rail_collapsed = False
        self.uasset_doc = None        # the file open in the UAsset Editor survives page changes
        self.animswap_state = None
        self.text_state = None

        self._build()
        lk.changed.connect(self._restyle)
        self._restyle()
        self.apply_theme_settings()
        self._unlisten = event.listen(lambda kind, payload: self.ui(self._on_event, kind, payload))
        for seq, fn in (("Ctrl+=", lambda: self.zoom(+0.1)), ("Ctrl++", lambda: self.zoom(+0.1)),
                        ("Ctrl+-", lambda: self.zoom(-0.1)), ("Ctrl+0", lambda: self.zoom(0)),
                        ("Alt+Left", self.back), ("Ctrl+F", lambda: self.navigate("browse"))):
            QShortcut(QKeySequence(seq), self, activated=fn)
        # Python's garbage collector only on this (the GUI) thread: a collection that happens to run on a
        # download thread could otherwise destroy a Qt widget from the wrong thread and hang or crash Qt
        gc.disable()
        self._gc_timer = QTimer(self)
        self._gc_timer.setInterval(5000)
        self._gc_timer.timeout.connect(gc.collect)
        self._gc_timer.start()
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(120)
        self._resize_timer.timeout.connect(lambda: look().window_resized(self.width(), self.height()))
        self.navigate("home")
        QTimer.singleShot(300, self._first_run)

    # ================================================================== #
    # layout
    # ================================================================== #
    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        from .backdrop import Backdrop, PopHook

        self.backdrop = Backdrop(root)          # the theme's animated background, under everything
        self._root = root
        self._crt = None                        # CRT overlay (Settings -> Motion & effects)
        self._pop_hook = PopHook(self.backdrop)
        QApplication.instance().installEventFilter(self._pop_hook)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- navigation rail (rrd FlexibleSidebarButton) ----------------- #
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        rl = QVBoxLayout(self.rail)
        self.rail_lay = rl
        self.collapse_btn = MenuNavButton("Collapse")
        self.collapse_btn.clicked.connect(self.toggle_rail)
        rl.addWidget(self.collapse_btn)
        self.nav: dict[str, NavButton] = {}
        for key, icon_name, text in (("home", "home", "Home"), ("browse", "explore", "Discover"),
                                     ("library", "grid_view", "Library")):
            b = NavButton(icon_name, text)
            b.clicked.connect(lambda _=False, k=key: self.navigate(k))
            rl.addWidget(b)
            self.nav[key] = b
        if games.active().ue_project:  # Unreal games get the .uasset tools
            for key, icon_name, text in (("uasset", "data_object", "UAsset Editor"),
                                         ("animswap", "swap_horiz", "Anim Swapper"),
                                         ("css", "dashboard", "CSS order"),
                                         ("text", "translate", "Text Changer")):
                b = NavButton(icon_name, text)
                b.clicked.connect(lambda _=False, k=key: self.navigate(k))
                rl.addWidget(b)
                self.nav[key] = b
        self.new_btn = NavButton("add_circle", "New instance")
        self.new_btn.clicked.connect(self.new_instance)
        rl.addWidget(self.new_btn)
        rl.addStretch(1)
        b = NavButton("settings", "Settings")
        b.clicked.connect(lambda: self.navigate("settings"))
        rl.addWidget(b)
        self.nav["settings"] = b
        outer.addWidget(self.rail)

        # ---- main column ------------------------------------------------ #
        main = QWidget()
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        outer.addWidget(main, 1)

        header = QWidget()
        self.header_lay = QHBoxLayout(header)
        self.back_btn = Button("", kind="ghost", height=34, icon="arrow_back")
        self.back_btn.clicked.connect(self.back)
        self.title_lbl = label("", "h2")
        self.applied_icon = QLabel()
        self.applied_lbl = ClickLabel("", "muted")
        self.applied_lbl.clicked.connect(lambda: self.core.instances.applied_id and self.navigate(
            "instance", instance_id=self.core.instances.applied_id))
        self.play_btn = PlayButton()
        self.play_btn.clicked.connect(self.play_applied)
        for w in (self.back_btn, self.title_lbl):
            self.header_lay.addWidget(w)
        self.header_lay.addStretch(1)
        self.header_lay.addWidget(self.applied_icon)
        self.header_lay.addWidget(self.applied_lbl)
        self.header_lay.addWidget(self.play_btn)
        ml.addWidget(header)

        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        ml.addWidget(self.body, 1)

        status = QWidget()
        self.status_lay = QHBoxLayout(status)
        self.status_lbl = label("", "muted")
        self.activity = motion.ActivityBars()
        self.status_lay.addWidget(self.activity)
        from .loaders import Loader

        self.status_loader = Loader(size=14)          # the chosen loading animation, if Settings say so
        self.status_loader.hide()
        self.status_lay.addWidget(self.status_loader)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status_lay.addWidget(self.status_lbl, 1)
        self.status_lay.addWidget(self.progress)
        ml.addWidget(status)

    def _restyle(self) -> None:
        lk = look()
        p = lk.px
        now = (lk.theme, lk.color_theme)
        if now != getattr(self, "_theme", now):  # baked icon colours need a fresh page
            from .icons import clear_cache

            self._theme = now
            clear_cache()
            if self.history:
                name, params = self.history[-1]
                sc = getattr(self.page, "scroll", None)
                pos = sc.verticalScrollBar().value() if sc is not None else 0

                def again():
                    self.navigate(name, _push=False, _transition="none", **params)
                    sc2 = getattr(self.page, "scroll", None)
                    if sc2 is not None:          # stay where you were (e.g. in the theme gallery)
                        QTimer.singleShot(0, lambda: sc2.verticalScrollBar().setValue(pos))

                QTimer.singleShot(0, again)
            for b in [self.collapse_btn, self.new_btn, *self.nav.values()]:
                b.update()
        QApplication.instance().setStyleSheet(lk.qss())
        QApplication.instance().setFont(lk.font(10))
        self.rail_lay.setContentsMargins(p(8), p(12), p(8), p(12))
        self.rail_lay.setSpacing(p(4))
        self.rail.setFixedWidth(p(60) if self.rail_collapsed else p(190))
        self.header_lay.setContentsMargins(p(20), p(12), p(20), p(6))
        self.header_lay.setSpacing(p(12))
        self.status_lay.setContentsMargins(p(20), p(6), p(20), p(8))
        self.progress.setFixedWidth(p(260))
        if self.page is not None:
            m = self.page.lay
            m.setContentsMargins(p(20), p(6), p(20), p(10))
            m.setSpacing(p(12))

    def toggle_rail(self) -> None:
        """Collapse/expand the rail (like rrd FlexibleSidebar_Click), animated."""
        p = look().px
        start = self.rail.width()
        self.rail_collapsed = not self.rail_collapsed
        end = p(60) if self.rail_collapsed else p(190)
        for b in [self.collapse_btn, self.new_btn, *self.nav.values()]:
            b.set_collapsed(self.rail_collapsed)
        self.collapse_btn.set_label("Expand" if self.rail_collapsed else "Collapse")
        self.collapse_btn.set_open(not self.rail_collapsed)
        anim = QVariantAnimation(self)
        anim.setDuration(1 if motion.reduced() else 220)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.valueChanged.connect(lambda v: self.rail.setFixedWidth(int(v)))
        anim.start()
        self._rail_anim = anim

    def zoom(self, delta: float) -> None:
        lk = look()
        new = 1.0 if delta == 0 else round(lk.user_scale + delta, 2)
        lk.set_scale(user_scale=new)
        self.core.settings.ui_scale = lk.user_scale
        self.core.save_settings()
        self.toast(f"UI scale {int(lk.user_scale * 100)}%")

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if hasattr(self, "_resize_timer"):
            self._resize_timer.start()

    # ================================================================== #
    # workers
    # ================================================================== #
    def ui(self, fn: Callable, *args) -> None:
        self.bridge.call.emit(lambda: fn(*args))

    def run_bg(self, work: Callable, done: Optional[Callable] = None, status: str = "",
               on_error: Optional[Callable] = None, quiet: bool = False) -> None:
        if not quiet:
            self._busy += 1
            self.set_status(status or "Working…", busy=True)

        def finish():
            if not quiet:
                self._busy = max(0, self._busy - 1)
                if not self._busy:
                    self.set_status("", busy=False)

        def worker():
            try:
                res = work()
            except Exception as e:  # noqa: BLE001
                self.bridge.call.emit(lambda e=e: (finish(), (on_error or self.show_error)(e)))
                return
            self.bridge.call.emit(lambda: (finish(), done(res) if done else None))

        threading.Thread(target=worker, daemon=True).start()

    def mutate(self, work: Callable, done: Optional[Callable] = None, status: str = "",
               failed: Optional[Callable] = None) -> None:
        if self._mutating:
            motion.shake(self.progress)
            if failed:
                failed(None)
            QMessageBox.information(self, "Busy", "Another install or update is still running. Please wait.")
            return
        self._mutating = True

        def ok(res):
            self._mutating = False
            self._reset_progress()
            self._boot = None
            if done:
                done(res)

        def err(e):
            self._mutating = False
            self._reset_progress()
            boot = getattr(self, "_boot", None)
            if boot is not None:
                try:
                    boot.finish(False)
                except RuntimeError:
                    pass
                self._boot = None
            if failed:
                failed(e)
            self.show_error(e)

        self.run_bg(work, ok, status, on_error=err)

    def progress_cb(self, text: str = "Downloading") -> Callable[[int, int], None]:
        last = [0.0]

        def cb(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last[0] > 0.1 or done == total:
                last[0] = now
                self.ui(self._set_progress, text, done, total)

        return cb

    def step_cb(self) -> Callable[[int, int, str], None]:
        return lambda n, total, text: self.ui(self._set_step, n, total, text)

    # ================================================================== #
    # router
    # ================================================================== #
    NAV_ORDER = {"home": 0, "browse": 1, "project": 2, "library": 3, "instance": 4, "uasset": 5, "animswap": 6, "css": 6.5, "text": 7,
                 "settings": 9, "motionlab": 10}

    def apply_transition_settings(self) -> None:
        s = self.core.settings
        transitions.configure(page=s.page_transition, tabs=s.tab_transitions, buttons=s.button_feedback,
                              dialogs=s.dialog_fade, speed=s.transition_speed, distance=s.page_distance,
                              tab_style=s.tab_style)

    def apply_theme_settings(self) -> None:
        """Colour theme (20 of them), light / dark / OLED, and the animated background."""
        from . import backdrop as bd, themes

        s = self.core.settings
        th = themes.get(s.color_theme)
        style = th.backdrop if s.backdrop == "theme" else s.backdrop
        bd.configure(style if style in themes.BACKDROPS.values() else "none", s.backdrop_fps, s.bubbles,
                     s.bubble_pop, s.backdrop_waves)
        lk = look()
        lk.set_color_theme(th.key, see_through=bd.config.style != "none")
        if getattr(self, "backdrop", None) is not None:
            self.backdrop.apply()
        from .controls import configure_play

        configure_play(s.play_style, s.play_gradient, s.play_color1, s.play_color2, s.play_gradient_dir,
                       s.play_animated, s.play_size, s.play_width)   # "accent" follows the theme
        lk.refresh()

    def apply_effect_settings(self, refresh: bool = True) -> None:
        """Feel (Motion springs) and the Magic UI effects, from Settings -> Motion & effects; icons and the
        rail's hover / indicator / menu animation from Settings -> Appearance."""
        from . import iconfx, icons
        from .controls import configure_nav

        s = self.core.settings
        if icons.icon_set() != s.icon_set:
            icons.set_icon_set(s.icon_set)
            if refresh:
                look().refresh()
        iconfx.configure(s.icon_anim, s.icon_anim_hover)
        configure_nav(s.nav_hover, s.nav_indicator, s.menu_anim, s.menu_text_morph)
        from .controls import configure_layout, configure_play

        configure_layout(s.fit_window, s.loadout_card_width, s.loadout_card_height)
        configure_play(s.play_style, s.play_gradient, s.play_color1, s.play_color2, s.play_gradient_dir,
                       s.play_animated, s.play_size, s.play_width)
        motion.set_fps(s.anim_fps)
        motion.set_smooth_scroll(s.smooth_scroll)
        if getattr(self, "backdrop", None) is not None:
            self.backdrop.apply()          # its timer follows the frame rate too
        feel.set(s.feel, s.feel_stiffness, s.feel_damping, s.feel_mass)
        from . import loaders

        loaders.configure(s.loader_style, s.loader_speed, s.loader_size, s.progress_style, s.check_style)
        from . import notify

        notify.configure(s.notify_style, s.notify_color, s.notify_media, s.notify_icon, s.notify_picture,
                         s.notify_seconds, s.notify_position, s.notify_title, s.notify_logo,
                         s.notify_ease, s.notify_speed)
        self._apply_crt(bool(s.crt_overlay))
        magic.configure(entrance=s.entrance, stagger=int(s.entrance_stagger), click=s.click_effect,
                        hover=s.card_hover, title=s.title_effect, background=s.banner_bg, shimmer=s.shimmer,
                        beam=s.border_beam, dock=s.dock_rail, ticker=s.number_ticker, pulse_play=s.pulse_play,
                        config=s.config_anim, shimmer_style=s.shimmer_style,
                        beam_colors=s.beam_colors, beam_shimmer=s.beam_shimmer, hover_glow=s.hover_glow,
                        glow_intensity=float(s.glow_intensity), glow_blur=float(s.glow_blur),
                        glow_range=float(s.glow_range))
        t = getattr(self, "_pulse_timer", None)
        if t is None:
            t = self._pulse_timer = QTimer(self)
            t.setInterval(4500)
            t.timeout.connect(self._pulse_play)
        if s.pulse_play and not s.reduce_motion:
            t.start()
        else:
            t.stop()
        if refresh:
            for w in self.findChildren(QWidget):
                if hasattr(w, "shimmer") or type(w).__name__ in ("BorderBeam", "Shimmer", "Ambient"):
                    w.update()

    def _apply_crt(self, on: bool) -> None:
        root = getattr(self, "_root", None)
        if root is None:
            return
        if on and self._crt is None:
            from .backdrop import CrtOverlay

            self._crt = CrtOverlay(root)
        elif not on and self._crt is not None:
            self._crt.stop()
            self._crt = None
        elif self._crt is not None:
            self._crt._timer.setInterval(motion.frame_ms())

    def _pulse_play(self) -> None:
        if magic.fx.pulse_play and getattr(self, "play_btn", None) is not None and self.play_btn.isVisible():
            motion.pulse(self.play_btn, 1)

    def navigate(self, name: str, _push: bool = True, _transition: Optional[str] = None, _direction: int = 0,
                 **params) -> None:
        from .pages import PAGES

        old = self.NAV_ORDER.get(self.page_name, 5)
        new = self.NAV_ORDER.get(name, 5)
        direction = _direction or (1 if new >= old else -1)
        tr = transitions.PageTransition(self.body, _transition, direction)
        tr.begin(self.page)
        if self.page is not None:
            self.body_lay.removeWidget(self.page)
            self.page.hide()              # gone now, not when Qt gets round to deleting it (no overlap)
            self.page.deleteLater()
        cls = PAGES[name]
        self.page = cls(self, **params)
        self.body_lay.addWidget(self.page)
        tr.end(self.page)                   # sizes, scales and lays it out before its first frame is painted
        self.page_name = name
        if _push:
            self.history.append((name, params))
            self.history = self.history[-30:]
        magic.title(self.title_lbl, self.page.title)
        for key, b in self.nav.items():
            b.set_active(key == cls.nav)
        self._refresh_header()

    def back(self) -> None:
        if len(self.history) > 1:
            self.history.pop()
            name, params = self.history[-1]
            self.navigate(name, _push=False, _direction=-1, **params)

    def _refresh_header(self) -> None:
        aid = self.core.instances.applied_id
        try:
            inst = self.core.instances.get(aid) if aid else None
        except BluestarError:
            inst = None
        self.applied_lbl.setText(f"Applied: {inst.name} · {inst.enabled_count} mods" if inst
                                 else "No instance applied (vanilla)")
        self.back_btn.setEnabled(len(self.history) > 1)
        from .icons import pixmap
        self.applied_icon.setPixmap(pixmap("check_circle" if inst else "sports_esports", look().px(18),
                                           "brand" if inst else "muted", bool(inst)))

    def _on_event(self, kind: str, payload: dict) -> None:
        if kind == event.INSTANCE_REMOVED and self.page_name == "instance" and \
                getattr(self.page, "instance_id", None) == payload.get("instance_id"):
            self.history = [h for h in self.history if h[1].get("instance_id") != payload.get("instance_id")]
            self.navigate("library")
        elif self.page is not None:
            self.page.on_event(kind, payload)
        self._refresh_header()

    # ================================================================== #
    # status / messages
    # ================================================================== #
    def set_status(self, text: str, busy: Optional[bool] = None) -> None:
        self.status_lbl.setText(text)
        if busy is True and self.progress.maximum() != 0 and self.progress.value() <= 0:
            self.progress.setRange(0, 0)  # indeterminate
        if busy is True:
            if self.core.settings.status_loader:
                self.status_loader.restyle(look())
                self.status_loader.show()
            else:
                self.activity.start()
        elif busy is False:
            self.activity.stop()
            self.status_loader.hide()
            self._reset_progress()

    def _set_progress(self, text: str, done: int, total: int) -> None:
        if total:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(done * 1000 / total))
            self.status_lbl.setText(f"{text}… {done * 100 // total}%  ({fmt_size(done)} of {fmt_size(total)})")
        else:
            self.status_lbl.setText(f"{text}… {fmt_size(done)}")

    def _set_step(self, n: int, total: int, text: str) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(n)
        self.status_lbl.setText(f"{text}  ({n}/{total})")

    def _reset_progress(self) -> None:
        self.progress.setRange(0, 1)
        self.progress.setValue(0)

    def toast(self, text: str, kind: str = "ok") -> None:
        self.status_lbl.setText(text)
        from . import notify

        notify.show(self, text, kind)       # the classic toast, or the Xbox / achievement pop-up (Settings)

    def show_error(self, e: Exception) -> None:
        self.set_status("", busy=False)
        msg = str(e) if isinstance(e, BluestarError) else f"{e.__class__.__name__}: {e}"
        QMessageBox.critical(self, app_title(), msg or e.__class__.__name__)

    hidden_warnings: list = []

    def show_problems(self, problems: list[str], title: str = "Some items had problems", kind: str = "") -> None:
        """kind = "download" / "launch": those pop-ups can be hidden in Settings -> Warnings; they're kept so
        Settings -> Show hidden warnings can still list them."""
        if not problems:
            return
        s = self.core.settings
        if title == "Text changes" or kind == "text":
            kind = "text"
        if s.text_warnings in ("hide", "ignore"):
            # text-change warnings can come mixed into apply / play problems; hide or drop just those
            text_ones = [p for p in problems if is_text_problem(p)] if kind != "text" else \
                [p if is_text_problem(p) else f"Text changes: {p}" for p in problems]
            if text_ones:
                problems = [] if kind == "text" else [p for p in problems if p not in text_ones]
                if s.text_warnings == "hide":
                    self.hidden_warnings = (list(self.hidden_warnings) + text_ones)[-200:]
                    self.status_lbl.setText(f"{len(text_ones)} text change warning(s) hidden")
                if not problems:
                    return
        if (kind == "download" and s.hide_download_warnings) or (kind == "launch" and s.hide_launch_warnings):
            self.hidden_warnings = (list(self.hidden_warnings) + [f"{title}: {p}" for p in problems])[-200:]
            self.status_lbl.setText(f"{len(problems)} warning(s) hidden - Settings → Warnings shows them")
            return
        QMessageBox.warning(self, title, "\n".join(problems[:25]))

    def confirm(self, title: str, text: str, danger: bool = False) -> bool:
        icon = QMessageBox.Warning if danger else QMessageBox.Question
        box = QMessageBox(icon, title, text, QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No if danger else QMessageBox.Yes)
        box.exec()
        return box.clickedButton() == box.button(QMessageBox.Yes)

    # ================================================================== #
    # shared actions
    # ================================================================== #
    def _first_run(self) -> None:
        if not self.core.game_root():
            QMessageBox.information(self, f"Find {games.active().short}", f"I couldn't find {games.active().name} automatically.\n"
                                                      "Please choose its folder in Settings.")
            self.navigate("settings")

    def ensure_game(self) -> bool:
        if self.core.game_root():
            return True
        QMessageBox.warning(self, "Game folder", f"Set your {games.active().name} folder in Settings first.")
        self.navigate("settings")
        return False

    def play(self, instance_id: str) -> None:
        if not self.ensure_game():
            return
        if self._mutating:
            QMessageBox.information(self, "Busy", "Another install or update is still running. Please wait.")
            return
        boot = self.boot_animation(instance_id)

        def work():
            problems = self.core.instances.play(instance_id)
            linked = sum(len(i.deployed_names) for i in self.core.instances.content(instance_id))
            return problems, linked

        def done(res):
            problems, linked = res
            if boot is not None:
                boot.log(f"{linked} files linked into {games.active().mods_label}")
                if problems:
                    boot.log(f"{len(problems)} warning(s)")
                boot.log("launching via steam")
                boot.finish(True)
            self.toast(f"Launching {games.active().short} through Steam…")
            self.show_problems(problems, "Warnings while launching", kind="launch")

        if boot is not None:
            boot.log("applying instance")
        self._boot = boot  # if the work fails, the overlay is taken down before the error shows
        self.mutate(work, done, status=f"Getting {games.active().mods_label} ready…")

    def boot_animation(self, instance_id: Optional[str] = None, preview: bool = False):
        s = self.core.settings
        if not (s.boot_animation or preview):
            return None
        from .boot import BootOverlay

        try:
            inst = self.core.instances.get(instance_id) if instance_id else None
        except BluestarError:
            inst = None
        boot = BootOverlay(self, inst.name if inst else "preview", inst.enabled_count if inst else 0,
                           s.boot_color, s.boot_speed, tips=s.boot_tips)
        if preview:
            boot.log("preview - nothing is launched")
            QTimer.singleShot(1200, lambda: boot.finish(True))
        return boot

    def play_applied(self) -> None:
        aid = self.core.instances.applied_id
        if aid:
            self.play(aid)
        else:
            launcher.launch_game(self.core.settings.launch_args)
            self.toast(f"Launching {games.active().short} without mods…")

    def apply_instance(self, instance_id: str) -> None:
        if not self.ensure_game():
            return
        self.mutate(lambda: self.core.instances.apply(instance_id),
                    lambda problems: (self.toast(f"{games.active().mods_label} now matches this instance."),
                                      self.show_problems(problems, kind="launch")),
                    status="Applying instance…")

    def new_instance(self) -> None:
        from .dialogs import EditInstanceDialog

        dlg = EditInstanceDialog(self, "New instance", "", [], ok_text="Create")
        if dlg.exec() and dlg.result_value:
            name, groups = dlg.result_value
            inst = self.core.instances.create(name, groups)
            self.navigate("instance", instance_id=inst.id)

    def closeEvent(self, e) -> None:
        if self._mutating and not self.confirm(
                "Quit?", "An install or update is still running. Quitting now may leave it half-done. Quit anyway?",
                danger=True):
            e.ignore()
            return
        self._unlisten()
        super().closeEvent(e)


def app_icon_path():
    """The app's icon (bluestar/ui/assets/app_icon.png; the .ico next to it is used for the built .exe)."""
    from pathlib import Path

    return Path(__file__).resolve().parent / "assets" / "app_icon.png"


def main() -> None:
    from . import fonts

    if sys.platform == "win32":  # own taskbar entry + icon when run from source (not "python.exe")
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Bluestar.BluestarManager2")
        except Exception:  # noqa: BLE001
            pass

    fonts.prepare_env()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    try:                       # YouTube embeds on mod pages: QtWebEngine must load before the QApplication
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except Exception:  # noqa: BLE001 - not installed: videos open in the browser instead
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    fonts.load()
    app.setApplicationName(app_title())
    if app_icon_path().exists():
        app.setWindowIcon(QIcon(str(app_icon_path())))
    app.setDesktopFileName("io.github.bluestar.BluestarManager2")  # Wayland: match the .desktop file's icon
    try:
        win = MainWindow()
    except BluestarError as e:
        QMessageBox.critical(None, app_title(), str(e))
        return
    win.show()
    app.exec()
