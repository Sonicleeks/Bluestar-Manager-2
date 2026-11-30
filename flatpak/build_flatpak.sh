#!/usr/bin/env bash
# Builds and installs the Flatpak (for you, not system-wide) with flatpak-builder
# (https://github.com/flatpak/flatpak-builder).
#   flatpak/build_flatpak.sh              -> Bluestar Manager 2
#   add --bundle to also write a .flatpak file you can copy to another PC
set -euo pipefail
cd "$(dirname "$0")/.."

need() { command -v "$1" >/dev/null 2>&1 || { echo "Missing '$1'. $2"; exit 1; }; }
need flatpak "Install Flatpak: https://flatpak.org/setup/"
need flatpak-builder "Install it: sudo apt install flatpak-builder  (or dnf / pacman / flatpak install flathub org.flatpak.Builder)"

flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y --noninteractive flathub org.kde.Platform//6.8 org.kde.Sdk//6.8

bundle=0
for a in "$@"; do
    case "$a" in
        --bundle) bundle=1 ;;
        crossworlds|bluestar) ;;  # accepted for older instructions; there is only one app
        *) echo "Unknown option: $a"; exit 1 ;;
    esac
done
apps=(BluestarManager2)

mkdir -p dist
for app in "${apps[@]}"; do
    id="io.github.bluestar.$app"
    echo "==> Building $id"
    flatpak-builder --user --install --force-clean --repo=flatpak/repo \
        "flatpak/build-dir/$app" "flatpak/$id.yml"
    if [ "$bundle" = 1 ]; then
        flatpak build-bundle flatpak/repo "dist/$app.flatpak" "$id"
        echo "    wrote dist/$app.flatpak  (install elsewhere with: flatpak install --user dist/$app.flatpak)"
    fi
    echo "    run it from your app menu, or: flatpak run $id"
done
