"""Bluestar Manager 2 (Sonic Racing: CrossWorlds) - command line entry point."""
import sys

from bluestar import games

games.set_active("crossworlds")

from bluestar.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(["--game", "crossworlds", *sys.argv[1:]]))
