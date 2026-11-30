"""transitions.dev-based transitions: the curve maths and every effect driven through its frames."""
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
from bluestar.ui import motion, transitions as tr  # noqa: E402
from bluestar.ui.look import Look, set_look  # noqa: E402

_app = None


def setUpModule():
    """Real Qt needs a QApplication before any widget; run it off-screen so nothing pops up."""
    global _app
    if REAL_QT:
        import qt_env

        _app = qt_env.start("test_transitions")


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


class CurveTests(unittest.TestCase):
    def test_cubic_bezier(self):
        ease = tr.cubic_bezier(0.25, 0.1, 0.25, 1)  # CSS "ease"
        self.assertAlmostEqual(ease(0.5), 0.8024, places=3)
        for f in (tr.SMOOTH_OUT, tr.EASE_IN_OUT, tr.BOUNCE, tr.LIKE_POP):
            self.assertEqual(f(0), 0.0)
            self.assertEqual(f(1), 1.0)
        self.assertGreater(max(tr.BOUNCE(i / 100) for i in range(101)), 1.0)    # bounce overshoots
        self.assertGreater(tr.SMOOTH_OUT(0.3), 0.6)                             # smooth-out is front-loaded
        lin = tr.cubic_bezier(0, 0, 1, 1)
        self.assertAlmostEqual(lin(0.37), 0.37, places=3)

    def test_frames(self):
        for style in ("slide", "fade", "rise", "scale"):
            old0, new0 = tr.frame(style, 0.0, 1, 8)
            old1, new1 = tr.frame(style, 1.0, 1, 8)
            self.assertEqual((old0[0], new0[0]), (1.0, 0.0))      # old visible, new hidden
            self.assertEqual((old1[0], new1[0]), (0.0, 1.0))
            self.assertEqual(new1[1:4], (0.0, 0.0, 1.0))           # new ends exactly in place
        for style in ("crossfade", "push", "drop", "zoom", "flip"):          # the tab styles
            o0, n0 = tr.frame(style, 0.0, 1, 300)
            o1, n1 = tr.frame(style, 1.0, 1, 300)
            self.assertEqual(o0[0], 1.0, style)                      # old fully there at the start
            self.assertEqual(n1[0], 1.0, style)                      # new fully there at the end
            self.assertEqual(n1[1:4], (0.0, 0.0, 1.0), style)        # ...and exactly in place
            if len(n1) > 5:
                self.assertEqual(n1[5], 1.0)                         # flip ends unsquashed
        self.assertEqual(len(tr.TAB_STYLES), 10)                     # 8 styles + CRT reveal + None
        old, new = tr.frame("slide", 0.5, -1, 8)                   # going back: new comes from the left
        self.assertLess(new[1], 0)
        self.assertGreater(old[1], 0)

    def test_configure_clamps(self):
        tr.configure(page="bogus", buttons="bogus", speed=99, distance=24)
        self.assertEqual((tr.config.page, tr.config.buttons, tr.config.speed, tr.config.distance),
                         ("slide", "press", 3.0, 24))
        tr.configure()


class EffectTests(unittest.TestCase):
    def setUp(self):
        set_look(Look("dark", 1.0, False, accent=games.active().accent))
        motion.set_reduce_motion(False)
        tr.configure()
        p = mock.patch.object(motion, "tween", _drive)
        p.start()
        self.addCleanup(p.stop)

    def test_buttons(self):
        from PySide6.QtWidgets import QPushButton

        class Btn(tr.PressScale, QPushButton):
            pass

        for style in ("press", "pop", "none"):
            tr.configure(buttons=style)
            b = Btn("x")
            b.resize(80, 30)
            with mock.patch.object(motion, "tween", lambda *a, **k: mock.MagicMock()):
                tr.press(b)          # held down
            if style == "press":
                self.assertLess(b._press_scale, 1.0 + 1e-9)
                b.set_press_scale(0.9)
                b.grab()             # paints the shrunken snapshot inside its own rect
            tr.release(b)
            self.assertEqual(b._press_scale, 1.0)   # always settles exactly back in place
            self.assertIsNone(b._press_pix)
            b.set_press_scale(1.5)
            self.assertEqual(b._press_scale, 1.0)   # never grows past its slot
        plain = QPushButton("y")                    # other buttons are left alone
        tr.press(plain)
        tr.release(plain)
        tr.configure()

    def test_page_and_tab_transitions(self):
        from PySide6.QtWidgets import QLabel, QTabWidget, QWidget

        host = QWidget()
        host.resize(400, 300)
        host.show()
        for style in ("slide", "fade", "rise", "scale", "none"):
            a, b = QLabel("old", host), QLabel("new", host)
            t = tr.PageTransition(host, style, 1)
            t.begin(a)
            t.end(b)
            if REAL_QT:
                _app.processEvents()
                ov = t.overlay
                if ov is not None:
                    for p in (0.0, 0.5, 1.0):
                        ov.set_p(p)
                        ov.grab()
            t.finish()
        tabs = QTabWidget()
        tabs.addTab(QLabel("a"), "A")
        tabs.addTab(QLabel("b"), "B")
        tabs.addTab(QLabel("c"), "C")
        tr.attach_tabs(tabs)
        if REAL_QT:
            from PySide6.QtWidgets import QStackedWidget

            tabs.resize(400, 300)
            tabs.show()
            _app.processEvents()
            stack = tabs.findChild(QStackedWidget)
            hold = mock.patch.object(motion, "tween", lambda *a, **k: mock.MagicMock())   # keep it mid-way
            hold.start()
            self.addCleanup(hold.stop)
            for style in tr.TAB_STYLES.values():
                tr.configure(tab_style=style)
                tabs.setCurrentIndex((tabs.currentIndex() + 1) % 3)      # click, keyboard or code: all animate
                t = getattr(stack, "_page_transition", None)
                if style == "none":
                    self.assertIsNone(t)
                else:
                    self.assertIsNotNone(t, style)
                    self.assertIs(t.overlay.parentWidget(), stack)       # the tab bar is never covered
                    for p in (0.0, 0.5, 1.0):
                        t.overlay.set_p(p)
                        t.overlay.grab()
                    t.finish()
            tr.configure()
            tabs.hide()

    def test_reduce_motion_skips(self):
        from PySide6.QtWidgets import QLabel, QWidget

        motion.set_reduce_motion(True)
        host = QWidget()
        t = tr.PageTransition(host, "slide", 1)
        t.begin(QLabel("x", host))
        self.assertIsNone(t.overlay)
        motion.set_reduce_motion(False)

    def test_hooks(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QDialog, QPushButton

        hooks = tr.Hooks()
        b = QPushButton("x")
        for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            ev = QMouseEvent(kind, QPointF(1, 1), QPointF(1, 1), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
            self.assertFalse(hooks.eventFilter(b, ev))
        d = QDialog()
        self.assertFalse(hooks.eventFilter(d, QEvent(QEvent.Show)))


if __name__ == "__main__":
    unittest.main()
