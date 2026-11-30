"""CodePen rewrites: loading animations, the device morph keyframes, the liquid bubble, the liquid-glass and
CRT backgrounds and the CRT page reveal."""
import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REAL_QT = ("PySide6" in sys.modules and sys.modules["PySide6"].__spec__ is not None) or \
    ("PySide6" not in sys.modules and importlib.util.find_spec("PySide6") is not None)
if not REAL_QT and "PySide6" not in sys.modules:
    import fake_qt

    fake_qt.install()

from bluestar import games  # noqa: E402
from bluestar.state.settings import Settings  # noqa: E402
from bluestar.ui import backdrop as bd, loaders, transitions as tr  # noqa: E402
from bluestar.ui.look import Look, set_look  # noqa: E402

_app = None


def setUpModule():
    global _app
    if REAL_QT:
        import qt_env

        _app = qt_env.start("test_loaders")
    set_look(Look("dark", 1.0, False, accent=games.active().accent))


def tearDownModule():
    if REAL_QT:
        import qt_env

        qt_env.cleanup()


class KeyframeTests(unittest.TestCase):
    def test_css_rules(self):
        frames = [(0, {"x": 0}, None), (50, {"x": 10}, "step-end"), (100, {"x": 20}, None)]
        self.assertAlmostEqual(loaders.keyframe_value(frames, "x", 0, 25), 5)        # linear
        self.assertEqual(loaders.keyframe_value(frames, "x", 0, 75), 10)             # held (steps end)
        self.assertEqual(loaders.keyframe_value(frames, "x", 0, 100), 20)
        frames = [(0, {"x": 0}, "step-start"), (100, {"x": 4}, None)]
        self.assertEqual(loaders.keyframe_value(frames, "x", 0, 1), 4)               # jumps (steps start)
        # a property missing from the end falls back to the element's own value, like CSS
        self.assertAlmostEqual(loaders.keyframe_value([(50, {"y": 2}, None)], "y", 6, 100), 6)

    def test_visibility_stays_on_through_a_change(self):
        frames = [(0, {"vis": 1}, "out"), (50, {"vis": 0}, None)]
        self.assertEqual(loaders.keyframe_value(frames, "vis", 0, 49), 1.0)
        self.assertEqual(loaders.keyframe_value(frames, "vis", 0, 50), 0)

    def test_device_morph_matches_the_pen(self):
        a0, a50 = loaders.device_state("a", 0), loaders.device_state("a", 50)
        self.assertEqual((a0["w"], a0["h"], a0["left"]), (4, 2.5, 0))                # monitor
        self.assertEqual((a50["w"], a50["h"], a50["left"]), (2, 3, 1))               # phone
        self.assertEqual(loaders.device_state("a", 75)["h"], 2)                     # tablet
        self.assertEqual(loaders.device_state("b", 50)["vis"], 0)                   # the stand is put away
        self.assertEqual(loaders.device_state("b", 0)["vis"], 1)
        self.assertEqual(loaders.device_state("d", 70)["vis"], 1)
        # the cycle joins up for the parts on show at the loop point (the rest are hidden there, as in the pen)
        f0, g100 = loaders.device_state("f", 0), loaders.device_state("g", 100)
        self.assertEqual((f0["op"], f0["left"], f0["w"]), (g100["op"], g100["left"], g100["w"]))  # shadow hand-off
        for part in ("a", "b", "c"):
            s0, s100 = loaders.device_state(part, 0), loaders.device_state(part, 100)
            for k in ("left", "w", "h", "op"):
                if k in s0:
                    self.assertAlmostEqual(s0[k], s100[k], places=6, msg=f"{part}.{k}")
        # and it moves smoothly: no jump between neighbouring frames of the bounce
        ys = [loaders.device_state("a", i / 10)["ty"] for i in range(0, 1000)]
        self.assertLess(max(abs(a - b) for a, b in zip(ys, ys[1:])), 0.05)


