"""The game profile: where Sonic Racing: CrossWorlds is, where its mods go, how a download is laid out,
and how it's launched. crossworlds.py calls `set_active("crossworlds")` before creating `State`.
"""
from __future__ import annotations

import os
import shutil
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

from .install import extract


@dataclass(frozen=True)
class GameProfile:
    key: str
    name: str                     # "Sonic Racing: CrossWorlds"
    short: str                    # "CrossWorlds"
    app_name: str                 # window title / data folder name
    gb_game_id: int
    steam_app_id: int
    install_dir: str              # default folder under steamapps/common
    mods_rel: tuple[str, ...]     # mods folder, relative to the game root
    mods_label: str               # how the UI names the mods folder
    store_rel: tuple[str, ...]    # default content store, relative to the game root (same drive => hard links)
    marker: tuple[str, ...]       # a path that proves a folder is this game
    processes: tuple[str, ...]    # executable names that mean "the game is running"
    accent: dict = field(default_factory=dict)
    ignored: frozenset = frozenset()
    plan: Optional[Callable] = None       # (extracted folder, mod name) -> [(source, entry name)]
    group_key: Optional[Callable] = None  # file name -> the set it belongs to (Foo_P.pak/.ucas/.utoc)
    nothing_found: str = ""
    folder_hint: str = ""
    sound_note: str = ""
    launch_note: str = ""
    pack_ext: str = ".cwpack"
    title: str = ""               # the app's display name (window title, About); "" = "<short> Mod Manager"
    ue_project: str = ""          # Unreal project folder (UNION for CrossWorlds) - turns on the .uasset tools
    later_wins: bool = True       # load order: the alphabetically LATER mod overrides (UE ~mods)

    # ---- paths ---------------------------------------------------------- #
    def is_valid(self, root: Path) -> bool:
        return root.joinpath(*self.marker).exists()

    def normalize(self, p) -> Optional[Path]:
        """Accept the game folder or (for convenience) a folder inside it."""
        if not p:
            return None
        path = Path(p).expanduser()
        for candidate in (path, *path.parents[:4]):
            if self.is_valid(candidate):
                return candidate
        return None

    def mods_dir(self, root: Path) -> Path:
        return root.joinpath(*self.mods_rel)

    def store_dir(self, root: Path) -> Path:
        return root.joinpath(*self.store_rel)

    # ---- steam ---------------------------------------------------------- #
    def find_install(self) -> Optional[Path]:
        from .launcher import find_steam_app

        return find_steam_app(self.steam_app_id, self.install_dir, self.is_valid)

    def is_running(self) -> bool:
        names = {p.lower() for p in self.processes}
        try:
            if os.name == "nt":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                     timeout=10, creationflags=flags).stdout.lower()
                return any(f'"{n}"' in out for n in names if n.endswith(".exe"))
            cmd = ["ps", "-A", "-o", "comm="]
            if Path("/.flatpak-info").exists() and shutil.which("flatpak-spawn"):
                cmd = ["flatpak-spawn", "--host"] + cmd      # inside the Flatpak sandbox: ask the real system
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
            # Linux truncates process names to 15 characters ("tf_linux64" fits, longer .exe names under
            # Proton don't), so compare on that length too
            seen = {line.strip().lower() for line in out.splitlines()}
            return any(n in seen or n[:15] in seen for n in names)
        except (OSError, subprocess.SubprocessError):
            return False

    def launch(self, launch_args: str = "") -> None:
        from .util import open_path

        args = launch_args.strip()
        if args:
            open_path(f"steam://run/{self.steam_app_id}//{quote(args)}/")
        else:
            open_path(f"steam://rungameid/{self.steam_app_id}")


# --------------------------------------------------------------------------- #
# Unreal Engine (.pak / .ucas / .utoc) layout - Sonic Racing: CrossWorlds
# --------------------------------------------------------------------------- #
PAK_EXTS = (".pak", ".ucas", ".utoc", ".sig")


def pak_group(name: str) -> str:
    """All files of one UE mod share a stem: Foo_P.pak / Foo_P.ucas / Foo_P.utoc."""
    low = name.lower()
    for ext in PAK_EXTS:
        if low.endswith(ext):
            return low[: -len(ext)]
    return low


