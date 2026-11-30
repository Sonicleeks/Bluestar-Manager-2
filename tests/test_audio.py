"""Sound previews (GameBanana audio clips), the play / pause hand-over, and video embeds."""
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
from bluestar.api import gamebanana as gb  # noqa: E402
from bluestar.ui import audio  # noqa: E402
from bluestar.ui.look import Look, set_look  # noqa: E402

_app = None


def setUpModule():
    global _app
    if REAL_QT:
        import qt_env

        _app = qt_env.start("test_audio")
    set_look(Look("dark", 1.0, False, accent=games.active().accent))


def tearDownModule():
    if REAL_QT:
        import qt_env

        qt_env.cleanup()


def _paint(widget) -> None:
    """Draw a widget: a real render with real Qt (a QPainter only works inside a paint event there), a
    direct call with the headless stand-in."""
    if REAL_QT:
        widget.grab()
    else:
        widget.paintEvent(None)


def _wav(path: Path) -> Path:
    """A tenth of a second of silence: lets the player run without touching the network."""
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 800)
    return path


class ApiTests(unittest.TestCase):
    def test_sound_clip_and_videos(self):
        rec = {"_idRow": 96207, "_sModelName": "Sound", "_sName": "No Way",
               "_aPreviewMedia": {"_aMetadata": {"_sAudioUrl": "https://files.gamebanana.com/preview/sounds/x.ogg"}}}
        m = gb.ModSummary.from_record(rec)
        self.assertEqual(m.audio_url, "https://files.gamebanana.com/preview/sounds/x.ogg")
        self.assertEqual(m.thumbnail, "")
        d = gb.ModDetails.from_api({**rec, "_aEmbeddedMedia": ["https://www.youtube.com/watch?v=_6aowk6OScY",
                                                                "https://giphy.com/gifs/abc", 5]}, "Sound")
        self.assertEqual(d.audio_url, m.audio_url)
        self.assertEqual(len(d.videos), 2)
        self.assertEqual(gb.audio_url({"_aMetadata": {"_sAudioUrl": "http://insecure/x.ogg"}}), "")
        self.assertEqual(gb.audio_url(None), "")

    def test_youtube_ids(self):
        for u in ("https://www.youtube.com/watch?v=_6aowk6OScY", "https://youtu.be/_6aowk6OScY",
                  "https://www.youtube.com/embed/_6aowk6OScY", "https://youtube.com/shorts/_6aowk6OScY",
                  "https://www.youtube.com/watch?feature=share&v=_6aowk6OScY"):
            self.assertEqual(gb.youtube_id(u), "_6aowk6OScY", u)
        self.assertEqual(gb.youtube_id("https://giphy.com/gifs/abc"), "")
        self.assertIn("youtube-nocookie.com/embed/_6aowk6OScY", audio.embed_url("_6aowk6OScY"))


class MotionTests(unittest.TestCase):
    def test_hand_over_spec(self):
        self.assertEqual(audio.symbol_scale(0.0), 0.35)
        self.assertEqual(audio.symbol_scale(2.0), 1.08)
        self.assertEqual(audio.symbol_alpha(0.0), 0.0)
        self.assertEqual(audio.symbol_alpha(1.0), 1.0)
        self.assertAlmostEqual(audio.symbol_blur(0.0), 0.16)
        x, v, peak = 0.0, 0.0, 0.0
        for _ in range(240):
            x, v = audio.spring_step(x, v, 1.0, 1 / 120)
            peak = max(peak, x)
        self.assertAlmostEqual(x, 1.0, delta=0.01)
        self.assertGreater(peak, 1.0)                  # damping ratio 0.68: a little overshoot
        self.assertEqual(audio.fmt_time(83_000), "1:23")

    def test_widgets(self):
        import tempfile

        p = audio.Player.get()
        url = "https://files.gamebanana.com/preview/sounds/x.ogg"     # only drawn, never fetched
        self.assertEqual(p.state_for(url), "stopped")
        btn = audio.PlayPauseButton(url, 40)
        btn._tick()
        _paint(btn)
        thumb = audio.AudioThumb(128, 72, url)
        _paint(thumb)
        bar = audio.PreviewBar(url)
        bar._changed()
        if p.available and REAL_QT:                # play a local file: no network, no 404s in the log
            clip = str(_wav(Path(tempfile.mkdtemp()) / "silence.wav"))
            p.set_volume(0.0)
            p.toggle(clip)
            self.assertIn(p.state_for(clip), ("loading", "playing", "stopped", "error"))
            p.stop()
            self.assertEqual(p.state, "stopped")


if __name__ == "__main__":
    unittest.main()
