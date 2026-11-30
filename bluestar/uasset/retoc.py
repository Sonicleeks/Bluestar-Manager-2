"""Optional hand-off to retoc (https://github.com/trumank/retoc) to pack edited .uasset/.uexp files.

UE5 games like CrossWorlds load mods as IoStore containers (.utoc + .ucas + a small .pak). UAssetGUI
ships retoc for the same reason. This app doesn't bundle it: point Settings at retoc.exe (or put it on
PATH) and the Animation Swapper can pack its output straight into a mod you can install.

    retoc [extra args] to-zen --version UE5_4 <folder with UNION/Content/...> <out>/<Name>_P.utoc
"""
from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Optional

VERSIONS = ["UE5_0", "UE5_1", "UE5_2", "UE5_3", "UE5_4", "UE5_5", "UE5_6", "UE5_7"]


class RetocError(Exception):
    pass


def find(configured: str = "") -> Optional[Path]:
    if configured and Path(configured).is_file():
        return Path(configured)
    for name in ("retoc", "retoc.exe", "retoc_cli", "retoc_cli.exe"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def version_from_engines(engines: list[str]) -> str:
    """'UE5_4' style from the engine guesses of a .uasset (the newest that matches)."""
    for e in reversed(engines or []):
        if e.startswith("UE5."):
            return "UE5_" + e.split(".")[1]
    return ""


def pack_command(exe: Path, stage_dir: Path, out_utoc: Path, version: str, extra: str = "") -> list[str]:
    if version not in VERSIONS:
        raise RetocError(f"Pick the game's engine version for retoc (one of {', '.join(VERSIONS)})")
    return [str(exe), *shlex.split(extra or "", posix=False), "to-zen", "--version", version,
            str(stage_dir), str(out_utoc)]


def pack(exe: Path, stage_dir: Path, out_dir: Path, mod_name: str, version: str, extra: str = "",
         timeout: int = 600) -> list[Path]:
    """Pack `stage_dir` into <out_dir>/<mod_name>_P.utoc (+ .ucas/.pak). Returns the files made."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = mod_name if mod_name.endswith("_P") else f"{mod_name}_P"
    out_utoc = out_dir / f"{stem}.utoc"
    cmd = pack_command(Path(exe), Path(stage_dir), out_utoc, version, extra)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RetocError(f"Couldn't run retoc: {e}") from e
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
        raise RetocError("retoc failed:\n" + "\n".join(msg))
    made = [p for p in (out_dir / f"{stem}{ext}" for ext in (".utoc", ".ucas", ".pak")) if p.exists()]
    if not made:
        raise RetocError("retoc finished but no .utoc/.ucas/.pak files were written")
    return made