def plan_paks(root: Path, mod_name: str, _depth: int = 0) -> list[tuple[Path, str]]:
    """Every pak set in the download goes straight into ~mods.

    If the same file name appears in several folders, the download holds
    alternative versions (e.g. "Blue" / "Red"). Only the first folder's copy is
    used, since loading both would make them fight. Pick a different version by
    installing that file from the mod's Files tab, or from a local file.
    """
    from .cw import modini

    # Blue Star style mods (a folder with a mod.ini, or the older desc.ini option folders) are kept whole,
    # so their [Config:…] options can be switched later; only the chosen options' files get deployed.
    roots = _modini_roots(root)
    if roots:
        plan: list[tuple[Path, str]] = []
        taken: set[str] = set()
        for r in roots:
            ini = modini.load(r)
            name = modini.slug(r.name if r != root else (ini.name if ini and ini.has_ini else mod_name))
            n, final = 2, name
            while final.lower() in taken:
                final = f"{name}_{n}"
                n += 1
            taken.add(final.lower())
            plan.append((r, final))
        loose = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in PAK_EXTS
                 and not any(r in p.parents for r in roots) and "__MACOSX" not in p.parts]
        for p in loose:  # stray pak sets outside the mod folders still go in, as before
            nm = extract.clean_entry_name(p.name, extract.slugify(mod_name) + p.suffix.lower())
            if nm.lower() not in taken:
                taken.add(nm.lower())
                plan.append((p, nm))
        return plan

    files = sorted(
        (p for p in root.rglob("*")
         if p.is_file() and p.suffix.lower() in PAK_EXTS and "__MACOSX" not in p.parts),
        key=lambda p: (len(p.relative_to(root).parts), str(p).lower()),
    )
    if not files and _depth < 2:
        nested = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in extract.NESTED_ARCHIVE_EXTS]
        for i, arc in enumerate(nested):
            extract.extract_archive(arc, root / f"__nested_{i}")
            arc.unlink()
        if nested:
            return plan_paks(root, mod_name, _depth + 1)
    chosen: dict[str, Path] = {}      # group -> folder that supplies it
    plan: list[tuple[Path, str]] = []
    taken: set[str] = set()
    for p in files:
        g = pak_group(p.name)
        if g in chosen and chosen[g] != p.parent:
            continue  # an alternative version of a set we already have
        chosen.setdefault(g, p.parent)
        name = extract.clean_entry_name(p.name, extract.slugify(mod_name) + p.suffix.lower())
        if name.lower() in taken:
            continue
        taken.add(name.lower())
        plan.append((p, name))
    if plan and not any(n.lower().endswith(".pak") for _, n in plan):
        return []  # .ucas/.utoc without a .pak can't load
    return plan


def _modini_roots(root: Path) -> list[Path]:
    """Folders holding a mod.ini (outermost first, none nested in another); else the desc.ini layout's root."""
    inis = sorted((p.parent for p in root.rglob("*") if p.is_file() and p.name.lower() == "mod.ini"
                   and "__MACOSX" not in p.parts), key=lambda p: (len(p.parts), str(p).lower()))
    roots: list[Path] = []
    for d in inis:
        if not any(r == d or r in d.parents for r in roots):
            roots.append(d)
    texts = sorted((p.parent for p in root.rglob("*") if p.is_file() and p.name.lower() == "mod.json"
                    and "__MACOSX" not in p.parts), key=lambda p: (len(p.parts), str(p).lower()))
    for d in texts:  # mod.json text mods without a mod.ini
        if not any(r == d or r in d.parents or d in r.parents for r in roots):
            roots.append(d)
    if roots:
        return roots
    descs = [p.parent for p in root.rglob("*") if p.is_file() and p.name.lower() == "desc.ini"]
    if descs:
        # the mod folder is the one above the option folders: the top-most folder that contains them all
        top = root
        kids = [c for c in root.iterdir() if c.is_dir() and c.name != "__MACOSX"]
        if len(kids) == 1 and all(kids[0] in d.parents or kids[0] == d for d in descs) and \
                not any(d == kids[0] for d in descs):
            top = kids[0]
        return [top]
    return []


PAK_NOTHING_FOUND = (
    "Couldn't find any .pak mod files in this download.\n"
    "Sonic Racing: CrossWorlds mods are .pak files (often with matching .ucas and .utoc files). "
    "This one may be a tool, a plugin or something that needs manual setup - check the mod's page."
)


# --------------------------------------------------------------------------- #
# profiles
# --------------------------------------------------------------------------- #
CROSSWORLDS = GameProfile(
    key="crossworlds", name="Sonic Racing: CrossWorlds", short="CrossWorlds", app_name="CrossWorldsModManager",
    title="Bluestar Manager 2",
    gb_game_id=21640, steam_app_id=2486820, install_dir="SonicRacingCrossWorlds",
    mods_rel=("UNION", "Content", "Paks", "~mods"), mods_label="~mods",
    store_rel=(".crossworlds_mm_store",),
    marker=("UNION", "Content", "Paks"),
    processes=("SonicRacingCrossWorlds.exe", "UNION-Win64-Shipping.exe", "UNION.exe"),
    accent=dict(brand="#2f7bff", brand_hover="#4d8fff", brand_fg="#ffffff", orange="#ffd23f"),
    ignored=frozenset(),
    plan=plan_paks, group_key=pak_group, nothing_found=PAK_NOTHING_FOUND,
    folder_hint="…\\Steam\\steamapps\\common\\SonicRacingCrossWorlds",
    sound_note="Sound and voice mods for CrossWorlds come as .pak files too, and install the same way.",
    launch_note="Passed to the game through Steam",
    pack_ext=".cwpack",
    ue_project="UNION",
    later_wins=True,
)

PROFILES = {p.key: p for p in (CROSSWORLDS,)}
_active: GameProfile = CROSSWORLDS


def active() -> GameProfile:
    return _active


def get(key: str = "crossworlds") -> GameProfile:
    return PROFILES[key]


def set_active(key: str = "crossworlds") -> GameProfile:
    global _active
    _active = PROFILES[key]
    os.environ["BLUESTAR_GAME"] = key
    return _active


def _guard_names() -> None:  # profile keys are used in env vars and file names
    for k in PROFILES:
        assert re.fullmatch(r"[a-z0-9]+", k), k


_guard_names()
