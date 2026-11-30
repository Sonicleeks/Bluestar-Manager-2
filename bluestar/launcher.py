"""Steam helpers: find installed games, launch them, check if they're running."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Callable, Optional

from . import games


_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|(\{)|(\})|(//[^\n]*)|([^\s{}"]+)')


def parse_vdf(text: str) -> dict:
    """Parse Steam KeyValues text (libraryfolders.vdf, appmanifest .acf)."""
    stack: list[dict] = [{}]
    key: Optional[str] = None
    for m in _TOKEN.finditer(text):
        quoted, open_b, close_b, comment, bare = m.groups()
        if comment is not None:
            continue
        if open_b:
            child: dict = {}
            if key is not None:
                stack[-1][key] = child
            stack.append(child)
            key = None
        elif close_b:
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            tok = quoted.replace("\\\\", "\\").replace('\\"', '"') if quoted is not None else bare
            if key is None:
                key = tok
            else:
                stack[-1][key] = tok
                key = None
    return stack[0]


def _lower_keys(d) -> dict:
    return {str(k).lower(): v for k, v in d.items()} if isinstance(d, dict) else {}


def steam_roots() -> list[Path]:
    roots: list[Path] = []
    if os.name == "nt":
        try:
            import winreg

            for hive, sub, val in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        roots.append(Path(winreg.QueryValueEx(k, val)[0]))
                except OSError:
                    pass
        except ImportError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                roots.append(Path(os.environ[env]) / "Steam")
    elif sys.platform == "darwin":
        roots.append(Path.home() / "Library" / "Application Support" / "Steam")
    else:
        home = Path.home()
        roots += [
            home / ".steam" / "steam",
            home / ".local" / "share" / "Steam",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
            home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
        ]
    seen, out = set(), []
    for r in roots:
        try:
            key = str(r.resolve()).lower()
        except OSError:
            continue
        if key not in seen and r.is_dir():
            seen.add(key)
            out.append(r)
    return out


def library_folders(steam_root: Path) -> list[Path]:
    libs = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    try:
        data = parse_vdf(vdf.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return libs
    top = _lower_keys(data).get("libraryfolders") or {}
    for k, v in (top.items() if isinstance(top, dict) else []):
        if isinstance(v, dict):          # new format: "0" { "path" "D:\\Steam" ... }
            p = _lower_keys(v).get("path")
        elif str(k).isdigit():           # old format: "1" "D:\\Steam"
            p = v
        else:
            p = None
        if p:
            libs.append(Path(p))
    return libs


def find_steam_app(app_id: int, default_dir: str, is_valid: Callable[[Path], bool]) -> Optional[Path]:
    """Find a Steam game's folder in any Steam library."""
    for root in steam_roots():
        for lib in library_folders(root):
            install_dir = default_dir
            acf = lib / "steamapps" / f"appmanifest_{app_id}.acf"
            if acf.is_file():
                try:
                    state = _lower_keys(_lower_keys(parse_vdf(acf.read_text("utf-8", "replace"))).get("appstate"))
                    install_dir = state.get("installdir") or install_dir
                except OSError:
                    pass
            game = lib / "steamapps" / "common" / install_dir
            if is_valid(game):
                return game
    return None


# ---- the active game (see games.py); tests patch these names ---------------- #
def normalize_game_path(p) -> Optional[Path]:
    return games.active().normalize(p)


def find_game() -> Optional[Path]:
    return games.active().find_install()


def is_game_running() -> bool:
    return games.active().is_running()


def launch_game(launch_args: str = "") -> None:
    games.active().launch(launch_args)
