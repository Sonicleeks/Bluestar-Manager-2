<p align="center">
  <img src="BSM2.jpg" alt="Bluestar Manager 2 Logo" width="200" />
</p>

# Bluestar Manager 2
 Crossplay - Crossmod - Crossworlds

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/UI-PySide6%20%2F%20Qt-41CD52.svg?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![GameBanana](https://img.shields.io/badge/Source-GameBanana-FFCC00.svg)](#core-features)

> A sleek, deeply customizable mod manager for **Sonic Racing: CrossWorlds**—featuring visual character slot ordering, an inline audio preview player, parallel batch updates, and effortless mod configuration.

>We've served you slop honey. Let's just hope it just a gem! Open Wide Ahuughghh*coughs* *choking in C#*
>We know it's vibe-coded. But not all trophy's need to be shiny.
or just shut your ass up. you any amy/rouge fan. thank you.
---

## Highlights at a Glance

* **Sleek & Responsive Interface:** 20 handcrafted themes (Light, Dark, and OLED), live animated backdrops, customizable spring physics, an interactive **Animation Gallery**, and a fluidly rescalable UI (`60–250%` or automatic window-fit).
* **Visual Character Slots (CSS Order):** Drag-and-drop or keyboard-reorder the character select screen with live portraits of your enabled mods, custom grid layouts, tile animations, and automatic Custom CSS generation.
* **Built-In Audio & Video Previews:** Preview voice packs and sound mods directly inside the app with a spring-animated player, live equalizer, progress ring, seek bar, and volume controls—plus inline YouTube showcases.
* **Parallel Batch Updates & Downloads:** Queue dozens of mods across pages, paste bulk GameBanana links, or run one-click **Update all** checks with multi-threaded downloads and frozen-mod protection.
* **Streamlined Mod Configuration:** Configure multi-option `mod.ini` packages through an intuitive visual dialog with animated save beams, reorder load priority with a click, and edit in-game text strings without touching raw files.

---

## Core Features

### Batch Downloads, Updates & Instance Management
* **Multi-select batch installs:** Check any number of mods or sound packs across pages in **Discover** (or click **Select all on page**) and download them in parallel. Adjust concurrency anytime in **Settings → Parallel downloads**.
* **One-click batch updates:** Check your entire loadout for updates at once and update everything in parallel while keeping frozen mods locked at your preferred version.
* **Install & update from links:** Paste any list of GameBanana URLs or mod IDs (even mixed inside text) into **From links…** to automatically update existing mods, install new ones, skip frozen entries, and review a summary of what changed.
* **Isolated instances & instant switching:** Create separate mod profiles (e.g., *Online*, *Custom Roster*, *Voice Overhaul*) backed by a deduplicated content store. Switching instances uses hard links on NTFS drives for near-instant swaps while leaving unmanaged items untouched.
* **Smart `.pak` & folder handling:** Automatically extracts and places `.pak` / `.ucas` / `.utoc` sets directly into `SonicRacingCrossWorlds\UNION\Content\Paks\~mods`, resolves filename collisions while preserving Unreal's `_P` suffix, handles multi-variant downloads cleanly, and imports/exports shareable `.cwpack` bundles.
* **Local file scanner & mod folders:** Point **Settings → Mod folders** at your `Downloads` or archive folders to filter, sort, and bulk-import `.pak` sets (flagging incomplete sets), archives, or full mod directories—keeping each mod's `mod.ini` and options intact.

### Character Slots & CrossWorlds Tooling
  * **Grid & arrangement tools:** Drag and drop icons into any slot or nudge them with arrow keys, switch between **15-, 9-, or 8-column** layouts, group AI skins after their character or at the end, move color 3 variants, keep Rei & Asuka last, or **Edit as text** with custom labels.
  * **Tile animations & Custom CSS build:** Customize hover lift/glow, drag ghosting, spring/glide reordering, landing ripples, and selection rings, then build a **Custom CSS** mod directly to the top of your load order with BLAKE3 chunk re-hashing.
* **Better `mod.ini` Configuration:**
  * Full support for `[Main]` (`Name`, `Author`, `Version`, `Description`, `Type = LogicMod`), `[Config:Group]` (`SelectOne` radio options and `SelectMultiple` checkboxes), and `[Files]` toggle rules, plus automatic conversion for legacy `desc.ini` option folders.
  * Click **Configure** on any multi-option mod to pick variants in a clean two-pane layout with smooth scrolling, spring-animated selection highlights, and an animated mod-to-game save progress overlay. Choices save per instance and travel with `.cwpack` exports.
  * Includes a live-validated **Edit mod.ini…** editor and quick **Open mod folder** shortcut in the right-click menu.
* **Priority & Load Order:** Reorder mods with priority arrows, `Ctrl+Up` / `Ctrl+Down`, or right-click actions (`Move to top` / `Move to bottom`). Deployed mods receive numeric prefixes so Unreal Engine always loads your highest-priority mods last to win conflicts (toggleable in **Settings → Mod folders**).
* **Locres Text Merging & Text Changer:**
  * Automatically merges mod `.json` text overrides into `~mods/zzzLocresMod/!LocresMod_P.pak` in load-order priority using base `<language>/Game.locres` files.
  * Includes a built-in **Text Changer** page to search base game strings (with case-sensitive filtering), edit or find-and-replace translations by language, export `.json`, or save directly as an instance mod.
* **UAsset Editor & Animation Swapper:**
  * **UAsset Editor:** Inspect and edit cooked `.uasset` package headers, Name Maps (with search and find/replace), Import/Export tables, and raw Export Data hex/bytes, with automatic UE4/UE5 layout detection and JSON export/import.
  * **Animation Swapper:** Automates Animation Blueprint (`ABP_*_Driver`, `ABP_MenuDriver_*`, `ABP_*_SceneDriver`) retargeting across AI skins and custom character names, skeleton selection or `--keep-model`, `02_Union` → `01_Union` path rewrites, batch `AS_*.uasset` renaming rules, reusable JSON presets, and optional packing via `retoc.exe`.

### Built-In Audio & Media Previews
* **Inline Sound & Voice Player:** Browse *Sounds & voice lines* in **Discover** or select individual voice files on a mod's **Files** tab (tracking updates per file). Play preview clips right inside the app with a spring-animated play/pause button, live equalizer, circular progress ring, seek bar, and volume control.
* **Embedded Video Previews:** Watch linked YouTube mod showcases directly on a mod's **Videos** tab (via QtWebEngine) or open them externally in your browser.

### Sleek UI, Themes & Motion Customization
* **Rescalable & window-fit layout:** Scale every button, switch, input, and font uniformly (`60–250%`), zoom anywhere with `Ctrl +` / `Ctrl -` / `Ctrl 0`, or enable **Fit Home and Library to the window** for paginated card grids (`◀ 1 / 3 ▶`) with customizable card width and height sliders.
* **20 Themes & Animated Backdrops:** Switch between **Light**, **Dark**, and **OLED** modes across 20 themes—including *CrossWorlds*, *Blue Star*, *Homebrew*, *Material You*, *Pip-Boy*, *Sakura*, *Midnight*, *Ocean*, *Sunset*, and *Mono*—paired with optional animated backgrounds such as *Homebrew time-of-day bubbles & waves*, *Terminal rain*, *Thunderstorm*, *Liquid glass blobs*, *Retro grid*, and *CRT scanlines*.
* **Animation Gallery & Tunable Physics:**
  * Choose from 9 spring presets (*Snappy*, *Smooth*, *Bouncy*, *Playful*, *Gentle*, *Heavy*, *Molasses*, *Instant*, or *Custom* stiffness/damping/mass) with a live curve, overshoot, and settle-time visualizer.
  * Customize page/tab/button transitions, card entrance effects, hover spotlights and border beams, 28 loading animations, liquid progress gauges, notification styles (*Toast*, *Xbox*, *Achievement*), icon sets (*Lucide*, *Tabler*, *Phosphor*, *Material Symbols*) with hover/click micro-animations, bundled Fontsource fonts (*Inter*, *JetBrains Mono*, *Rubik*, *Nunito*, *Space Grotesk*, *Orbitron*), a customizable **Play** button, and a skippable CRT boot screen.
  * Test and apply every feel, loader, transition, and notification live inside **Settings → Open animation gallery**, or toggle **Reduce motion** at any time.
* **Archive Tools & Smart Warnings:** Auto-detects or lets you configure `7-Zip`, `WinRAR`/`UnRAR`, and `bsdtar` paths in **Settings → Archives**, and lets you hide, ignore, or inspect non-critical download, launch, and text-change warnings in **Settings → Warnings**.

---

## Getting Started

### Windows
1. Install **Python 3.10+** from [python.org](https://www.python.org/downloads/) and check **Add python.exe to PATH**.
2. Double-click **`run_crossworlds.bat`** — the first run sets up an isolated virtual environment and installs PySide6 (~150 MB).
3. *(Optional)* Run **`build.bat`** to compile standalone executables into `dist\BluestarManager2.exe` and `dist\tf2mm.exe`.
4. *(Optional)* Install [7-Zip](https://www.7-zip.org) or WinRAR/UnRAR for `.7z` and `.rar` archives if not already auto-detected.

### Linux
| Method | Command | Notes |
|---|---|---|
| **From source** | `./run_bluestar.sh` | Sets up `.venv` on first run; requires `python3` and `python3-venv` |
| **Standalone build** | `./build_linux.sh` | Outputs `dist/BluestarManager2` and `dist/tf2mm` |
| **Flatpak** | `flatpak/build_flatpak.sh crossworlds [--bundle]` | Installs to your app menu (`flatpak run io.github.tf2mm.BluestarManager2`); bundles `7zz` and accesses home, `/run/media`, `/mnt`, and Flatpak Steam |

Steam libraries across standard, Flatpak, and Snap installations are detected automatically, and CrossWorlds runs through Proton using `UNION/Content/Paks/~mods` inside the game directory.

---

## CLI Usage

```bash
run_crossworlds.bat instances                                  # list instances (* = applied)
run_crossworlds.bat create "Custom Roster"
run_crossworlds.bat install 624953                             # install by GameBanana ID or URL
run_crossworlds.bat install 111 222 333 -i "Custom Roster"     # parallel batch install
run_crossworlds.bat search announcer --sounds                  # search Sounds & voice lines
run_crossworlds.bat links mylinks.txt                          # batch install/update from a link list
run_crossworlds.bat scan D:\Downloads --add                    # scan a folder for .pak sets and add them
run_crossworlds.bat modsdir --set "E:\MyMods"                  # set a custom mods directory
run_crossworlds.bat list -i "Custom Roster"
run_crossworlds.bat disable "voice pack"                       # toggle mods on the applied instance
run_crossworlds.bat freeze "sonic skin"                        # lock a mod against batch updates
run_crossworlds.bat check                                      # check all mods for updates
run_crossworlds.bat update --all                               # batch update all unfrozen mods
run_crossworlds.bat order "sonic skin" --top                   # adjust mod load priority
run_crossworlds.bat play "Custom Roster"                       # apply instance and launch game
run_crossworlds.bat vanilla                                    # temporarily remove managed mods
run_crossworlds.bat export "Custom Roster" roster.cwpack
run_crossworlds.bat import roster.cwpack
tf2mm uasset FILE [--names|--imports|--exports|--replace OLD NEW|--json OUT]
tf2mm --game crossworlds animswap FILES... -t AiEgp -t AiMet --skeleton eggpawn -o out [--preset p.json]
```

---

## Storage & Project Layout

* **Database & cache:** `%APPDATA%\TF2ModManager\app.db` (SQLite database storing instances, content metadata, settings, and API cache)
* **Content store:** Stored alongside the game directory so hard links work instantaneously; movable in **Settings → Storage**, with unused-file cleanup
* **Active game folder:** `SonicRacingCrossWorlds\UNION\Content\Paks\~mods` holds enabled mods from your applied instance plus any unmanaged `.pak` files

```text
crossworlds.py                 # Bluestar Manager 2 GUI entry point
tf2mm/
├── api/gamebanana.py          # GameBanana API v11 client
├── install/extract.py         # Archive extraction (zip/7z/rar) & layout detection
├── state/                     # SQLite DB, settings, cache, content store, instances, .cwpack
├── games.py                   # Sonic Racing: CrossWorlds game profile & paths
├── launcher.py                # Steam library detection & launch orchestration
├── cw/                        # mod.ini/desc.ini parser, .locres & .pak writer, CSS order engine
├── uasset/                    # .uasset reader/writer, Animation Swapper, retoc integration
├── blake3.py                  # BLAKE3 hashing for Custom CSS containers
├── cli.py                     # Command-line interface
└── ui/                        # PySide6 UI, audio/video players, themes, backdrops, springs, gallery
qt_material_icons/             # Bundled SVGIcon helper (MIT)
rrd_widgets/                   # Bundled Qt-RoastedDuck-Widgets (GPL-3.0)
tests/                         # Run via `python tools/run_tests.py` or `python -m unittest discover -s tests`
```

---

## Notes & License

* Close **Sonic Racing: CrossWorlds** before applying instances or modifying files in `~mods`.
* Some mods (such as ASI plugins, executables, or UE4SS scripts) require manual placement outside `~mods`; the app will notify you if a download contains no `.pak` sets.
* **License:** Licensed under **GPL-3.0** (see [LICENSE](LICENSE)). See [NOTICE.md](NOTICE.md) for third-party attributions and licenses. Not affiliated with SEGA, Sonic Team, or GameBanana.
"# Bluestar-Manager-2" 
