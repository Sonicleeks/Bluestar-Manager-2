"""Shared real-Qt setup for the tests that draw (test_magic, test_motion, test_transitions).

* Runs Qt off-screen with the bundled fonts, so there's no "Cannot find font directory" noise.
* Hides Qt's harmless off-screen chatter ("This plugin does not support propagateSizeHints()").
* Keeps Python's garbage collector on the main thread while widgets exist, and cleans the widgets up
  on the main thread afterwards. Otherwise a later test's worker thread (parallel downloads) can end up
  destroying a leftover QWidget/QTimer from the wrong thread, which can hang Qt on Windows.
"""
import gc
import os

_app = None
NOISE = ("propagateSizeHints", "QThreadStorage", "Cannot find font directory", "Qt no longer ships fonts",
         "QFont::setPointSizeF: Point size <= 0")


def start(name: str = "tests"):
    global _app
    from bluestar.ui import fonts

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    fonts.prepare_env()
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtWidgets import QApplication

    def handler(_mode, _ctx, msg):
        if not any(n in msg for n in NOISE):
            print(msg)

    qInstallMessageHandler(handler)
    _app = QApplication.instance() or QApplication([name])
    fonts.load()
    gc.disable()          # collect only on this (the GUI) thread - see cleanup()
    return _app


def cleanup() -> None:
    """Close and delete every widget on the main thread, then collect garbage here too."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    for w in list(QApplication.topLevelWidgets()):
        try:
            w.close()
            w.deleteLater()
        except RuntimeError:
            pass
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        gc.collect()
    # stays disabled: anything left is collected by later cleanup() calls on this thread, never by a
    # download worker thread
