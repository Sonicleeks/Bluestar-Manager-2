"""SQLite storage with migrations (port of app-lib state/db.rs + migrations/)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
    CREATE TABLE settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    -- An instance is a named CrossWorlds setup (a "loadout" of mods).
    CREATE TABLE instances (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        icon_path   TEXT,
        created     INTEGER NOT NULL,
        modified    INTEGER NOT NULL,
        last_played INTEGER,
        groups_json TEXT NOT NULL DEFAULT '[]'
    );

    -- Content store: each download is extracted once and shared by every instance.
    CREATE TABLE stored_files (
        id           TEXT PRIMARY KEY,
        sha1         TEXT NOT NULL,
        size         INTEGER NOT NULL DEFAULT 0,
        rel_path     TEXT NOT NULL,
        entries_json TEXT NOT NULL,
        source_name  TEXT NOT NULL DEFAULT '',
        created      INTEGER NOT NULL,
        status       TEXT NOT NULL DEFAULT 'ready'
    );

    -- One row per mod in an instance (ContentEntry + ContentItem metadata).
    CREATE TABLE content_entries (
        id                TEXT PRIMARY KEY,
        instance_id       TEXT NOT NULL REFERENCES instances(id) ON DELETE CASCADE,
        stored_file_id    TEXT NOT NULL REFERENCES stored_files(id),
        source_kind       TEXT NOT NULL,
        project_model     TEXT,
        project_id        INTEGER,
        version_id        INTEGER,
        title             TEXT NOT NULL,
        owner             TEXT NOT NULL DEFAULT '',
        category          TEXT NOT NULL DEFAULT '',
        icon_url          TEXT NOT NULL DEFAULT '',
        url               TEXT NOT NULL DEFAULT '',
        version_name      TEXT NOT NULL DEFAULT '',
        date_published    INTEGER NOT NULL DEFAULT 0,
        enabled           INTEGER NOT NULL DEFAULT 1,
        frozen            INTEGER NOT NULL DEFAULT 0,
        modified_locally  INTEGER NOT NULL DEFAULT 0,
        has_update        INTEGER NOT NULL DEFAULT 0,
        update_version_id INTEGER,
        added_at          INTEGER NOT NULL,
        modified_at       INTEGER NOT NULL
    );
    CREATE INDEX content_entries_instance ON content_entries(instance_id);
    CREATE INDEX content_entries_project ON content_entries(project_model, project_id);

    -- What is currently linked into the mods folder, and for which entry.
    CREATE TABLE deployments (
        deployed_name    TEXT PRIMARY KEY COLLATE NOCASE,
        content_entry_id TEXT NOT NULL REFERENCES content_entries(id) ON DELETE CASCADE,
        stored_file_id   TEXT NOT NULL,
        entry_name       TEXT NOT NULL,
        storage_kind     TEXT NOT NULL,
        deployed_at      INTEGER NOT NULL
    );

    -- GameBanana API cache (CachedEntry).
    CREATE TABLE cache (
        key     TEXT PRIMARY KEY,
        value   TEXT NOT NULL,
        fetched INTEGER NOT NULL
    );
    """),
    (2, """
    ALTER TABLE content_entries ADD COLUMN mod_config TEXT NOT NULL DEFAULT '';
    """),
    (3, """
    ALTER TABLE content_entries ADD COLUMN priority INTEGER NOT NULL DEFAULT 0;
    """),
]


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        try:
            self.conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            current = self.conn.execute("PRAGMA user_version").fetchone()[0]
            for version, sql in MIGRATIONS:
                if version > current:
                    self.conn.executescript("BEGIN;" + sql + f"PRAGMA user_version = {version};COMMIT;")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def all(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql: str, params: tuple | dict = ()) -> Any:
        row = self.one(sql, params)
        return row[0] if row else None

    def close(self) -> None:
        with self._lock:
            self.conn.close()
