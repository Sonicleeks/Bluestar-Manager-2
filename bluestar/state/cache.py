"""GameBanana response cache (port of app-lib state/cache.rs CachedEntry)."""
from __future__ import annotations

import json
import time
from enum import Enum
from typing import Optional

from ..api import gamebanana as gb
from .db import Database

DETAILS_TTL = 30 * 60


class CacheBehaviour(Enum):
    DEFAULT = "default"                  # use cached copy if fresh
    STALE_IF_ERROR = "stale_if_error"    # refetch, fall back to any cached copy on failure
    MUST_REVALIDATE = "must_revalidate"  # always refetch
    BYPASS = "bypass"                    # refetch and don't store


class ApiCache:
    def __init__(self, db: Database):
        self.db = db

    def _get(self, key: str, max_age: Optional[int]) -> Optional[dict]:
        row = self.db.one("SELECT value, fetched FROM cache WHERE key = ?", (key,))
        if not row:
            return None
        if max_age is not None and time.time() - row["fetched"] > max_age:
            return None
        try:
            return json.loads(row["value"])
        except ValueError:
            return None

    def _put(self, key: str, value: dict) -> None:
        self.db.execute(
            "INSERT INTO cache(key, value, fetched) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, fetched = excluded.fetched",
            (key, json.dumps(value), int(time.time())),
        )

    def details(self, mod_id: int, model: str = "Mod",
                behaviour: CacheBehaviour = CacheBehaviour.DEFAULT) -> gb.ModDetails:
        key = f"profile:{model}:{int(mod_id)}"
        if behaviour == CacheBehaviour.DEFAULT:
            raw = self._get(key, DETAILS_TTL)
            if raw is not None:
                return gb.ModDetails.from_api(raw, model)
        try:
            raw = gb.get_profile_raw(mod_id, model)
        except gb.GameBananaError:
            if behaviour in (CacheBehaviour.DEFAULT, CacheBehaviour.STALE_IF_ERROR):
                stale = self._get(key, None)
                if stale is not None:
                    return gb.ModDetails.from_api(stale, model)
            raise
        if behaviour != CacheBehaviour.BYPASS:
            self._put(key, raw)
        return gb.ModDetails.from_api(raw, model)

    def clear(self) -> None:
        self.db.execute("DELETE FROM cache")