class ShapeTests(unittest.TestCase):
    def test_ring_dash_joins_up(self):
        self.assertEqual(loaders.ring_dash(0.0), (0.0, 0.0))
        tail, head = loaders.ring_dash(1.0)
        self.assertAlmostEqual(tail, 300)
        self.assertAlmostEqual(head, 300)
        self.assertGreater(loaders.ring_dash(0.5)[1] - loaders.ring_dash(0.5)[0], 100)

    def test_morph_loops_smoothly(self):
        self.assertEqual(loaders.morph_radii(0.0), tuple(float(x) for x in loaders.MORPH[0]))
        self.assertEqual(loaders.morph_radii(1.0), loaders.morph_radii(0.0))
        a, b = loaders.morph_radii(0.2499), loaders.morph_radii(0.2501)
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 0.1)

    def test_gauge_colours(self):
        if not REAL_QT:
            self.skipTest("colours need real Qt")
        low, mid, high = loaders.gauge_color(5), loaders.gauge_color(50), loaders.gauge_color(100)
        self.assertGreater(low.red(), low.green())
        self.assertGreater(high.green(), high.red())
        self.assertGreater(mid.red(), mid.blue())

    def test_drift_and_noise(self):
        self.assertEqual(bd.drift(0.0, 22.0), (0.0, 0.0, 1.0))
        self.assertEqual(bd.drift(22.0, 22.0), (30.0, 30.0, 1.04))    # alternate: it turns round here
        a, b = bd.drift(21.98, 22.0), bd.drift(22.02, 22.0)
        self.assertLess(abs(a[0] - b[0]), 0.01)                        # ...without a jolt
        vals = [bd.flicker_noise(i / 600) for i in range(600)]
        self.assertTrue(all(0 <= v <= 1 for v in vals))
        self.assertLess(max(abs(a - b) for a, b in zip(vals, vals[1:])), 0.05)    # smooth, not strobing


