"""Read folders for mod files that are already on disk.

* .pak sets (Foo_P.pak + Foo_P.ucas + Foo_P.utoc [+ .sig])
* .zip / .7z / .rar archives
* whole mod folders (with a mod.ini / mod.json / desc.ini)

Each find can be added to an instance like any other mod.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import games
from .install.extract import NESTED_ARCHIVE_EXTS

SKIP_DIRS = {"__macosx", "$recycle.bin", "system volume information", "node_modules", ".git"}
MAX_FILES = 200_000


@dataclass
class LocalMod:
    key: str              # stable id: lower-case path of the main file
    name: str             # what to call it
    kind: str             # "pak" | "archive" | "folder"
    files: list[Path]
    folder: Path
    size: int = 0
    mtime: float = 0.0
    in_mods_dir: bool = False
    parts: list[str] = field(default_factory=list)  # extensions present, e.g. ["pak", "ucas", "utoc"]
    incomplete: bool = False                         # (folders) one of the .pak sets inside is incomplete
    sets: int = 0                                    # (folders) how many .pak sets are inside

    @property
    def complete(self) -> bool:
        """A .pak set that has .ucas but no .utoc (or the reverse) won't load."""
        if self.kind == "folder":
            return not self.incomplete
        if self.kind != "pak":
            return True
        has = set(self.parts)
        return "pak" in has and (("ucas" in has) == ("utoc" in has))


def _walk_tops(folders: Iterable[Path], skip: set[Path], stop: Optional[Callable[[], bool]] = None):
    """(scan root, file) for every file under the folders."""
    seen = 0
    for top in folders:
        top = Path(top)
        if not top.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            here = Path(dirpath)
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")
                           and (here / d).resolve() not in skip]
            for f in filenames:
                seen += 1
                if seen > MAX_FILES or (stop and stop()):
                    return
                yield top, here / f


def _walk(folders: Iterable[Path], skip: set[Path], stop: Optional[Callable[[], bool]] = None):
    for _top, p in _walk_tops(folders, skip, stop):
        yield p


MOD_MARKERS = {"mod.ini", "mod.json", "desc.ini"}              # Blue Star mod folders


def mod_folder(folder: Path, top: Path, markers: dict[Path, bool]) -> Optional[Path]:
    """The mod folder a find belongs to: the nearest folder (below the scanned folder) with a mod.ini /
    mod.json / desc.ini, otherwise the first folder below the scanned one. None if it sits right in it."""
    try:
        rel = folder.relative_to(top)
    except ValueError:
        return None
    if not rel.parts:
        return None
    here = folder
    while here != top and top in here.parents:
        if markers.get(here):
            return here
        here = here.parent
    return top / rel.parts[0]


def scan(folders: Iterable[Path], mods_dir: Optional[Path] = None, skip: Iterable[Path] = (),
         include_archives: bool = True, stop: Optional[Callable[[], bool]] = None,
         by_folder: bool = False) -> list[LocalMod]:
    """Find mods on disk. by_folder=True lists whole mod folders (with everything in them, mod.ini
    included) instead of the separate .pak sets inside them."""
    skip_set = {Path(p).resolve() for p in skip if p}
    mods_res = mods_dir.resolve() if mods_dir and mods_dir.exists() else None
    groups: dict[tuple[Path, str, str], list[Path]] = {}
    tops: dict[tuple[Path, str, str], Path] = {}
    markers: dict[Path, bool] = {}
    for top, p in _walk_tops(folders, skip_set, stop):
        ext = p.suffix.lower()
        low = p.name.lower()
        if low in MOD_MARKERS:
            markers[p.parent] = True
        key = None
        if ext in games.PAK_EXTS:
            key = (p.parent, "pak", games.pak_group(p.name))
        elif include_archives and ext in NESTED_ARCHIVE_EXTS:
            key = (p.parent, "archive", low)
        if key is not None:
            groups.setdefault(key, []).append(p)
            tops.setdefault(key, top)
    if by_folder:
        return _by_folder(groups, tops, markers, mods_res)

    out: list[LocalMod] = []
    for (folder, kind, stem), files in groups.items():
        files.sort(key=lambda f: f.name.lower())
        if kind == "pak" and not any(f.suffix.lower() == ".pak" for f in files):
            continue  # .ucas/.utoc leftovers without their .pak
        main = next((f for f in files if f.suffix.lower() == ".pak"), files[0])
        try:
            stats = [f.stat() for f in files]
        except OSError:
            continue
        name = main.stem
        try:
            in_mods = bool(mods_res) and (folder.resolve() == mods_res or mods_res in folder.resolve().parents)
        except OSError:
            in_mods = False
        out.append(LocalMod(
            key=str(main).lower(), name=name, kind=kind, files=files, folder=folder,
            size=sum(s.st_size for s in stats), mtime=max(s.st_mtime for s in stats),
            in_mods_dir=in_mods, parts=sorted({f.suffix.lower().lstrip(".") for f in files}),
        ))
    out.sort(key=lambda m: m.name.lower())
    return out


