"""Run the test suite without ever hanging the build.

* Prints the name of any test that runs for more than 20 s, so you can see where it is.
* If one test runs for more than BLUESTAR_TEST_TIMEOUT seconds (default 120), prints every thread's stack
  (where it's stuck) and exits with an error instead of waiting forever.
* Qt's off-screen font/plugin chatter is hidden (see tests/qt_env.py).

Usage: python tools/run_tests.py [-v]
"""
import faulthandler
import os
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = float(os.environ.get("BLUESTAR_TEST_TIMEOUT", "120"))
SLOW = 20.0


class WatchedResult(unittest.TextTestResult):
    current = None
    started = 0.0

    def startTest(self, test):
        WatchedResult.current, WatchedResult.started = test, time.monotonic()
        faulthandler.dump_traceback_later(TIMEOUT, exit=True)   # last resort: dump stacks and quit
        super().startTest(test)

    def stopTest(self, test):
        faulthandler.cancel_dump_traceback_later()
        WatchedResult.current = None
        super().stopTest(test)


def _reporter():
    warned = None
    while True:
        time.sleep(2)
        t = WatchedResult.current
        if t is not None and t is not warned and time.monotonic() - WatchedResult.started > SLOW:
            warned = t
            print(f"\n  ... still running {t.id()} (over {int(SLOW)} s; it's stopped after {int(TIMEOUT)} s)",
                  file=sys.stderr, flush=True)


def main() -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    faulthandler.enable()
    print(f"(a test that hangs is stopped after {int(TIMEOUT)} s and shows where it was stuck)", flush=True)
    threading.Thread(target=_reporter, daemon=True, name="test-watchdog").start()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT / "tests"))
    runner = unittest.TextTestRunner(verbosity=2 if "-v" in sys.argv else 1, resultclass=WatchedResult)
    result = runner.run(suite)
    sys.stdout.flush()
    sys.stderr.flush()
    code = 0 if result.wasSuccessful() else 1
    # don't let a stray non-daemon thread or Qt object keep the process alive after the run. On Windows,
    # end the process outright: a normal exit unloads Qt's DLLs, which prints harmless
    # "QThreadStorage: entry N destroyed before end of thread" lines for finished worker threads
    if os.name == "nt":
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            k32.TerminateProcess(k32.GetCurrentProcess(), code)
        except (AttributeError, OSError):
            pass
    os._exit(code)


if __name__ == "__main__":
    main()
