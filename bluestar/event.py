"""Tiny event bus (mirrors app-lib's event::emit). Listeners run on the emitting thread."""
from __future__ import annotations

import threading
from typing import Any, Callable

Listener = Callable[[str, dict], None]

_listeners: list[Listener] = []
_lock = threading.Lock()

# Event kinds
INSTANCE_CREATED = "instance.created"
INSTANCE_EDITED = "instance.edited"
INSTANCE_REMOVED = "instance.removed"
INSTANCE_APPLIED = "instance.applied"
CONTENT_CHANGED = "content.changed"
INSTALL_PROGRESS = "install.progress"
SETTINGS_CHANGED = "settings.changed"


def listen(fn: Listener) -> Callable[[], None]:
    with _lock:
        _listeners.append(fn)

    def unlisten() -> None:
        with _lock:
            if fn in _listeners:
                _listeners.remove(fn)

    return unlisten


def emit(kind: str, **payload: Any) -> None:
    with _lock:
        targets = list(_listeners)
    for fn in targets:
        try:
            fn(kind, payload)
        except Exception:  # a broken listener must never break a mutation
            pass