def _in_mods(folder: Path, mods_res: Optional[Path]) -> bool:
    try:
        return bool(mods_res) and (folder.resolve() == mods_res or mods_res in folder.resolve().parents)
    except OSError:
        return False


def _by_folder(groups, tops, markers, mods_res) -> list[LocalMod]:
    """Fold the finds into their mod folders; finds sitting right in a scanned folder stay as they are."""
    folders: dict[Path, dict] = {}
    singles: dict = {}
    for key, files in groups.items():
        folder, kind, _stem = key
        top = tops[key]
        mf = None if kind == "archive" else mod_folder(folder, top, markers)
        if mf is None or (mods_res is not None and mf.resolve() == mods_res):
            singles[key] = files
            continue
        entry = folders.setdefault(mf, {"sets": 0, "incomplete": False})
        if kind == "pak":
            has = {f.suffix.lower() for f in files}
            if ".pak" not in has:
                continue
            entry["sets"] += 1
            if (".ucas" in has) != (".utoc" in has):
                entry["incomplete"] = True
        else:
            entry["sets"] += 1
    out = []
    for key, files in singles.items():
        out += _make_sets({key: files}, mods_res)
    for folder, info in folders.items():
        all_files, exts = [], set()
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for n in filenames:
                all_files.append(Path(dirpath) / n)
                low = n.lower()
                if low in MOD_MARKERS:
                    exts.add(low)
                elif Path(n).suffix.lower().lstrip(".") in ("pak", "ucas", "utoc", "sig"):
                    exts.add(Path(n).suffix.lower().lstrip("."))
            if len(all_files) > 20_000:
                break
        if not all_files:
            continue
        try:
            stats = [f.stat() for f in all_files]
        except OSError:
            continue
        out.append(LocalMod(
            key=str(folder).lower() + os.sep, name=folder.name, kind="folder", files=all_files, folder=folder,
            size=sum(s.st_size for s in stats), mtime=max(s.st_mtime for s in stats),
            in_mods_dir=_in_mods(folder, mods_res), parts=sorted(exts), incomplete=info["incomplete"],
            sets=info["sets"],
        ))
    out.sort(key=lambda m: m.name.lower())
    return out


def _make_sets(groups, mods_res) -> list[LocalMod]:
    out: list[LocalMod] = []
    for (folder, kind, stem), files in groups.items():
        files.sort(key=lambda f: f.name.lower())
        if kind == "pak" and not any(f.suffix.lower() == ".pak" for f in files):
            continue
        main = next((f for f in files if f.suffix.lower() == ".pak"), files[0])
        try:
            stats = [f.stat() for f in files]
        except OSError:
            continue
        name = main.stem
        out.append(LocalMod(
            key=str(main).lower(), name=name, kind=kind, files=files, folder=folder,
            size=sum(s.st_size for s in stats), mtime=max(s.st_mtime for s in stats),
            in_mods_dir=_in_mods(folder, mods_res), parts=sorted({f.suffix.lower().lstrip(".") for f in files}),
        ))
    return out


SORTS: dict[str, Callable[[LocalMod], object]] = {
    "Name": lambda m: m.name.lower(),
    "Newest first": lambda m: -m.mtime,
    "Oldest first": lambda m: m.mtime,
    "Largest first": lambda m: -m.size,
    "Folder": lambda m: (str(m.folder).lower(), m.name.lower()),
    "Type": lambda m: (m.kind, m.name.lower()),
}