class WidgetTests(unittest.TestCase):
    def test_every_loader_paints(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter

        img = QImage(120, 60, QImage.Format_ARGB32) if REAL_QT else None
        for key in loaders.LOADERS.values():
            w = loaders.Loader(style=key, size=30)
            w.restyle(loaders.look())
            for t in (0.0, 0.37, 1.9, 7.3):
                if img is not None:
                    p = QPainter(img)
                    loaders.paint(p, key, QRectF(0, 0, 120, 60), t)
                    p.end()
            w.update()
        g = loaders.LiquidGauge(size=80)
        g.set_value(150)
        self.assertEqual(g.value, 100.0)
        if img is not None:
            p = QPainter(img)
            loaders.paint_gauge(p, QRectF(0, 0, 60, 60), 42, 1.0, loaders.look())
            p.end()

    def test_configure_and_settings(self):
        loaders.configure("device", 9, 0.1, "bubble")
        self.assertEqual((loaders.config.style, loaders.config.speed, loaders.config.size), ("device", 3.0, 0.5))
        self.assertEqual(loaders.config.progress, "bubble")
        self.assertEqual(type(loaders.progress_widget(None, 60)).__name__, "LiquidGauge")
        loaders.configure("nope", "x", None, "nope")
        self.assertEqual((loaders.config.style, loaders.config.speed, loaders.config.progress),
                         ("typing", 1.0, "ring"))
        s = Settings()
        self.assertEqual((s.loader_style, s.progress_style, s.crt_overlay), ("typing", "ring", False))

    def test_reveal_transition(self):
        old, new = tr.frame("reveal", 0.4, 1, 8)
        self.assertEqual(old[6], 1.0)
        self.assertAlmostEqual(new[6], 0.4)
        self.assertIn("reveal", tr.PAGE_STYLES.values())
        self.assertIn("reveal", tr.TAB_STYLES.values())
        tr.configure(tab_style="reveal")
        self.assertEqual(tr.config.tab_style, "reveal")
        tr.configure()

    def test_backgrounds_and_overlay(self):
        from PySide6.QtWidgets import QWidget

        from bluestar.ui import themes

        self.assertIn("glass", themes.BACKDROPS.values())
        self.assertIn("crt", themes.BACKDROPS.values())
        host = QWidget()
        host.resize(400, 300)
        for style in ("glass", "crt"):
            bd.BackdropPreview(style, host).repaint()
        ov = bd.CrtOverlay(host)
        ov._tick()
        ov.stop()


def _paint(widget) -> None:
    if REAL_QT:
        widget.grab()
    else:
        widget.paintEvent(None)


class NewVariantTests(unittest.TestCase):
    def test_maths(self):
        self.assertEqual(loaders.fallout_pockets_lit(0), 0)
        self.assertEqual(loaders.fallout_pockets_lit(50), 12)
        self.assertEqual(loaders.fallout_pockets_lit(100), 24)
        self.assertEqual(loaders.glow_scale(0.0, True), 1.0)
        self.assertEqual(loaders.glow_scale(0.0, False), 0.5)            # the :after dots are in antiphase
        self.assertAlmostEqual(loaders.glow_scale(0.4, True), 0.5)
        self.assertEqual(loaders.glow_fade(0.0), 0.0)
        self.assertEqual(loaders.glow_fade(2.0), 1.0)
        done, line, x, y = loaders.pencil_state(0.0)
        self.assertEqual((done, line, x, y), (0.0, 0, -20.0, -20.0))
        done, line, x, _y = loaders.pencil_state(0.75)
        self.assertAlmostEqual(done, 1.0)
        self.assertAlmostEqual(x, 24.0)
        self.assertEqual(loaders.pencil_state(3.2)[0], 3.0)
        xs = [loaders.pencil_state(i / 200)[2] for i in range(600)]
        self.assertLess(max(abs(a - b) for a, b in zip(xs, xs[1:])), 2.0)   # glides, never jumps
        for k in ("roulette", "glowdots", "pencil"):
            self.assertIn(k, loaders.LOADERS.values())
            self.assertIn(k, loaders.PROGRESS.values())
            self.assertIn(k, loaders.CHECKS.values())

    def test_widgets_and_factories(self):
        for style in ("roulette", "glowdots", "pencil"):
            pr = loaders.StyledProgress(size=80, style=style)
            pr.set_value(150)
            self.assertEqual(pr.value, 100.0)
            _paint(pr)
            ck = loaders.StyledCheck(size=72, style=style)
            ck._set(0.5)
            _paint(ck)
            loaders.configure(progress=style, check=style)
            self.assertEqual(type(loaders.progress_widget(None, 80)).__name__, "StyledProgress")
            self.assertEqual(type(loaders.check_widget(None, 72)).__name__, "StyledCheck")
            lw = loaders.Loader(style=style, size=40)
            _paint(lw)
        loaders.configure()
        self.assertEqual(type(loaders.check_widget(None, 72)).__name__, "CheckMark")

    def test_beams_and_glow(self):
        from PySide6.QtWidgets import QWidget

        from bluestar.ui import magic

        for style in magic.BEAM_COLORS.values():
            magic.fx.beam_colors = style
            magic.beam_color(0.0, 1.0)
            magic.beam_color(1.0, 1.0)
        magic.fx.beam_colors = "magic"
        if REAL_QT:
            self.assertEqual(magic.beam_color(0.0).name(), "#ffaa40")
            self.assertEqual(magic.beam_color(1.0).name(), "#9c40ff")
        host = QWidget()
        host.resize(300, 120)
        opt = QWidget(host)
        opt.setGeometry(20, 20, 200, 30)
        g = magic.HoverGlow(opt, 0.8, 10, 6)
        self.assertEqual(g.params(), (0.8, 10, 6))
        g.set_params(spread=12)
        self.assertEqual(g.params()[2], 12)
        g.go(1.0)
        g._tick()
        _paint(g)
        self.assertIs(magic.hover_glow(opt), magic.hover_glow(opt))      # one per option
        beam = magic.Beam()
        _paint(beam)
        card = QWidget(host)
        card.resize(200, 80)
        _paint(magic.BorderBeam(card, duration=4))


class NotifyTests(unittest.TestCase):
    def test_xbox_opens_and_closes_smoothly(self):
        from bluestar.ui import notify

        st = notify.xbox_state(0.0, 4.0)
        self.assertEqual((st["circle"], st["wide"], st["text"]), (0.0, 0.0, 0.0))
        st = notify.xbox_state(notify.XBOX_IN + 1, 4.0)
        self.assertEqual((st["circle"], st["wide"], st["slide"], st["text"]), (1.0, 1.0, 1.0, 1.0))
        end = notify.xbox_state(notify.xbox_total(4.0), 4.0)
        self.assertAlmostEqual(end["circle"], 0.0, places=6)            # played backwards to nothing
        ws = [notify.xbox_state(i / 200, 4.0)["wide"] for i in range(int(notify.xbox_total(4.0) * 200))]
        self.assertLess(max(abs(a - b) for a, b in zip(ws, ws[1:])), 0.05)

    def test_achievement_sequence(self):
        from bluestar.ui import notify

        st = notify.achievement_state(0.3, 4.0)
        self.assertGreater(st["rings"][0], st["rings"][2])               # the rings ripple out in turn
        st = notify.achievement_state(notify.ACH_IN, 4.0)
        self.assertEqual(st["wide"], 1.0)
        self.assertGreater(st["msg"], 0.99)
        self.assertTrue(notify.achievement_state(notify.achievement_total(4.0), 4.0)["done"])

    def test_achievement_lines_never_overlap(self):
        from bluestar.ui import notify

        for ease in notify.EASES.values():
            notify.config.ease = ease
            for i in range(0, int(notify.achievement_total(4.5) * 100)):
                st = notify.achievement_state(i / 100, 4.5)
                if st["head"] > 0.05 and st["msg"] > 0.05:
                    self.assertGreaterEqual(abs(st["head_y"] - st["msg_y"]), 0.34, (ease, i))
            self.assertEqual((notify.pop(0), notify.pop(1), notify.glide(0), notify.glide(1)), (0, 1, 0, 1))
            st = notify.xbox_state(notify.XBOX_IN + 1, 4.0)
            self.assertAlmostEqual(st["wide"], 1.0, places=3)
        notify.config.ease = "smooth"

    def test_configure_and_queue(self):
        from PySide6.QtWidgets import QWidget

        from bluestar.ui import notify

        notify.configure("xbox", "#de1615", "picture", "star", "/no/such.png", 99, "top", "Hi")
        c = notify.config
        self.assertEqual((c.style, c.color, c.media, c.seconds, c.position, c.title),
                         ("xbox", "#de1615", "picture", 20.0, "top", "Hi"))
        notify.configure("??", "blue", "??", "", "", "x", "??")
        self.assertEqual((notify.config.style, notify.config.color, notify.config.media, notify.config.seconds),
                         ("toast", "accent", "icon", 4.5))
        win = QWidget()
        win.resize(800, 600)
        notify.configure("xbox", show_logo=False)
        pop = notify.demo(win, "xbox")
        self.assertFalse(pop.logo())
        self.assertLess(pop.left(), pop.h())                 # no circle for the logo: the text starts sooner
        pop.repaint()
        pop.close_now()
        notify.configure("xbox")
        if REAL_QT:                                          # the pill is as wide as the whole text
            long = notify.Popup(win, "Crossworld Skin & CSS Manager's engine wasn't found", style="xbox")
            self.assertGreaterEqual(long.full_width() - long.left(), long.text_width())
            long.close_now()
        for style in ("xbox", "achievement"):
            pop = notify.demo(win, style)
            pop.repaint()
            pop.close_now()
        s = Settings()
        self.assertEqual((s.notify_style, s.notify_media, s.shimmer_style), ("toast", "icon", "glint"))

    def test_backgrounds_shimmer_textwave(self):
        from bluestar.ui import magic, themes

        self.assertIn("sine", themes.BACKDROPS.values())
        self.assertIn("achievement", themes.BACKDROPS.values())
        self.assertAlmostEqual(bd.sine_y(0, 0, 1.0, 600), 300)
        self.assertAlmostEqual(bd.sine_y(0, 1.0, 1.0, 600), 300 + 60 * __import__("math").sin(240 / 200))
        self.assertEqual(bd.ring_scale(0.0, 10, 0), 0.0)
        self.assertEqual(bd.ring_scale(5.0, 10, 0), 1.0)
        self.assertEqual(magic.shine_opacity(0.6), 1.0)
        self.assertEqual(magic.shine_opacity(1.3), 0.0)
        self.assertIn("textwave", loaders.LOADERS.values())
        self.assertIn("conic", magic.SHIMMER_STYLES.values())


if __name__ == "__main__":
    unittest.main()
