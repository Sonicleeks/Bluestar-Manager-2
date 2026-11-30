#!/usr/bin/env bash
# Linux: builds ONLY Bluestar Manager 2 (Sonic Racing: CrossWorlds):
#   dist/BluestarManager2
# Options: --cli (also dist/bluestar, the command line), --no-tests.
# For a Flatpak of just Bluestar Manager 2: flatpak/build_flatpak.sh
set -euo pipefail
cd "$(dirname "$0")"

WANT_CLI=0
TESTS=1
for a in "$@"; do
    case "$a" in
        --cli) WANT_CLI=1 ;;
        --no-tests) TESTS=0 ;;
        *) echo "unknown option: $a (use --cli / --no-tests)"; exit 2 ;;
    esac
done

PY=""
for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
        PY="$c"; break
    fi
done
[ -z "$PY" ] && { echo "Python 3.10 or newer is required (sudo apt install python3 python3-venv)."; exit 1; }

echo "[1/4] Creating build environment..."
[ -x .venv/bin/python ] || "$PY" -m venv .venv
# shellcheck disable=SC1091
. .venv/bin/activate

echo "[2/4] Installing PySide6, PyInstaller and extras..."
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt pyinstaller

if [ "$TESTS" = 1 ]; then
    echo "[3/4] Running tests..."
    QT_QPA_PLATFORM=offscreen python tools/run_tests.py
else
    echo "[3/4] Tests skipped."
fi

echo "[4/4] Building Bluestar Manager 2..."
pyinstaller --noconfirm --clean --onefile --windowed --name BluestarManager2 \
    --collect-submodules bluestar --collect-submodules rrd_widgets --collect-submodules qt_material_icons \
    --add-data "bluestar/ui/icons:bluestar/ui/icons" --add-data "bluestar/ui/fonts:bluestar/ui/fonts" \
    --add-data "bluestar/ui/assets:bluestar/ui/assets" --icon "bluestar/ui/assets/app_icon.png" \
    --hidden-import py7zr --hidden-import PySide6.QtMultimedia --hidden-import PySide6.QtWebEngineWidgets \
    crossworlds.py
if [ "$WANT_CLI" = 1 ]; then
    pyinstaller --noconfirm --onefile --console --collect-submodules bluestar --hidden-import py7zr \
        --exclude-module PySide6 --name bluestar crossworlds_cli.py
fi

echo
echo "Done!  dist/BluestarManager2$([ "$WANT_CLI" = 1 ] && echo ' and dist/bluestar')"
