"""Global app state (port of app-lib state/mod.rs `State::get()`)."""
from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from .. import event, games, launcher
from ..error import InputError, NotConfiguredError
from .cache import ApiCache, CacheBehaviour  # noqa: F401  (re-export)
from .content_store import ContentStore
from .db import Database
from .dirs import DirectoryInfo
from .instances import ContentItem, Instance, InstanceManager  # noqa: F401
from .settings import Settings


class State:
    _global: Optional["State"] = None
    _global_lock = threading.Lock()

    def __init__(self, settings_dir: Optional[Path] = None):
        self.dirs = DirectoryInfo(settings_dir)
        self.db = Database(self.dirs.database_file)
        self.settings = Settings.load(self.db)
        self.apply_tool_settings()
        self.lock = threading.RLock()
        self.cache = ApiCache(self.db)
        self.store = ContentStore(self.db, self.store_root())
        self.instances = InstanceManager(self)

    @classmethod
    def get(cls) -> "State":
        with cls._global_lock:
            if cls._global is None:
                cls._global = State()
                cls._global.startup()
            return cls._global

    # ---------------------------------------------------------------- #
    def startup(self) -> None:
        if not self.game_root():
            found = launcher.find_game()
            if found:
                self.set_game_path(found)
        self.auto_find_tools()
        if not self.instances.list():
            inst = self.instances.create("My loadout")
            self.settings.applied_instance_id = inst.id
            self.settings.install_target_id = inst.id
            self.save_settings()

    def auto_find_tools(self, force: bool = False) -> dict:
        """Fill in 7-Zip / RAR paths that aren't set (or no longer exist). Returns what was found."""
        from ..install import extract

        s = self.settings
        found, changed = {}, False
        for key, fn in (("sevenzip_path", extract.auto_find_7zip), ("rar_path", extract.auto_find_rar)):
            cur = getattr(s, key)
            if force or not cur or not Path(cur).is_file():
                hit = fn() or ""
                if hit != cur:
                    setattr(s, key, hit)
                    changed = True
                found[key] = hit
        if changed:
            self.save_settings()
        return found

    def apply_tool_settings(self) -> None:
        from ..install import extract

        s = self.settings
        extract.configure_tools(s.sevenzip_path, s.rar_path, s.rar_prefer)

    def save_settings(self) -> None:
        self.apply_tool_settings()
        self.settings.save(self.db)
        event.emit(event.SETTINGS_CHANGED)

    # ---------------------------------------------------------------- #
    def store_root(self) -> Path:
        return Path(self.settings.content_store_dir) if self.settings.content_store_dir \
            else self.dirs.default_content_store_dir

    def game_root(self) -> Optional[Path]:
        return launcher.normalize_game_path(self.settings.game_path)

    @property
    def game(self) -> "games.GameProfile":
        return games.active()

    def default_mods_dir(self) -> Optional[Path]:
        root = self.game_root()
        return self.game.mods_dir(root) if root else None

    def mods_dir(self) -> Path:
        if self.settings.mods_dir_override:
            return Path(self.settings.mods_dir_override)
        root = self.game_root()
        if not root:
            raise NotConfiguredError(f"Your {self.game.name} folder isn't set. Choose it in Settings.")
        return self.game.mods_dir(root)

    def set_mods_dir(self, path) -> Path:
        """Use a different mods folder (empty = the game's default). The applied
        instance is taken out of the old folder and put into the new one."""
        new = Path(path).expanduser() if path else None
        if new is not None:
            if new.exists() and not new.is_dir():
                raise InputError(f"'{new}' isn't a folder.")
            try:
                if self.store.root.resolve() in (new.resolve(), *new.resolve().parents):
                    raise InputError("The mods folder can't be inside the content store.")
            except OSError:
                pass
        with self.lock:
            applied = self.instances.applied_id
            if applied:
                self.instances.unapply()
            self.settings.mods_dir_override = str(new) if new else ""
            self.save_settings()
            if applied:
                self.mods_dir().mkdir(parents=True, exist_ok=True)
                self.instances.apply(applied)
        return self.mods_dir()

    def set_game_path(self, path) -> Path:
        root = launcher.normalize_game_path(path)
        if not root:
            raise InputError(f"'{path}' doesn't look like a {self.game.name} install.\n"
                             f"Pick the '{self.game.install_dir}' folder in steamapps\\common.")
        self.settings.game_path = str(root)
        # Hard links only work on one drive, so keep an empty store next to the game.
        if not self.settings.content_store_dir and self.store.is_empty() and not _same_device(self.store.root, root):
            self.move_store(self.game.store_dir(root))
        self.save_settings()
        return root

    def move_store(self, new_root: Path) -> None:
        """Move the content store (Settings > Storage). Deployed mods are unaffected."""
        new_root = Path(new_root)
        with self.lock:
            old = self.store.root
            if new_root.resolve() == old.resolve():
                return
            new_root.mkdir(parents=True, exist_ok=True)
            if any(new_root.iterdir()):
                raise InputError("Choose an empty folder for the content store.")
            for child in ("objects", "staging"):
                if (old / child).exists():
                    shutil.move(str(old / child), str(new_root / child))
            self.settings.content_store_dir = str(new_root)
            self.save_settings()
            self.store = ContentStore(self.db, new_root)


def _same_device(a: Path, b: Path) -> bool:
    try:
        a.mkdir(parents=True, exist_ok=True)
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return True
