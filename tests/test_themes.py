"""The 20 themes (light / dark / OLED palettes) and the animated backgrounds (Homebrew bubbles + waves)."""
import importlib.util
import re
import sys
import time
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
from bluestar.ui import themes  # noqa: E402
from bluestar.ui.look import PALETTES, Look, set_look  # noqa: E402

_app = None
HEX = re.compile(r"^#[0-9a-f]{6}$")


def setUpModule():
    global _app
    if REAL_QT:
        import qt_env

        _app = qt_env.start("test_themes")


def tearDownModule():
    if REAL_QT:
        import qt_env

        qt_env.cleanup()


class PaletteTests(unittest.TestCase):
    def test_twenty_themes_every_mode(self):
        self.assertEqual(len(themes.THEMES), 20)
        self.assertEqual(len({t.key for t in themes.THEMES}), 20)
        self.assertIn("homebrew", themes.BY_KEY)
        self.assertEqual(themes.get("homebrew").backdrop, "hbc")
        for t in themes.THEMES:
            for mode in ("dark", "light", "oled"):
                c = themes.palette(t.key, mode, PALETTES[mode], games.active().accent)
                self.assertEqual(set(c), set(PALETTES[mode]), (t.key, mode))
                for k, v in c.items():
                    self.assertRegex(v.lower(), HEX, (t.key, mode, k))
                self.assertEqual(c["brand_fg"], themes.readable_on(c["brand"]) if t.accent else c["brand_fg"])
        self.assertEqual(themes.get("nope").key, "classic")
        light = themes.palette("homebrew", "light", PALETTES["light"])
        dark = themes.palette("homebrew", "dark", PALETTES["dark"])
        self.assertGreater(int(light["bg"][1:3], 16), 200)        # Homebrew light: white-blue
        self.assertLess(int(dark["bg"][1:3], 16), 40)             # Homebrew dark: deep navy
        classic = themes.palette("classic", "dark", PALETTES["dark"], {"brand": "#123456"})
        self.assertEqual(classic["brand"], "#123456")              # classic keeps the game's accent

    def test_tint_keeps_lightness(self):
        import colorsys

        out = themes.tint("#27292e", themes._h("#ff0000"), 1.0)
        l0 = colorsys.rgb_to_hls(*themes._rgb("#27292e"))[1]
        l1 = colorsys.rgb_to_hls(*themes._rgb(out))[1]
        self.assertAlmostEqual(l0, l1, delta=0.03)
        self.assertEqual(themes.tint("#27292e", None, 1.0), "#27292e")


class BackdropTests(unittest.TestCase):
    def setUp(self):
        set_look(Look("dark", 1.0, False, accent=games.active().accent, color_theme="homebrew"))

    def test_bubble_count_follows_the_day(self):
        from bluestar.ui import backdrop as bd

        bd.configure("hbc", bubbles=0)

        def at(hour):
            return bd.bubble_target(time.mktime((2026, 1, 1, hour, 0, 0, 0, 0, -1)))

        self.assertEqual(at(4), bd.MIN_BUBBLES)          # fewest at 4 am
        self.assertEqual(at(16), bd.MAX_BUBBLES)         # most 12 hours later
        self.assertTrue(bd.MIN_BUBBLES < at(10) < bd.MAX_BUBBLES)
        bd.configure("hbc", bubbles=33)
        self.assertEqual(bd.bubble_target(), 33)
        bd.configure("none")

    def test_backdrop_paints_and_pops(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtWidgets import QWidget

        from bluestar.ui import backdrop as bd

        host = QWidget()
        host.resize(800, 500)
        for style in themes.BACKDROPS.values():
            if style == "theme":
                continue
            bd.configure(style, fps=20, bubbles=12)
            b = bd.Backdrop(host)
            b.resize(800, 500)
            b._tick()
            if REAL_QT:
                b.grab()
            if style == "hbc":
                b._step_bubbles(1.0)
                self.assertEqual(len(b.bubbles), 12)
                target = b.bubbles[0]
                c = target.pos()
                with mock.patch.object(bd, "look", lambda: type("L", (), {"factor": 1.0})()):
                    if REAL_QT:
                        self.assertTrue(b.pop_at(QPointF(c.x(), c.y())))
                        self.assertGreaterEqual(len(b.pops), bd.POP_MIN)
                        bd.configure("hbc", pop=False)
                        self.assertFalse(b.pop_at(QPointF(c.x(), c.y())))
            b.timer.stop()
        bd.configure("none")

    def test_terminal_rain_and_lightning(self):
        from PySide6.QtWidgets import QWidget

        from bluestar.ui import backdrop as bd

        host = QWidget()
        bd.configure("storm", fps=60)
        b = bd.Backdrop(host)
        b.timer.stop()
        with mock.patch.object(bd.Backdrop, "_grid", lambda self: (120, 40, 8.0, 16.0)), \
                mock.patch.object(bd, "LIGHTNING_CHANCE", 1.0):
            now = 1000.0
            for i in range(60):                              # one second of 15 ms steps
                b._step_rain(bd.STEP_S, now + i * bd.STEP_S)
            self.assertTrue(b.drops)
            self.assertTrue(all(0 <= d.x < 120 and d.y < 40 for d in b.drops))
            self.assertTrue(all(d.char in bd.RAIN_CHARS for d in b.drops))
            self.assertLessEqual(len(b.bolts), 3)
            self.assertTrue(b.bolts)
            import random as _r

            bolt = bd._Bolt(_r.Random(7), 0, 60, 40, 120, now)      # a fresh bolt, grown for half a second
            bolt.update(now + 0.5)
            self.assertGreater(len(bolt.segments), 3)            # grew down
            rows = [y for y, _x, _t in bolt.segments]
            self.assertEqual(rows, sorted(rows))                 # never climbs back up
            self.assertFalse(bolt.update(now + 60))              # all faded -> removed
        bd.configure("rain")
        self.assertIn("rain", themes.BACKDROPS.values())
        self.assertEqual(themes.get("mono").backdrop, "storm")
        bd.configure("none")

    def test_theme_swatches(self):
        from bluestar.ui.theme_picker import ThemeSwatch

        picked = []
        for t in themes.THEMES:
            sw = ThemeSwatch(t, picked.append)
            sw.selected = t.key == "homebrew"
            if REAL_QT:
                sw.grab()
        sw.on_pick(sw.theme.key)
        self.assertEqual(picked, ["mono"])


if __name__ == "__main__":
    unittest.main()
