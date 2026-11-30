"""Motion helpers: easing maths, plus every effect driven synchronously through its frames (headless)."""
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
from bluestar.ui import motion  # noqa: E402
from bluestar.ui.look import Look, set_look  # noqa: E402


_app = None


def setUpModule():
    """Real Qt needs a QApplication before any widget; run it off-screen so nothing pops up."""
    global _app
    if REAL_QT:
        import qt_env

        _app = qt_env.start("test_motion")


def tearDownModule():
    if REAL_QT:
        import qt_env

        qt_env.cleanup()


def _paint(widget) -> None:
    """Run a widget's paintEvent: a real render with real Qt, a direct call with the fake."""
    if REAL_QT:
        widget.resize(400, 200)
        widget.grab()
    else:
        widget.paintEvent(None)


def _drive(owner, ms, step, ease=motion.linear, done=None, delay=0, loops=1):
    """Stand-in for motion.tween: run the frames right now."""
    for i in range(0, 21):
        step(ease(i / 20))
    if done:
        done()

    class _A:
        def stop(self):
            pass

        currentLoopChanged = mock.MagicMock()

    return _A()


class EasingTests(unittest.TestCase):
    def test_endpoints(self):
        for f in (motion.linear, motion.ease_out, motion.ease_in, motion.ease_in_out, motion.ease_out_back):
            self.assertAlmostEqual(f(0.0), 0.0, places=6, msg=f.__name__)
            self.assertAlmostEqual(f(1.0), 1.0, places=6, msg=f.__name__)

    def test_spring_settles_and_overshoots(self):
        f = motion.spring(0.35, 1.6)
        self.assertAlmostEqual(f(0.0), 0.0, places=6)
        self.assertEqual(f(1.0), 1.0)
        samples = [f(i / 100) for i in range(101)]
        self.assertGreater(max(samples), 1.0)          # bounces past the target
        self.assertLess(abs(samples[95] - 1.0), 0.05)  # and has settled by the end

    def test_ease_out_back_overshoots(self):
        self.assertGreater(max(motion.ease_out_back(i / 50) for i in range(51)), 1.0)


class EffectTests(unittest.TestCase):
    def setUp(self):
        set_look(Look("dark", 1.0, False, accent=games.active().accent))
        motion.set_reduce_motion(False)
        motion.set_celebrations(True)
        p = mock.patch.object(motion, "tween", _drive)
        p.start()
        self.addCleanup(p.stop)

    def test_effects_run_every_frame(self):
        from PySide6.QtWidgets import QLabel, QWidget

        host = QWidget()
        motion.shake(QWidget())
        motion.fade_in(QWidget())
        motion.cascade([QWidget() for _ in range(5)])
        motion.pulse(QWidget())
        motion.celebrate(host, count=40)
        lbl = QLabel()
        motion.count_to(lbl, 12, lambda n: f"{n} selected")
        self.assertEqual(lbl.text(), "12 selected")
        for w in (motion.ActivityBars(), motion.TypingDots(), motion.Skeleton(kind="rows"),
                  motion.Skeleton(kind="cards")):
            if hasattr(w, "start"):
                w.start()
                w._retarget()
                w._step(0.5)
            _paint(w)
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QImage, QPainter

        img = QImage(40, 40, QImage.Format.Format_ARGB32)
        for t in (0.0, 0.4, 1.0, 1.15):
            painter = QPainter(img)
            motion.paint_menu_morph(painter, QPointF(20, 20), 20, t, QColor("#ffffff"))
            painter.end()
        host.resize(300, 200)
        confetti = motion._Confetti(host, [QColor("#ff0000")], 30)
        for p in (0.1, 0.5, 0.9):
            confetti.set_p(p)
            _paint(confetti)

    def test_reduce_motion_skips_movement(self):
        from PySide6.QtWidgets import QLabel, QWidget

        motion.set_reduce_motion(True)
        with mock.patch.object(motion, "_Confetti") as confetti:
            motion.celebrate(QWidget())
            confetti.assert_not_called()
        lbl = QLabel()
        motion.count_to(lbl, 7)
        self.assertEqual(lbl.text(), "7")
        motion.shake(QWidget())  # becomes a red outline flash, must not raise
        motion.set_reduce_motion(False)

    def test_celebrations_off(self):
        from PySide6.QtWidgets import QWidget

        motion.set_celebrations(False)
        with mock.patch.object(motion, "_Confetti") as confetti:
            motion.celebrate(QWidget())
            confetti.assert_not_called()


if __name__ == "__main__":
    unittest.main()
