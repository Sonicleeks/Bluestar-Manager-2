"""In-game text changes for CrossWorlds, in Blue Star Manager's .json formats.

A mod changes text with .json files anywhere in its folder (mod.json next to mod.ini for always-on changes,
or files switched by [Files] options). Three layouts are understood, as in Blue Star:

  [ {"Language": "en", "Namespace": "DB_CharacterName", "Key": "chara12001", "Value": "Classic"} , … ]
  {"Language": "en", "Namespace": "…", "Key": "…", "Value": "…"}                       (one change)
  {"en": {"strings": {"DB_CharacterName": [ {"Key": "chara12001", "Value": "…"} ]}}}

Merging: mods higher in the list win (later mods are applied first, earlier ones over them). Each language's
changes are written over that language's base Game.locres, and the results are packed into
~mods/zzzLocresMod/!LocresMod_P.pak - the name Blue Star uses, so the two never stack two text paks.
Only entries that exist in the base text are changed (also as in Blue Star).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from .locres import Locres, LocresError
from .pak import write_pak

LANGUAGES = ["en", "fr", "it", "de", "es", "es-US", "ru", "ja", "ko", "zh-Hans", "zh-Hant", "pt", "pl", "th"]
LOC_DIR = "UNION/Content/Localization/Game"
PAK_FOLDER = "zzzLocresMod"
PAK_NAME = "!LocresMod_P.pak"
OLD_PAKS = ("LocresMod.pak", "ZZZ_LocresMod.pak", "!LocresMod.pak")

Changes = dict  # {lang: {namespace: {key: value}}}


class TextError(Exception):
    pass


@dataclass
class TextEntry:
    Language: str
    Namespace: str
    Key: str
    Value: str

    def as_dict(self) -> dict:
        return {"Language": self.Language, "Namespace": self.Namespace, "Key": self.Key, "Value": self.Value}


def _load_json(path: Path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return json.loads(raw.decode(enc))
        except (UnicodeDecodeError, ValueError):
            continue
    raise TextError(f"{Path(path).name} isn't valid JSON")


def parse_changes(obj) -> list[TextEntry]:
    """Text changes from any of the three accepted layouts. Unrelated JSON gives an empty list."""
    out: list[TextEntry] = []

    def one(d) -> None:
        if not isinstance(d, dict):
            return
        lang, ns, key, val = d.get("Language"), d.get("Namespace"), d.get("Key"), d.get("Value")
        if lang and ns and key and val is not None:
            out.append(TextEntry(str(lang), str(ns), str(key), str(val)))

    if isinstance(obj, list):
        for d in obj:
            one(d)
    elif isinstance(obj, dict):
        by_lang = [(k, v) for k, v in obj.items() if isinstance(v, dict) and isinstance(v.get("strings"), dict)]
        if by_lang:
            for lang, v in by_lang:
                for ns, arr in v["strings"].items():
                    for d in arr if isinstance(arr, list) else []:
                        if isinstance(d, dict) and d.get("Key") is not None and d.get("Value") is not None:
                            out.append(TextEntry(str(lang), str(ns), str(d["Key"]), str(d["Value"])))
        else:
            one(obj)
    return out


def read_changes_file(path: Path) -> list[TextEntry]:
    try:
        return parse_changes(_load_json(path))
    except TextError:
        return []


def write_changes_file(entries: Iterable[TextEntry], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([e.as_dict() for e in entries], indent=4, ensure_ascii=False), "utf-8")
    return path


def merge(mods: list[list[Path]]) -> Changes:
    """mods: for each enabled mod in list order, its enabled .json files. The first mod wins."""
    changes: Changes = {}
    for files in reversed(mods):
        for f in files:
            for e in read_changes_file(f):
                changes.setdefault(e.Language, {}).setdefault(e.Namespace, {})[e.Key] = e.Value
    return changes


# --------------------------------------------------------------------------- #
# base text (the game's own Game.locres per language)
# --------------------------------------------------------------------------- #
def blue_star_dirs() -> list[Path]:
    """Where Blue Star Manager keeps the base text it extracted, if it's installed (checked as candidates)."""
    out = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        out.append(Path(appdata) / "BlueStarManager")
    out.append(Path.home() / ".local" / "share" / "BlueStarManager")
    return out


