"""Motion springs (physics.py) and the Magic UI effects (magic.py): maths, settings, and every effect drawn."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REAL_QT = ("PySide6" in sys.modules and sys.modules["PySide6"].__spec__ is not None) or \
    ("PySide6" not in sys.modules and importlib.util.find_spec("PySide6") is not None)
if not REAL_QT and "PySide6" not in sys.modules:
    import fake_qt

    fake_qt.install()

from bluestar import games  # noqa: E402
from bluestar.ui import magic, motion  # noqa: E402
from bluestar.ui.look import Look, set_look  # noqa: E402
from bluestar.ui.physics import FEELS, Feel, Spring, bounce_to_damping_ratio, feel  # noqa: E402

_app = None


def setUpModule():
    """Real Qt needs a QApplication before any widget; run it off-screen so nothing pops up."""
    global _app
    if REAL_QT:
        import qt_env

        _app = qt_env.start("test_magic")


def tearDownModule():
    if REAL_QT:
        import qt_env

        qt_env.cleanup()


def _drive(owner, ms, step, ease=motion.linear, done=None, delay=0, loops=1):
    for i in range(0, 11):
        step(ease(i / 10))
    if done:
        done()
    return mock.MagicMock()


class SpringTests(unittest.TestCase):
    def test_motion_default_matches_motion(self):
        sp = Spring()                               # stiffness 100, damping 10, mass 1 (underdamped)
        self.assertAlmostEqual(sp.damping_ratio, 0.5, places=6)
        got = [round(sp.position(t), 3) for t in (0.0, 0.1, 0.3, 1.0, 2.0)]
        self.assertEqual(got[0], 0.0)
        self.assertGreater(max(sp.position(i / 100) for i in range(200)), 1.1)   # it overshoots
        self.assertAlmostEqual(sp.position(sp.settle_time()), 1.0, delta=0.01)

    def test_regimes_and_settle(self):
        crit = Spring(100, 20, 1)                   # ratio exactly 1
        over = Spring(100, 60, 1)
        for sp in (crit, over):
            self.assertLessEqual(sp.overshoot(), 0.001)
            self.assertAlmostEqual(sp.position(sp.settle_time()), 1.0, delta=0.01)
        self.assertLess(Spring(500, 30).settle_time(), Spring(120, 14).settle_time())

    def test_visual_and_bounce(self):
        self.assertAlmostEqual(bounce_to_damping_ratio(0.0), 1.0)
        self.assertAlmostEqual(bounce_to_damping_ratio(0.45), 0.55)
        sp = Spring.from_visual(0.4, 0.45)
        self.assertGreater(sp.overshoot(), 0.05)
        self.assertLess(Spring.from_visual(0.3, 0.0).overshoot(), 0.01)

    def test_curve_ends_at_one(self):
        for key, (_desc, sp) in FEELS.items():
            ease, ms = sp.curve()
            self.assertEqual(ease(0.0), 0.0, key)
            self.assertAlmostEqual(ease(1.0), 1.0, places=2, msg=key)
            self.assertGreater(ms, 0)

    def test_feel(self):
        f = Feel()
        f.set("bogus")
        self.assertEqual(f.name, "smooth")
        f.set("custom", 300, 5, 2)
        self.assertEqual((f.spring.stiffness, f.spring.damping, f.spring.mass), (300.0, 5.0, 2.0))
        self.assertGreater(f.spring.overshoot(), 0.3)
        ease, ms = f.curve(200)
        self.assertLessEqual(ms, 200)
        f.set("instant")
        self.assertTrue(f.instant)


class FontTests(unittest.TestCase):
    def test_bundled_fonts(self):
        from bluestar.ui import fonts

        names = {p.name for p in fonts.font_dir().glob("*.ttf")}
        for f in ("Inter-Regular.ttf", "Inter-Bold.ttf", "JetBrainsMono-Regular.ttf", "Rubik-Regular.ttf",
                  "Nunito-Bold.ttf", "SpaceGrotesk-Regular.ttf", "Orbitron-Bold.ttf"):
            self.assertIn(f, names)
        for mode in fonts.CHOICES.values():
            fonts.set_mode(mode)
            fam = fonts.ui_families()
            self.assertIn("Inter", fam)
            if mode not in ("bundled", "system", "custom"):
                self.assertEqual(fam[0], mode)
        fonts.set_mode("custom", "Comic Neue")              # your own font: first, with Inter behind it
        self.assertEqual(fonts.ui_families()[:2], ["Comic Neue", "Inter"])
        fonts.set_mode("custom")                            # nothing picked: back to the bundled font
        self.assertEqual(fonts.ui_families()[0], "Inter")
        from bluestar.ui.fontpicker import filter_families

        self.assertEqual(filter_families(["Comic Neue", "Arial", "Arial Black"], "arial bl"), ["Arial Black"])
        self.assertEqual(len(filter_families(["A", "B"], "")), 2)
        fonts.set_mode("system")
        self.assertEqual(fonts.ui_families()[0], "Segoe UI")
        fonts.set_mode("nonsense")
        self.assertEqual(fonts.ui_families()[0], "Inter")
        if REAL_QT:
            loaded = fonts.load()
            for fam in ("Inter", "JetBrains Mono", "Rubik", "Nunito", "Space Grotesk", "Orbitron"):
                self.assertIn(fam, loaded)


class IconTests(unittest.TestCase):
    def test_icon_sets_cover_every_name(self):
        from bluestar.ui import icons

        names = {p.name.replace("_fill1_24px.svg", "").replace("_24px.svg", "")
                 for p in icons.ICON_DIR.glob("*.svg")}
        try:
            for key in icons.SETS.values():
                icons.set_icon_set(key)
                for n in names:
                    p = icons.icon_path(n)
                    self.assertTrue(p.is_file(), (key, n))
                    if key != "material":
                        self.assertEqual(p.parent.name, key, (key, n))   # nothing falls back to Material
                    self.assertNotIn("currentColor", p.read_text(encoding="utf-8"))
                if key in ("tabler", "phosphor"):
                    self.assertTrue(icons.icon_path("favorite", True).name.endswith("_fill.svg"))
        finally:
            icons.set_icon_set("material")
        icons.set_icon_set("bogus")
        self.assertEqual(icons.icon_set(), "material")

    def test_icon_animations(self):
        from bluestar.ui import iconfx

        self.assertEqual(iconfx.kind_of("settings"), "spin")
        self.assertEqual(iconfx.kind_of("download"), "drop")
        self.assertEqual(iconfx.kind_of("delete"), "wiggle")
        self.assertEqual(iconfx.kind_of("something_new"), "pop")
        for kind in set(iconfx.KINDS) | {"pop"}:
            self.assertEqual(iconfx.transform(kind, 0.0, 24), (0.0, 0.0, 0.0, 1.0, 1.0))
            self.assertEqual(iconfx.transform(kind, 1.0, 24), (0.0, 0.0, 0.0, 1.0, 1.0))
            mid = iconfx.transform(kind, 0.4, 24)
            self.assertNotEqual(mid, (0.0, 0.0, 0.0, 1.0, 1.0), kind)          # it moves in between
            end = iconfx.transform(kind, 0.999, 24)
            self.assertLess(abs(end[0]) + abs(end[1]) + abs(end[3] - 1) + abs(end[4] - 1), 0.2, kind)
        iconfx.configure("pop")
        self.assertEqual(iconfx.kind_of("settings"), "pop")
        iconfx.configure("none")
        from PySide6.QtWidgets import QPushButton

        class Btn(QPushButton):
            _icon_t0 = None
            _icon_timer = None
            icon_name = "settings"

        b = Btn()
        iconfx.play(b)                       # off: nothing starts
        self.assertEqual(iconfx.progress(b), 1.0)
        iconfx.configure("semantic")
        motion.set_reduce_motion(False)
        iconfx.play(b)
        self.assertLess(iconfx.progress(b), 1.0)

    def test_nav_options_and_text_morph(self):
        from PySide6.QtGui import QColor, QPainter, QPixmap
        from PySide6.QtCore import QRect

        from bluestar.ui import controls

        controls.configure_nav(hover=False, indicator="bogus", menu_anim="spin", text_morph=True)
        self.assertEqual((controls.nav_style.hover, controls.nav_style.indicator, controls.nav_style.menu_anim),
                         (False, "bar", "spin"))
        set_look(Look("dark", 1.0, False, accent=games.active().accent))
        btn = controls.MenuNavButton("Collapse")
        btn.resize(190, 42)
        with mock.patch.object(motion, "tween", _drive), mock.patch.object(motion, "feel_tween",
                                                                           lambda o, step, done=None, **k: (
                                                                               step(1.0), done and done())):
            btn.set_label("Expand")
            btn.set_open(False)
        self.assertEqual((btn.label, btn.morph, btn.spin), ("Expand", 0.0, 0.0))
        for style in controls.MENU_ANIMS.values():
            controls.configure_nav(menu_anim=style)
            btn.text_t, btn.text_from = 0.5, "Collapse"
            if REAL_QT:
                btn.grab()                                    # glyph + morphing text, every style
        if REAL_QT:
            pix = QPixmap(200, 40)
            p = QPainter(pix)
            controls._paint_text_morph(p, QRect(0, 0, 200, 40), "Collapse", "Expand", 0.5, QColor("white"))
            p.end()
        nb = controls.NavButton("home", "Home")
        for ind in controls.NAV_INDICATORS.values():
            controls.configure_nav(indicator=ind)
            nb.set_active(True)
            if REAL_QT:
                nb.resize(190, 42)
                nb.grab()
        controls.configure_nav()


class ScrollingTests(unittest.TestCase):
    def test_smooth_scroll_glides_to_the_target(self):
        from PySide6.QtWidgets import QScrollArea

        area = QScrollArea()
        if REAL_QT:
            self.assertIs(motion.smooth_scroll(area), motion.smooth_scroll(area))   # installed once
        sm = motion.SmoothScroll(area)

        class Bar:
            v = 0

            def value(self):
                return self.v

            def setValue(self, v):
                self.v = v

            def minimum(self):
                return 0

            def maximum(self):
                return 1000

        sm.bar = Bar()
        sm.target = 330.0
        sm._last = 0.0
        seen = []
        with mock.patch("time.monotonic", side_effect=[i / 60 for i in range(1, 400)]):
            for _ in range(300):
                sm._tick()
                seen.append(sm.bar.v)
                if sm.target is None:
                    break
        self.assertEqual(seen[-1], 330)                         # lands exactly
        self.assertTrue(all(b >= a for a, b in zip(seen, seen[1:])))   # never jumps back
        self.assertGreater(len(seen), 5)                        # glides over several frames
        motion.set_smooth_scroll(False)
        motion.set_smooth_scroll(True)

    def test_list_highlight_stays_on_its_row_while_scrolling(self):
        from PySide6.QtWidgets import QListWidget

        lst = QListWidget()
        for i in range(60):
            lst.addItem(f"Group {i}")
        lst.resize(200, 160)
        ind = magic.SlideIndicator(lst)
        lst.setCurrentRow(3)
        ind.go(3, jump=True)
        if not REAL_QT:
            return
        lst.show()
        _app.processEvents()
        ind.go(3, jump=True)
        before = ind.rect_now
        lst.verticalScrollBar().setValue(40)
        after = ind.rect_now
        self.assertAlmostEqual(before.y() - after.y(), 40, delta=1)   # moved with the list, not stuck

        def on_row(row):
            r = lst.visualItemRect(lst.item(row))
            return abs(ind.rect_now.center().y() - r.center().y()) <= 1

        # pick a row far down, scroll while it's moving, and when it lands it's exactly on that row
        with mock.patch.object(motion, "feel_tween", lambda o, step, done=None, **k: (step(0.5), None)[1]):
            lst.setCurrentRow(30)
        lst.verticalScrollBar().setValue(lst.verticalScrollBar().maximum())
        ind.prog = 1.0
        self.assertTrue(on_row(30))
        lst.verticalScrollBar().setValue(0)
        self.assertTrue(on_row(30))                                    # even scrolled away and back
        lst.hide()


class PrefetchTests(unittest.TestCase):
    def test_previews_load_with_the_page(self):
        from bluestar.api import gamebanana as gb
        from bluestar.ui import images

        png = b""
        if REAL_QT:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            from PySide6.QtGui import QColor, QImage

            img = QImage(2000, 1000, QImage.Format_ARGB32)
            img.fill(QColor("red"))
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            png = bytes(ba)

        def fetch(url):
            if url == "bad":
                raise gb.GameBananaError("404")
            return png

        with mock.patch.object(gb, "fetch_bytes", fetch):
            got = images.prefetch(["ok", "bad", "ok", ""])
        self.assertNotIn("bad", got)
        if REAL_QT:
            self.assertEqual(list(got), ["ok"])
            self.assertLessEqual(max(got["ok"].width(), got["ok"].height()), images.MAX_SIDE)   # shrunk
            cache = images.ImageCache(None)
            cache.prime(got)
            self.assertTrue(cache.has("ok"))
            seen = []
            cache.load("ok", seen.append)              # straight from the cache, no download
            self.assertEqual(len(seen), 1)
        self.assertEqual(images.prefetch([]), {})


class CollapsibleTests(unittest.TestCase):
    def test_fold_and_unfold(self):
        from PySide6.QtWidgets import QLabel

        from bluestar.ui import controls

        set_look(Look("dark", 1.0, False, accent=games.active().accent))
        seen = []
        body = QLabel("body")
        sec = controls.Collapsible(QLabel("Heading"), body, open_=True, on_change=seen.append)
        with mock.patch.object(motion, "tween", _drive), mock.patch.object(motion, "feel_tween",
                                                                           lambda o, step, done=None, **k: (
                                                                               step(1.0), done and done())):
            sec.toggle()
            self.assertEqual((sec.is_open, seen), (False, [False]))
            self.assertEqual(sec.chevron.angle, -90.0)
            sec.set_open(False)                 # no change, no callback
            sec.toggle()
            self.assertEqual((sec.is_open, seen, sec.chevron.angle), (True, [False, True], 0.0))
        if REAL_QT:
            self.assertEqual(body.maximumHeight(), 16777215)
            sec.chevron.grab()
        with mock.patch.object(motion, "tween", _drive):
            sec.head.clicked()                       # what a click on the heading calls
        self.assertFalse(sec.is_open)


class FrameRateTests(unittest.TestCase):
    def test_frame_timers_follow_the_frame_rate(self):
        from PySide6.QtWidgets import QWidget

        w = QWidget()
        t = motion.frame_timer(w)
        try:
            motion.set_fps(60)
            self.assertEqual(motion.frame_ms(), 17)
            if REAL_QT:
                self.assertEqual(t.interval(), 17)
            motion.set_fps(120)
            self.assertEqual(motion.frame_ms(), 8)
            if REAL_QT:
                self.assertEqual(t.interval(), 8)        # running timers change too
            motion.set_fps(0)
            self.assertEqual(motion.FPS, 60)             # nonsense -> the default
        finally:
            motion.set_fps(60)
        self.assertIn(60, motion.FPS_CHOICES.values())


class LayoutTests(unittest.TestCase):
    def setUp(self):
        set_look(Look("dark", 1.0, False, accent=games.active().accent))

    def test_fit_grid_pages_instead_of_growing(self):
        from PySide6.QtWidgets import QLabel

        from bluestar.ui import controls

        controls.configure_layout(fit=True, card_width=9999, card_height=5)
        self.assertEqual((controls.layout_opts.card_width, controls.layout_opts.card_height), (800, 70))
        controls.configure_layout()
        grid = controls.ResponsiveGrid(min_col=100, max_cols=4, fit=True)
        cards = []
        for i in range(10):
            c = QLabel(f"card {i}")
            c.setFixedSize(90, 50)
            cards.append(c)
        with mock.patch.object(motion, "cascade", lambda *a, **k: None):
            grid.set_widgets(cards)
            if not REAL_QT:
                return
            # room for exactly 4 columns x 2 rows, measured the way the grid measures (UI scale / DPI aware)
            from PySide6.QtWidgets import QWidget

            lk = controls.look()
            grid.restyle(lk)
            sp = max(0, grid.grid.spacing())
            host = QWidget()                       # like in the app: the grid sits inside a page
            grid.setParent(host)
            w, h = lk.px(100) * 4 + lk.px(100) // 2, 50 * 2 + sp + lk.px(34) + sp // 2
            host.resize(w, h)
            grid.setGeometry(0, 0, w, h)
            host.show()
            _app.processEvents()
            grid.setGeometry(0, 0, w, h)
            self.assertEqual(grid.height(), h)
            grid.reflow()
            shown = [c for c in cards if not c.isHidden()]
            self.assertEqual(len(shown), 8)
            self.assertTrue(grid.pager.isVisible())
            grid.turn(1)
            self.assertEqual([c for c in cards if not c.isHidden()], cards[8:])
            grid.turn(5)                                             # clamps to the last page
            self.assertEqual(grid.page, 1)
            self.assertLessEqual(grid.minimumSizeHint().height(), 50 + controls.look().px(34))
            host.hide()

    def test_new_page_is_laid_out_before_its_first_frame(self):
        from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

        from bluestar.ui import controls, transitions as tr

        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        host.resize(900, 500)
        page = QWidget()
        pl = QVBoxLayout(page)
        grid = controls.ResponsiveGrid(min_col=200, max_cols=4)
        with mock.patch.object(motion, "cascade", lambda *a, **k: None):
            grid.set_widgets([QLabel(str(i)) for i in range(8)])
        host.show()                             # like the app window (no event processing after this)
        pl.addWidget(grid)
        lay.addWidget(page)
        tr.settle(host, page)                   # what navigate() does, before anything is painted
        if REAL_QT:
            self.assertEqual(page.size(), host.size())
            self.assertGreater(grid._cols, 1)       # cards already in columns, not one column for a moment
        tr.settle(host, QWidget())              # a widget that isn't in the layout: harmless
        host.hide()

    def test_play_button_looks_and_controls(self):
        from bluestar.ui import controls

        for style in controls.PLAY_STYLES.values():
            for grad in ("accent", "Sunset", "custom"):
                controls.configure_play(style=style, gradient=grad, color1="#000000", color2="#ffffff",
                                        direction="diagonal", size="huge", width="extra")
                b = controls.PlayButton("Play")
                b.restyle(controls.look())
                if REAL_QT:
                    b.resize(200, 60)
                    b.grab()
        self.assertEqual(controls.gradient_colors("Ocean"), ("#2193b0", "#6dd5ed"))
        if REAL_QT:     # (the stand-in QColor can't parse colours)
            self.assertEqual(controls.gradient_colors("custom", "#010203", "nope"), ("#010203", "#ff3d6e"))
            self.assertEqual(controls._readable_on(("#ffffff", "#eeeeee")).name(), "#16181c")
        controls.configure_play()
        ch = controls.Choice(None, ["One", "Two"], "Two", width=150)
        ch._set_open(True)
        ch._set_open(False)
        el = controls.ElideLabel("A very long mod name that would widen the card", "title")
        el.setText("Another long name for the elided label")
        self.assertEqual(el.text_full(), "Another long name for the elided label")
        if REAL_QT:
            ch.grab()
            el.resize(80, 20)
            el.show()                    # a hidden widget only gets its resize event once shown
            _app.processEvents()
            self.assertTrue(el.text().endswith("…"), el.text())
            el.hide()


class EffectTests(unittest.TestCase):
    def setUp(self):
        set_look(Look("dark", 1.0, False, accent=games.active().accent))
        motion.set_reduce_motion(False)
        feel.set("smooth")
        p = mock.patch.object(motion, "tween", _drive)
        p.start()
        self.addCleanup(p.stop)

    def test_configure(self):
        magic.configure(entrance="pop", click="both", bogus=1)
        self.assertEqual((magic.fx.entrance, magic.fx.click), ("pop", "both"))
        self.assertFalse(hasattr(magic.fx, "bogus"))
        magic.configure(entrance="blurfade", click="ripple")

    def test_feel_tween(self):
        seen = []
        feel.set("bouncy")
        motion.feel_tween(None, seen.append, lambda: seen.append("done"))
        self.assertEqual(seen[-1], "done")
        self.assertAlmostEqual(seen[-2], 1.0, places=2)
        feel.set("instant")
        seen.clear()
        motion.feel_tween(None, seen.append)
        self.assertEqual(seen, [1.0])          # instant: jumps, no animation
        feel.set("smooth")

    def test_text_effects(self):
        from PySide6.QtWidgets import QLabel

        lbl = QLabel()
        motion.set_reduce_motion(True)
        magic.scramble(lbl, "Settings")
        self.assertEqual(lbl.text(), "Settings")
        magic.typing(lbl, "Home")
        self.assertEqual(lbl.text(), "Home")
        magic.ticker(lbl, 1234)
        self.assertEqual(lbl.text(), "1,234")
        motion.set_reduce_motion(False)
        magic.ticker(lbl, 50, lambda v: str(int(round(v))))
        self.assertEqual(lbl.text(), "50")            # the spring lands exactly on the value
        for style in magic.TITLES.values():
            magic.configure(title=style)
            magic.title(lbl, "Library")
        magic.configure(title="scramble")
        w = magic.WordRotate(["a", "b"], "h1")
        w.next()
        self.assertEqual(w.text(), "b")

    def test_effects_construct_and_paint(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtWidgets import QListWidget, QWidget

        host = QWidget()
        host.resize(420, 160)
        host.show()
        made = [magic.BorderBeam(host), magic.Shimmer(host), magic.Spotlight(host, "spotlight"),
                magic.Spotlight(host, "glow")]
        for style in magic.BACKGROUNDS.values():
            made.append(magic.Ambient(host, style, seed=1))
        made += [magic.CircularProgress(host), magic.Beam(host), magic.CheckMark(host)]
        made[2].point(QPointF(40, 40))
        made[2]._step()
        made[-3].set_value(60)
        made[-1].play()
        made[-2].finish()
        magic._Ripple(host, QPointF(10, 10))
        magic._Sparkles(host, QPointF(10, 10))
        for style in ("ripple", "sparkle", "both", "none"):
            magic.configure(click=style)
            magic.click(host, QPointF(5, 5))
        magic.configure(click="ripple")
        if REAL_QT:
            for w in made:
                w.resize(420, 160)
                w.grab()                               # runs every paintEvent for real
            self.assertGreater(made[-3].shown, 0)
        lst = QListWidget(host)
        for t in ("a", "b", "c"):
            lst.addItem(t)
        ind = magic.SlideIndicator(lst)
        lst.setCurrentRow(2)
        ind.go(1)
        if REAL_QT:
            ind.grab()

    def test_entrances(self):
        from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

        host = QWidget()
        lay = QVBoxLayout(host)
        rows = [QLabel(f"row {i}") for i in range(3)]
        for r in rows:
            lay.addWidget(r)
        host.resize(300, 200)
        host.show()
        for style in magic.ENTRANCES.values():
            for r in rows:
                magic.entrance(r, style)
        motion.cascade(rows)
        if REAL_QT:
            for _ in range(5):
                _app.processEvents()
            ov = magic._Entrance(rows[0], "blurfade", rows[0].grab(), 10)
            for p in (0.0, 0.5, 1.0, 1.1):
                ov.set_p(p)
                ov.grab()
        magic.pop(rows[1])

    def test_save_overlay(self):
        from PySide6.QtWidgets import QWidget

        win = QWidget()
        win.resize(600, 400)
        ov = magic.SaveOverlay(win, "Applying…")
        ov.finish(True, "Saved")
        ov2 = magic.SaveOverlay(win)
        ov2.finish(False)
        if REAL_QT:
            ov.grab()

    def test_reduce_motion_draws_nothing_moving(self):
        from PySide6.QtWidgets import QWidget

        motion.set_reduce_motion(True)
        host = QWidget()
        magic.entrance(host, "pop")          # no-op
        magic.click(host, None)              # no-op
        magic.pop(host)
        motion.set_reduce_motion(False)

    def test_feel_preview(self):
        from bluestar.ui.motionlab import FeelPreview

        prev = FeelPreview(spring=Spring(180, 12))
        prev.resize(400, 140)
        prev.replay()
        self.assertGreaterEqual(prev.progress_value(), 0.0)
        prev.set_spring(None)
        if REAL_QT:
            prev.grab()


if __name__ == "__main__":
    unittest.main()
