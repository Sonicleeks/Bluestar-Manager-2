"""Content store (port of app-lib state/content_store).

Every download is extracted ONCE into  <store>/objects/<xx>/<hash>/payload/<entry>
and shared by every instance that uses it. Applying an instance links those
entries into the game's mods folder:

* binary files (.pak, .ucas, .utoc, audio ...) are hard-linked - instant and no
  extra disk space (falls back to copying when the store is on another drive);
* small text files people edit (mod.ini, .txt, .cfg, .json ...) are always
  copied, so an edit in the mods folder can never silently change the shared copy.

When something deployed was edited in the mods folder, `fork()` captures the edited
version as a new stored object for that one instance, so config tweaks survive
switching instances (Modrinth's "changed outside the app" handling).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..api import gamebanana as gb
from ..error import ContentError
from .. import games
from ..install.extract import extract_archive, safe_entry
from .db import Database

COPY_EXTS = {".txt", ".cfg", ".lst", ".json", ".ini", ".lua", ".xml", ".toml", ".yaml", ".yml"}


@dataclass
class StoredFile:
    id: str
    sha1: str
    size: int
    path: Path
    entries: list[str]
    source_name: str
    created: int

    def entry_path(self, name: str) -> Path:
        return self.path / "payload" / safe_entry(name)


# --------------------------------------------------------------------------- #
# filesystem helpers
# --------------------------------------------------------------------------- #
def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += (Path(dirpath) / f).stat().st_size
            except OSError:
                pass
    return total


def _on_rm_error(func, path, _exc):
    # Windows: read-only files can't be deleted until the flag is cleared
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def remove_path(p: Path) -> None:
    if p.is_symlink() or p.is_file():
        try:
            p.unlink()
        except PermissionError:
            os.chmod(p, stat.S_IWRITE)
            p.unlink()
    elif p.is_dir():
        if sys.version_info >= (3, 12):
            shutil.rmtree(p, onexc=_on_rm_error)
        else:
            shutil.rmtree(p, onerror=_on_rm_error)


def _candidate(name: str, n: int, is_file: bool) -> str:
    if n == 1:
        return name
    return f"{n}_{name}" if is_file else f"{name}_{n}"


def link_tree(src: Path, dst: Path) -> str:
    """Hard-link (or copy) src to dst. Returns 'hardlink', 'copy' or 'mixed'."""
    counts = {"link": 0, "copy": 0}
    can_link = [True]

    def place(s: Path, d: Path) -> None:
        if can_link[0] and s.suffix.lower() not in COPY_EXTS:
            try:
                os.link(s, d)
                counts["link"] += 1
                return
            except OSError:
                can_link[0] = False  # different drive / filesystem: stop trying
        shutil.copy2(s, d)
        counts["copy"] += 1

    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        place(src, dst)
    else:
        for dirpath, _dirs, files in os.walk(src):
            rel = Path(dirpath).relative_to(src)
            (dst / rel).mkdir(parents=True, exist_ok=True)
            for f in files:
                place(Path(dirpath) / f, dst / rel / f)
    if counts["copy"] == 0:
        return "hardlink"
    return "copy" if counts["link"] == 0 else "mixed"


def _same_file(a: Path, b: Path) -> bool:
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    if sa.st_ino and (sa.st_ino, sa.st_dev) == (sb.st_ino, sb.st_dev):
        return True
    return sa.st_size == sb.st_size and abs(sa.st_mtime - sb.st_mtime) < 2


def has_local_changes(stored_entry: Path, deployed: Path) -> bool:
    """True if `deployed` contains files that are new or different from the store.

    Files that were merely deleted don't count - there's nothing to keep.
    """
    if not deployed.exists():
        return False
    if stored_entry.is_file() or deployed.is_file():
        return not (stored_entry.is_file() and deployed.is_file() and _same_file(stored_entry, deployed))
    for dirpath, _dirs, files in os.walk(deployed):
        for f in files:
            d = Path(dirpath) / f
            s = stored_entry / d.relative_to(deployed)
            if not s.is_file() or not _same_file(s, d):
                return True
    return False


# --------------------------------------------------------------------------- #
# store
# --------------------------------------------------------------------------- #
class ContentStore:
    def __init__(self, db: Database, root: Path):
        self.db = db
        self.root = Path(root)
        self.objects = self.root / "objects"
        self.staging = self.root / "staging"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.staging.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _key_lock(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    @staticmethod
    def _object_rel(stored_id: str) -> str:
        digest = hashlib.sha1(stored_id.encode("utf-8")).hexdigest()
        return f"objects/{digest[:2]}/{digest}"

    def _row_to_file(self, row) -> StoredFile:
        return StoredFile(
            id=row["id"], sha1=row["sha1"], size=row["size"], path=self.root / row["rel_path"],
            entries=json.loads(row["entries_json"]), source_name=row["source_name"], created=row["created"],
        )

    def get(self, stored_id: str) -> Optional[StoredFile]:
        row = self.db.one("SELECT * FROM stored_files WHERE id = ? AND status = 'ready'", (stored_id,))
        if not row:
            return None
        sf = self._row_to_file(row)
        if not (sf.path / "payload").is_dir():
            return None
        return sf

    def is_empty(self) -> bool:
        return self.db.scalar("SELECT COUNT(*) FROM stored_files") == 0

    # ---- acquire ------------------------------------------------------- #
    def acquire_gamebanana(self, details: gb.ModDetails, file: gb.FileInfo,
                           progress: Optional[Callable[[int, int], None]] = None,
                           cancel=None) -> tuple[StoredFile, bool]:
        """Return (stored_file, reused). Downloads only when not already stored."""
        sid = f"gb:{file.id}"
        with self._key_lock(sid):
            existing = self.get(sid)
            if existing:
                return existing, True
            work = Path(tempfile.mkdtemp(prefix="dl_", dir=self.staging))
            try:
                archive = gb.download_file(file, work / "download", progress, cancel)
                sf = self._publish_archive(sid, archive, details.name, file.filename, work)
                return sf, False
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def acquire_local(self, path: Path, name: str) -> tuple[StoredFile, bool]:
        path = Path(path)
        if not path.is_file():
            raise ContentError(f"File not found: {path}")
        sid = f"local:{sha1_file(path)}"
        with self._key_lock(sid):
            existing = self.get(sid)
            if existing:
                return existing, True
            work = Path(tempfile.mkdtemp(prefix="local_", dir=self.staging))
            try:
                return self._publish_archive(sid, path, name, path.name, work), False
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def acquire_files(self, files: list[Path], name: str) -> tuple[StoredFile, bool]:
        """Store loose mod files found on disk (e.g. a Foo_P.pak/.ucas/.utoc set). Originals are copied."""
        files = [Path(f) for f in files]
        missing = [f for f in files if not f.is_file()]
        if missing:
            raise ContentError(f"File not found: {missing[0]}")
        digest = hashlib.sha1()
        for f in sorted(files, key=lambda f: f.name.lower()):
            digest.update(f.name.lower().encode("utf-8"))
            digest.update(sha1_file(f).encode("ascii"))
        sid = f"local:{digest.hexdigest()}"
        with self._key_lock(sid):
            existing = self.get(sid)
            if existing:
                return existing, True
            work = Path(tempfile.mkdtemp(prefix="files_", dir=self.staging))
            try:
                root = work / "x"
                root.mkdir()
                for f in files:
                    shutil.copy2(f, root / f.name)
                plan = games.active().plan(root, name)
                if not plan:
                    raise ContentError(games.active().nothing_found)
                return self.publish_plan(sid, plan, digest.hexdigest(), sum(f.stat().st_size for f in files),
                                         files[0].name), False
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def acquire_folder(self, folder: Path, name: str) -> tuple[StoredFile, bool]:
        """Store a whole mod folder found on disk (its .pak sets, mod.ini, options...). Originals are copied."""
        folder = Path(folder)
        if not folder.is_dir():
            raise ContentError(f"Folder not found: {folder}")
        files = sorted((p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()),
                       key=lambda p: str(p.relative_to(folder)).lower())
        if not files:
            raise ContentError(f"'{folder.name}' is empty")
        digest = hashlib.sha1()
        for f in files:
            digest.update(str(f.relative_to(folder)).replace("\\", "/").lower().encode("utf-8"))
            digest.update(sha1_file(f).encode("ascii"))
        sid = f"local:{digest.hexdigest()}"
        with self._key_lock(sid):
            existing = self.get(sid)
            if existing:
                return existing, True
            work = Path(tempfile.mkdtemp(prefix="folder_", dir=self.staging))
            try:
                root = work / "x"
                shutil.copytree(folder, root / folder.name, symlinks=False)
                plan = games.active().plan(root, name)
                if not plan:
                    raise ContentError(games.active().nothing_found)
                return self.publish_plan(sid, plan, digest.hexdigest(), sum(f.stat().st_size for f in files),
                                         folder.name), False
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def _publish_archive(self, sid: str, archive: Path, mod_name: str, source_name: str, work: Path) -> StoredFile:
        sha1 = sha1_file(archive)
        size = archive.stat().st_size
        root = work / "x"
        extract_archive(archive, root)
        game = games.active()
        plan = game.plan(root, mod_name)
        if not plan:
            raise ContentError(game.nothing_found)
        return self.publish_plan(sid, plan, sha1, size, source_name)

    def publish_plan(self, sid: str, plan: list[tuple[Path, str]], sha1: str, size: int,
                     source_name: str) -> StoredFile:
        """Move [(path, entry_name)] into the store as one object."""
        rel = self._object_rel(sid)
        dest = self.root / rel
        if dest.exists():
            remove_path(dest)
        payload = dest / "payload"
        payload.mkdir(parents=True)
        names: list[str] = []
        used: set[str] = set()
        try:
            for src, name in plan:
                n, i = name, 2
                while n.lower() in used:
                    n = _candidate(name, i, src.is_file())
                    i += 1
                used.add(n.lower())
                shutil.move(str(src), str(payload / n))
                names.append(n)
        except Exception:
            remove_path(dest)
            raise
        self.db.execute(
            "INSERT OR REPLACE INTO stored_files(id, sha1, size, rel_path, entries_json, source_name, created, status) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, 'ready')",
            (sid, sha1, size or tree_size(payload), rel, json.dumps(names), source_name, int(time.time())),
        )
        sf = self.get(sid)
        assert sf is not None
        return sf

    def adopt(self, path: Path) -> StoredFile:
        """Move something that already exists in the mods folder into the store."""
        sid = f"adopt:{uuid.uuid4()}"
        return self.publish_plan(sid, [(path, path.name)], "", tree_size(path), path.name)

    def fork(self, base: StoredFile, replacements: dict[str, Path]) -> StoredFile:
        """New object = base, with some entries replaced by edited deployed copies (moved in)."""
        sid = f"fork:{uuid.uuid4()}"
        rel = self._object_rel(sid)
        payload = self.root / rel / "payload"
        payload.mkdir(parents=True)
        try:
            for name in base.entries:
                if name in replacements:
                    shutil.move(str(replacements[name]), str(payload / name))
                elif base.entry_path(name).exists():
                    link_tree(base.entry_path(name), payload / name)
        except Exception:
            remove_path(self.root / rel)
            raise
        self.db.execute(
            "INSERT INTO stored_files(id, sha1, size, rel_path, entries_json, source_name, created, status) "
            "VALUES(?, '', ?, ?, ?, ?, ?, 'ready')",
            (sid, tree_size(payload), rel, json.dumps(base.entries), base.source_name, int(time.time())),
        )
        sf = self.get(sid)
        assert sf is not None
        return sf

    # ---- maintenance ---------------------------------------------------- #
    def unreferenced(self) -> list[StoredFile]:
        rows = self.db.all(
            "SELECT * FROM stored_files WHERE id NOT IN (SELECT DISTINCT stored_file_id FROM content_entries)")
        return [self._row_to_file(r) for r in rows]

    def collect_garbage(self) -> tuple[int, int]:
        """Delete stored objects no instance uses. Returns (count, bytes)."""
        count = freed = 0
        for sf in self.unreferenced():
            freed += tree_size(sf.path) if sf.path.exists() else 0
            remove_path(sf.path)
            self.db.execute("DELETE FROM stored_files WHERE id = ?", (sf.id,))
            count += 1
        for child in self.staging.iterdir():
            remove_path(child)
        return count, freed

    def disk_usage(self) -> int:
        return tree_size(self.objects)
