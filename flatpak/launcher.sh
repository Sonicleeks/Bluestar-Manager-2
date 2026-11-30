#!/bin/sh
# Starts Bluestar Manager 2 inside the Flatpak.
# Any arguments run the command line instead (e.g.  flatpak run io.github.bluestar.BluestarManager2 search skins).
for d in /app/lib/python3*/site-packages; do
    [ -d "$d" ] && PYTHONPATH="$d${PYTHONPATH:+:$PYTHONPATH}"
done
export PYTHONPATH
cd /app/share/bluestar || exit 1
if [ "$#" -gt 0 ]; then
    exec python3 crossworlds_cli.py "$@"
fi
exec python3 crossworlds.py
