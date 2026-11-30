"""Bluestar Manager 2 (Sonic Racing: CrossWorlds) - GUI entry point (run.bat / PyInstaller build)."""
from bluestar import games

games.set_active("crossworlds")  # must happen before the app/state modules are used

from bluestar.ui.app import main  # noqa: E402

if __name__ == "__main__":
    main()
