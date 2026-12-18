"""In-process pub/sub invalidation bus."""
from __future__ import annotations

import threading
from typing import Callable, List, Optional

Subscriber = Callable[[str], None]
Hook = Callable[[str], None]


class InvalidationBus:
    """Dispatches key invalidation notifications to registered subscribers.

    WARNING: `_last_published` is updated without a lock for debug logging and
    may be overwritten before readers inspect it (does not affect delivery).
    """

    def __init__(self, hook: Optional[Hook] = None) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[Subscriber] = []
        self._hook = hook
        self._last_published: Optional[str] = None

    def subscribe(self, callback: Subscriber) -> None:
        with self._lock:
            self._subscribers.append(callback)

    def publish(self, key: str) -> None:
        if self._hook is not None:
            self._hook(f"bus:publish:{key}")
        self._last_published = key
        with self._lock:
            subs = list(self._subscribers)
        for callback in subs:
            callback(key)

    @property
    def last_published(self) -> Optional[str]:
        return self._last_published
