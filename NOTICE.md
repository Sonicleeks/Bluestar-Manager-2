<p align="center">
  <img src="BSM2.jpg" alt="Bluestar Manager 2 Logo" width="180" />
</p>

# Bluestar Manager 2 — Notice & Setup Guide

Mod manager for **Sonic Racing: CrossWorlds** with visual character slot ordering, inline media previews, parallel batch updates, and `mod.ini` configuration.

## Platform & Feature Support

| Target / Feature | Supported | Notes | 
| ----- | ----- | ----- | 
| **Windows (Steam)** | ✅ | Standard, custom, and secondary Steam library folders | 
| **Linux (Steam / Proton)** | ✅ | Native Steam, Flatpak Steam, Snap Steam, and Flatpak sandbox | 
| **`mod.ini` / `desc.ini` Support** | ✅ | `[Main]`, `[Config:Group]`, `[Files]`, and `Type = LogicMod` | 
| **Locres Text Merging** | ✅ | Automatic merge into `~mods/zzzLocresMod/!LocresMod_P.pak` | 
| **CSS Order & Portraits** | ✅ | Visual roster grid reordering, custom portraits, and Custom CSS builds | 
| **ASI / UE4SS / Loose Executables** | ⚠️ | Not auto-installed; follow the mod author's manual instructions | 

> ⚠️ **Important Setup Notes** ⚠️
>
> * **Close the game first:** Always close **Sonic Racing: CrossWorlds** before applying instances, reordering mods, or modifying `~mods`.
>
> * **NTFS for instant switching:** Switching instances uses hard links on NTFS drives for instant swaps. On exFAT/FAT32 drives, files are copied automatically (which works, though slower).
>
> * **Base text for Locres:** Text merging and **Text Changer** require `<language>/Game.locres` (auto-detected if already extracted or set manually in **Settings → Text changes**).

## Requirements & Installation

1. **Sonic Racing: CrossWorlds** installed via Steam (launched at least once so the `UNION\Content\Paks` folder structure exists).

2. Confirm your game mod directory resolves to the expected layout:

   * `SonicRacingCrossWorlds\`

     * `UNION\`

       * `Content\`

         * `Paks\`

           * `~mods\` *(created automatically)*

           * `LogicMods\` *(created automatically for `Type = LogicMod` mods)*

3. **Running from source (Windows / Linux):**

   1. Install **Python 3.10+** (on Windows, check **Add python.exe to PATH**).

   2. Run **`run_crossworlds.bat`** (Windows) or **`./run_bluestar.sh`** (Linux) to set up the virtual environment and launch the app.

   3. *(Optional)* Run **`build.bat`** or **`./build_linux.sh`** to build standalone binaries (`BluestarManager2.exe` / `BluestarManager2`).

4. **Archive extraction (`.7z` / `.rar`):**

   * Install [7-Zip](https://www.7-zip.org) or WinRAR/UnRAR (`7zip` or `p7zip-full` on Linux). The app detects them automatically, or you can specify custom paths in **Settings → Archives**.

## Third-Party Attributions

* **Fontsource Fonts**
* **7-Zip (`7zz` 24.09)**
* **UAssetGUI & UAssetAPI**
* **BLAKE3 Specification**
* **retoc**
* **Motion**

## Disclaimer

Mod metadata and downloads are provided by **GameBanana**. **Bluestar Manager 2** is an independent community project and is not affiliated with SEGA, Sonic Team, GameBanana, or any of the upstream projects listed above.