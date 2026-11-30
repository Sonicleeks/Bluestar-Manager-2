"""Where the app keeps its files (port of app-lib state/dirs.rs)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from .. import games


def default_settings_dir() -> Path:
    override = os.environ.get("BLUESTAR_HOME")
    if override:
        return Path(override)
    APP_NAME = games.active().app_name
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_NAME.lower()


class DirectoryInfo:
    def __init__(self, settings_dir: Optional[Path] = None):
        self.settings_dir = Path(settings_dir) if settings_dir else default_settings_dir()
        self.settings_dir.mkdir(parents=True, exist_ok=True)

    @property
    def database_file(self) -> Path:
        return self.settings_dir / "app.db"

    @property
    def caches_dir(self) -> Path:
        d = self.settings_dir / "caches"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def default_content_store_dir(self) -> Path:
        return self.settings_dir / "store"