def base_locres(base: Optional[Path], lang: str) -> Optional[Path]:
    """The base Game.locres for a language, from a folder laid out any of the usual ways."""
    if not base:
        return None
    base = Path(base)
    if base.is_file() and base.suffix.lower() == ".locres":
        return base if lang in ("en", base.parent.name) else None
    cands = [base / lang / "Game.locres",
             base / LOC_DIR / lang / "Game.locres",
             base / "Locres" / LOC_DIR / lang / "Game.locres",
             base / "Tools" / "Locres" / LOC_DIR / lang / "Game.locres",
             base / "Localization" / "Game" / lang / "Game.locres",
             base / "Content" / "Localization" / "Game" / lang / "Game.locres"]
    return next((c for c in cands if c.is_file()), None)


def available_languages(base: Optional[Path]) -> list[str]:
    return [lang for lang in LANGUAGES if base_locres(base, lang)]


# --------------------------------------------------------------------------- #
# building the pak
# --------------------------------------------------------------------------- #
@dataclass
class BuildResult:
    pak: Optional[Path]
    languages: list = field(default_factory=list)
    changed: int = 0
    missing: list = field(default_factory=list)       # (lang, ns, key) not in the base text
    no_base: list = field(default_factory=list)       # languages with changes but no base Game.locres


def build(changes: Changes, base: Optional[Path], out_pak: Path, repak: Optional[Path] = None) -> BuildResult:
    res = BuildResult(None)
    files: dict[str, bytes] = {}
    for lang, by_ns in sorted(changes.items()):
        src = base_locres(base, lang)
        if src is None:
            res.no_base.append(lang)
            continue
        try:
            loc = Locres.load(src)
        except (OSError, LocresError) as e:
            raise TextError(f"Couldn't read the base text for '{lang}' ({src}): {e}") from e
        n = 0
        for ns, keys in by_ns.items():
            for key, value in keys.items():
                if loc.set(ns, key, value):
                    n += 1
                else:
                    res.missing.append((lang, ns, key))
        files[f"{LOC_DIR}/{lang}/Game.locres"] = loc.to_bytes()
        res.languages.append(lang)
        res.changed += n
    if not files:
        return res
    out_pak = Path(out_pak)
    if repak and Path(repak).is_file():
        _pack_with_repak(Path(repak), files, out_pak)
    else:
        write_pak(files, out_pak)
    res.pak = out_pak
    return res


def _pack_with_repak(repak: Path, files: dict[str, bytes], out_pak: Path) -> None:
    """What Blue Star does: lay the files out in a folder and run `repak pack <folder> <out>`."""
    work = Path(tempfile.mkdtemp(prefix="locres_"))
    try:
        stage = work / "LocresMod"
        for rel, data in files.items():
            p = stage / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        out_pak.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run([str(repak), "pack", str(stage), str(out_pak)], capture_output=True, text=True,
                              timeout=300)
        if proc.returncode != 0 or not out_pak.is_file():
            raise TextError("repak failed: " + (proc.stderr or proc.stdout or "").strip()[-400:])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install(mods_dir: Path, pak: Optional[Path]) -> Optional[Path]:
    """Put the text pak in ~mods/zzzLocresMod (or remove it when there's nothing to change)."""
    mods_dir = Path(mods_dir)
    folder = mods_dir / PAK_FOLDER
    for old in OLD_PAKS:  # leftovers from Blue Star's older layouts would double up
        p = mods_dir / old
        if p.is_file():
            p.unlink()
    if pak is None:
        if folder.is_symlink() or folder.is_file():
            folder.unlink()
        elif folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        return None
    if folder.is_symlink() or folder.is_file():
        folder.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / PAK_NAME
    shutil.copy2(pak, dest)
    return dest
