"""Animation gallery: every feel and effect running live, with Replay and "Use this".

Feels are Motion springs (physics.py); effects are the Magic UI ports in magic.py; loading animations, the
liquid progress bubble, the liquid-glass and CRT backgrounds and the CRT page reveal are the CodePen
rewrites in loaders.py, backdrop.py and transitions.py.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QListWidget, QRadioButton, QSlider, QStackedWidget, QVBoxLayout, QWidget

from .. import loaders, magic, motion, notify, transitions
from ..backdrop import BackdropPreview
from ..app import Page
from ..controls import Button, Card, Choice, IconLabel, PlayButton, ResponsiveGrid, Scroll, hbox, label
from ..look import look
from ..motionlab import FeelPreview
from ..physics import FEELS


class MotionLabPage(Page):
    title = "Animation gallery"
    nav = "settings"

    def __init__(self, app, **kw):
        super().__init__(app, **kw)
        self.scroll = Scroll(spacing=8)
        self.lay.addWidget(self.scroll)
        L = self.scroll.lay
        back = Button("Back to settings", kind="ghost", icon="arrow_back")
        back.clicked.connect(lambda: app.navigate("settings"))
        L.addLayout(hbox(label("Try each one, then press “Use this” to switch the app to it. "
                               "Reduce motion (Settings → Appearance) turns everything off.", "muted"), None, back))
        self.replays: list = []

        # ---- feels ---------------------------------------------------------- #
        self._heading(L, "speed", "Feel - how things move (Motion springs)")
        grid = ResponsiveGrid(min_col=330, max_cols=3)
        cards = []
        for key, (desc, spring) in FEELS.items():
            if key == "custom":
                continue
            prev = FeelPreview(spring=spring, height=110)
            cards.append(self._demo(desc, prev, prev.replay, lambda k=key: self.use(feel=k)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- entrances ------------------------------------------------------ #
        self._heading(L, "auto_awesome", "How cards and rows appear")
        grid = ResponsiveGrid(min_col=260, max_cols=5)
        cards = []
        for name, style in magic.ENTRANCES.items():
            stage = QWidget()
            sl = QVBoxLayout(stage)
            sl.setContentsMargins(0, 0, 0, 0)
            rows = []
            for i in range(3):
                row = Card(padding=8, vertical=False)
                row.lay.addWidget(label(f"Mod {i + 1}"))
                sl.addWidget(row)
                rows.append(row)

            def play(rows=rows, style=style):
                for i, r in enumerate(rows):
                    magic.entrance(r, style, delay=i * max(30, magic.fx.stagger))

            cards.append(self._demo(name, stage, play, lambda s=style: self.use(entrance=s)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- loading animations (CodePen: ash1198, jkantner, Margarita-the-solid, junebug12851) -------- #
        self._heading(L, "progress_activity", "Loading animations")
        s = self.core.settings
        speed_key = next((k for k, v in loaders.SPEEDS.items() if v == s.loader_speed), "Normal")
        size_key = next((k for k, v in loaders.SIZES.items() if v == s.loader_size), "Normal")
        self.l_speed = Choice(self, list(loaders.SPEEDS), speed_key, width=150)
        self.l_size = Choice(self, list(loaders.SIZES), size_key, width=110)
        keep = Button("Use this speed and size", kind="neutral", icon="check", height=30)
        keep.clicked.connect(lambda *_a: self.use(loader_speed=loaders.SPEEDS.get(self.l_speed.value(), 1.0),
                                                  loader_size=loaders.SIZES.get(self.l_size.value(), 1.0)))
        L.addLayout(hbox(label("Shown while Discover loads and, if you like, in the status bar. Speed", "muted"),
                         self.l_speed, label("Size", "muted"), self.l_size, None, keep))
        grid = ResponsiveGrid(min_col=190, max_cols=5)
        cards = []
        self.loader_demos = []
        for name, key in loaders.LOADERS.items():
            demo = loaders.Loader(style=key, size=40)
            self.loader_demos.append(demo)
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, look().px(6), 0, look().px(6))
            bl.addWidget(demo, 0, Qt.AlignCenter)
            box.setMinimumHeight(look().px(72))
            cards.append(self._demo(name, box, None,
                                    lambda k=key: self.use(loader_style=k, status_loader=True)))
        grid.set_widgets(cards)
        L.addWidget(grid)
        self.l_speed.changed.connect(lambda _t: self._loader_preview())
        self.l_size.changed.connect(lambda _t: self._loader_preview())
        self._loader_preview()

        # ---- progress, backgrounds, page reveal ------------------------------------------------------- #
        self._heading(L, "wallpaper", "Progress bubble, liquid glass and CRT")
        grid = ResponsiveGrid(min_col=260, max_cols=4)
        cards = []
        gauge = loaders.LiquidGauge(size=110)
        self._gauge_steps = iter(())

        def fill(gauge=gauge):
            nxt = next(self._gauge_steps, None)
            if nxt is None:
                self._gauge_steps = iter((12, 38, 64, 87, 100, 0))
                nxt = next(self._gauge_steps)
            gauge.set_value(nxt)

        cards.append(self._demo("Liquid progress bubble (saving options)", self._centered(gauge), fill,
                                lambda: self.use(progress_style="bubble")))
        for name, key in loaders.PROGRESS.items():
            if key in ("ring", "bubble"):
                continue
            prog = loaders.StyledProgress(size=96, style=key)

            def fill_it(prog=prog):
                prog.set_value(0 if prog.value >= 100 else min(100, prog.value + 34))

            cards.append(self._demo(f"Progress: {name}", self._centered(prog), fill_it,
                                    lambda k=key: self.use(progress_style=k)))
        for name, key in loaders.CHECKS.items():
            if key == "circle":
                continue
            chk = loaders.StyledCheck(size=84, style=key)
            cards.append(self._demo(f"Saved check: {name}", self._centered(chk), chk.play,
                                    lambda k=key: self.use(check_style=k)))
        cards.append(self._demo("Liquid glass background", BackdropPreview("glass"), None,
                                lambda: self.use(backdrop="glass")))
        cards.append(self._demo("CRT terminal background", BackdropPreview("crt"), None,
                                lambda: self.use(backdrop="crt")))
        crt = BackdropPreview("crt")
        cards.append(self._demo("CRT scanlines over the whole window", crt, None,
                                lambda: self.use(crt_overlay=not self.core.settings.crt_overlay)))
        stage = QStackedWidget()
        stage.setMinimumHeight(look().px(110))
        for i, text in enumerate(("<b>HEROS v 1.0.0</b><br>(c) 591 Industries<br>- Server 591 -",
                                  "<b>Loadout ready</b><br>12 mods · 3 sounds<br>Press Play")):
            page = Card(padding=12)
            page.lay.addWidget(label(text))
            stage.addWidget(page)

        def reveal(stage=stage):
            tr = transitions.PageTransition(stage, "reveal")
            tr.begin(stage.currentWidget())
            stage.setCurrentIndex(1 - int(stage.currentIndex()))
            tr.end(stage.currentWidget())

        cards.append(self._demo("CRT reveal (pages and tabs)", stage, reveal,
                                lambda: self.use(page_transition="reveal")))
        cards.append(self._demo("Sine wave background (rgbjoy)", BackdropPreview("sine"), None,
                                lambda: self.use(backdrop="sine")))
        cards.append(self._demo("Achievement rings background (djekl)", BackdropPreview("achievement"), None,
                                lambda: self.use(backdrop="achievement")))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- notifications (internette, djekl) ------------------------------------------------------- #
        self._heading(L, "celebration", "Notifications")
        L.addWidget(label("Colour, icon or picture, how long they stay and where: Settings → Notifications.",
                          "muted"))
        st = self.core.settings
        self.n_ease = Choice(self, list(notify.EASES),
                             next((k for k, v in notify.EASES.items() if v == st.notify_ease), "Smooth"), width=260)
        self.n_speed = Choice(self, list(notify.SPEEDS),
                              next((k for k, v in notify.SPEEDS.items() if v == st.notify_speed), "Normal"), width=150)

        def preview_tween():                     # try it straight away; "Use this tween" keeps it
            notify.config.ease = notify.EASES.get(self.n_ease.value(), "smooth")
            notify.config.speed = notify.SPEEDS.get(self.n_speed.value(), 1.0)
            for fn in getattr(self, "notify_replays", []):
                fn()

        self.n_ease.changed.connect(lambda _t: preview_tween())
        self.n_speed.changed.connect(lambda _t: preview_tween())
        keep = Button("Use this tween", kind="neutral", icon="check", height=30)
        keep.clicked.connect(lambda *_a: self.use(notify_ease=notify.EASES.get(self.n_ease.value(), "smooth"),
                                                  notify_speed=notify.SPEEDS.get(self.n_speed.value(), 1.0)))
        L.addLayout(hbox(label("Tween"), self.n_ease, label("Speed"), self.n_speed, None, keep))
        self.notify_replays = []
        grid = ResponsiveGrid(min_col=380, max_cols=3)
        cards = []
        for name, key in notify.STYLES.items():
            stage = QWidget()
            stage.setMinimumHeight(look().px(130))
            stage.setObjectName("card")
            if key == "toast":
                def play(stage=stage):
                    self.app.toast("12 mods installed - ready to play")
            else:
                def play(stage=stage, key=key):
                    for old in stage.findChildren(notify.Popup):
                        old.close_now()
                    notify.demo(stage, key)

                self.notify_replays.append(play)
            cards.append(self._demo(name, stage, play, lambda k=key: self.use(notify_style=k)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- clicks --------------------------------------------------------- #
        self._heading(L, "touch_app", "Click effects - click the buttons")
        grid = ResponsiveGrid(min_col=220, max_cols=4)
        cards = []
        for name, style in magic.CLICKS.items():
            b = Button("Click me", kind="brand", icon="bolt", height=44)
            b._click_style = style
            cards.append(self._demo(name, b, None, lambda s=style: self.use(click_effect=s)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- hovers --------------------------------------------------------- #
        self._heading(L, "gesture", "Hovering a card - move the mouse over them")
        grid = ResponsiveGrid(min_col=260, max_cols=3)
        cards = []
        for name, style in magic.HOVERS.items():
            demo = Card(padding=18)
            demo.lay.addWidget(label("<b>Magic card</b><br>The light follows your cursor on a spring."))
            demo.setMinimumHeight(look().px(110))
            demo._spotlight = magic.Spotlight(demo, style)
            cards.append(self._demo(name, demo, None, lambda s=style: self.use(card_hover=s)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- text ----------------------------------------------------------- #
        self._heading(L, "title", "Page titles and text")
        grid = ResponsiveGrid(min_col=260, max_cols=4)
        cards = []
        for name, style in magic.TITLES.items():
            lbl = label("Animation gallery", "h2")

            def play(lbl=lbl, style=style):
                old, magic.fx.title = magic.fx.title, style
                try:
                    magic.title(lbl, "Animation gallery")
                finally:
                    magic.fx.title = old

            cards.append(self._demo(name, lbl, play, lambda s=style: self.use(title_effect=s)))
        rot = magic.WordRotate(["Word rotate", "Swaps words", "every 2.5 s"], "h2")
        cards.append(self._demo("Word rotate (home greeting)", rot, rot.next, None))
        num = label("0", "h1")
        self._num = 0

        def tick(num=num):
            self._num = 0 if self._num else 12_480
            magic.ticker(num, self._num)

        cards.append(self._demo("Number ticker", num, tick, lambda: self.use(number_ticker=True)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- backgrounds ---------------------------------------------------- #
        self._heading(L, "wallpaper", "Home banner backgrounds")
        grid = ResponsiveGrid(min_col=260, max_cols=3)
        cards = []
        for name, style in magic.BACKGROUNDS.items():
            box = QWidget()
            box.setMinimumHeight(look().px(110))
            box.setObjectName("card")
            magic.Ambient(box, style, radius=look().px(10))
            cards.append(self._demo(name, box, None, lambda s=style: self.use(banner_bg=s)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- buttons & highlights ------------------------------------------ #
        self._heading(L, "blur_on", "Buttons and highlights")
        grid = ResponsiveGrid(min_col=280, max_cols=3)
        cards = []
        beam_card = Card(padding=18)
        beam_card.lay.addWidget(label("<b>Applied loadout</b><br>Border beam marks it."))
        bb = magic.BorderBeam(beam_card, duration=4)
        bb.shimmer = False
        cards.append(self._demo("Border beam", beam_card, None,
                                lambda: self.use(border_beam=True, beam_shimmer=False)))
        sh_card = Card(padding=18)
        sh_card.lay.addWidget(label("<b>Applied loadout</b><br>Beam, with a glint lapping it and a sheen inside."))
        magic.BorderBeam(sh_card, duration=4).shimmer = True
        cards.append(self._demo("Border beam + shimmer", sh_card, None,
                                lambda: self.use(border_beam=True, beam_shimmer=True)))
        for name, key in magic.SHIMMER_STYLES.items():
            play = PlayButton("Play")
            play.shimmer.style_override = key
            cards.append(self._demo(f"Shimmer: {name} - hover it", play, None,
                                    lambda k=key: self.use(shimmer=True, shimmer_style=k)))
        pulse = PlayButton("Play")
        cards.append(self._demo("Pulsating button", pulse, lambda: motion.pulse(pulse, 2),
                                lambda: self.use(pulse_play=True)))
        grid.set_widgets(cards)
        L.addWidget(grid)

        # ---- configure dialog ---------------------------------------------- #
        self._heading(L, "tune", "Configure dialog and saving options")
        grid = ResponsiveGrid(min_col=300, max_cols=3)
        cards = []
        lst = QListWidget()
        for g in ("Character", "Voice", "Menu music", "Extras"):
            lst.addItem(g)
        lst.setStyleSheet("QListWidget::item:selected { background: transparent; }")
        lst.setMinimumHeight(look().px(150))
        magic.SlideIndicator(lst)
        lst.setCurrentRow(0)

        def hop(lst=lst):
            lst.setCurrentRow((int(lst.currentRow()) + 1) % (int(lst.count()) or 1))

        cards.append(self._demo("Sliding highlight (click a group)", lst, hop, lambda: self.use(config_anim=True)))
        ring = magic.CircularProgress(size=96)

        def fill(ring=ring):
            ring.set_value(0 if ring.value >= 100 else min(100, ring.value + 35))

        cards.append(self._demo("Progress ring", ring, fill, lambda: self.use(progress_style="ring")))
        check = magic.CheckMark(size=72)
        cards.append(self._demo("Saved check", check, check.play, lambda: self.use(check_style="circle")))
        beam = magic.Beam()
        beam_box = QWidget()
        bl = QVBoxLayout(beam_box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(beam)
        st = self.core.settings
        self.beam_col = Choice(self, list(magic.BEAM_COLORS),
                               next((k for k, v in magic.BEAM_COLORS.items() if v == st.beam_colors),
                                    next(iter(magic.BEAM_COLORS))), width=240)
        self.beam_col.changed.connect(lambda _t: setattr(magic.fx, "beam_colors",
                                                         magic.BEAM_COLORS.get(self.beam_col.value(), "magic")))
        bl.addLayout(hbox(label("Colours", "muted"), self.beam_col, None))
        cards.append(self._demo("Animated beam + shimmer (mod → game)", beam_box, None,
                                lambda: self.use(beam_colors=magic.BEAM_COLORS.get(self.beam_col.value(), "magic"),
                                                 beam_shimmer=True)))
        # options glowing under the mouse, with the three knobs live
        glow_box = QWidget()
        gl = QVBoxLayout(glow_box)
        gl.setContentsMargins(look().px(12), look().px(6), look().px(12), 0)
        glows = []
        for text in ("Classic outfit", "Racing suit", "Holiday colours"):
            rb = QRadioButton(text)
            gl.addWidget(rb)
            glows.append(rb)
        self.glow_sliders = {}
        for key, title, lo, hi, val, scale in (("glow_intensity", "Intensity", 10, 100, st.glow_intensity, 100),
                                               ("glow_blur", "Blur", 2, 30, st.glow_blur, 1),
                                               ("glow_range", "Range", 0, 24, st.glow_range, 1)):
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(int(round(float(val) * scale)))
            self.glow_sliders[key] = (sl, scale)
            gl.addLayout(hbox(label(title, "muted"), sl))

        def glow_vals():
            return {k: sl.value() / sc for k, (sl, sc) in self.glow_sliders.items()}

        def apply_glow(*_a):
            v = glow_vals()
            for g in self.glow_demo:
                g.set_params(v["glow_intensity"], v["glow_blur"], v["glow_range"])

        for sl, _sc in self.glow_sliders.values():
            sl.valueChanged.connect(apply_glow)
        QTimer.singleShot(0, lambda: setattr(self, "glow_demo", [magic.HoverGlow(rb, *glow_vals().values())
                                                                 for rb in glows]))
        self.glow_demo = []
        cards.append(self._demo("Options glow on hover (move the mouse over them)", glow_box, None,
                                lambda: self.use(hover_glow=True, **glow_vals())))
        save = Button("Show the saving overlay", kind="brand", icon="save")
        save.clicked.connect(lambda *_a: self.demo_save())
        cards.append(self._demo("While options are applied", save, None, lambda: self.use(config_anim=True)))
        grid.set_widgets(cards)
        L.addWidget(grid)
        L.addStretch(1)

        QTimer.singleShot(250, self.replay_all)

    # ------------------------------------------------------------------------ #
    def _heading(self, L, icon: str, text: str) -> None:
        L.addSpacing(look().px(6))
        L.addWidget(IconLabel(icon, text, "h2", color="brand", size=22))

    def _demo(self, title: str, widget: QWidget, replay=None, use=None) -> Card:
        card = Card(padding=12)
        card.lay.addWidget(label(f"<b>{title}</b>"))
        card.lay.addWidget(widget, 1)
        row = []
        if replay is not None:
            b = Button("Replay", kind="ghost", icon="replay", height=30)
            b.clicked.connect(lambda *_a, fn=replay: fn())
            row.append(b)
            self.replays.append(replay)
        row.append(None)
        if use is not None:
            u = Button("Use this", kind="neutral", icon="check", height=30)
            u.clicked.connect(lambda *_a, fn=use: fn())
            row.append(u)
        card.lay.addLayout(hbox(*row))
        return card

    def _centered(self, widget: QWidget) -> QWidget:
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(widget, 0, Qt.AlignCenter)
        return box

    def _loader_preview(self) -> None:
        """Speed and size choices preview on the demos straight away (saved with the button)."""
        loaders.config.speed = loaders.SPEEDS.get(self.l_speed.value(), 1.0)
        k = loaders.SIZES.get(self.l_size.value(), 1.0)
        for demo in self.loader_demos:
            try:
                demo._size = 40 * k
                demo.restyle(look())
            except RuntimeError:
                pass

    def replay_all(self) -> None:
        for fn in self.replays:
            try:
                fn()
            except RuntimeError:
                pass

    def use(self, **values) -> None:
        s = self.core.settings
        for k, v in values.items():
            setattr(s, k, v)
        self.core.save_settings()
        if "backdrop" in values:
            self.app.apply_theme_settings()
        if "page_transition" in values or "tab_style" in values:
            self.app.apply_transition_settings()
        self.app.apply_effect_settings()
        self.app.toast("Switched - " + ", ".join(k.replace("_", " ") for k in values))

    def demo_save(self) -> None:
        ov = magic.SaveOverlay(self.app, "Applying options for Demo mod…")
        QTimer.singleShot(1400, lambda: ov.finish(True, "Options saved for Demo mod"))
