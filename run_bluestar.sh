#!/usr/bin/env bash
# Runs Bluestar Manager 2 (Sonic Racing: CrossWorlds) from source on Linux. Needs Python 3.10+ with venv.
# The first run sets up a private environment and downloads PySide6 (Qt), ~150 MB.
#   ./run_bluestar.sh              -> opens the app
#   ./run_bluestar.sh search skins  -> command-line mode
set -euo pipefail
cd "$(dirname "$0")"
PY=""
for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
        PY="$c"; break
    fi
done
[ -z "$PY" ] && { echo "Python 3.10 or newer is required (sudo apt install python3 python3-venv)."; exit 1; }
if [ ! -x .venv/bin/python ]; then
    echo "First run: setting up, this downloads PySide6 and can take a few minutes..."
    "$PY" -m venv .venv
fi
if ! .venv/bin/python -c "import PySide6" >/dev/null 2>&1; then
    .venv/bin/python -m pip install --upgrade pip >/dev/null
    .venv/bin/python -m pip install -r requirements.txt
fi
if [ "$#" -gt 0 ]; then
    exec .venv/bin/python crossworlds_cli.py "$@"
fi
exec .venv/bin/python crossworlds.py
