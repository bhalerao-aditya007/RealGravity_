"""Cache layer (synchronous stub)."""
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any, Tuple


class AsyncTTLCache:
    def __init__(self, ttl_s: float = 60.0, max_size: int = 256) -> None:
        self.ttl_s = float(ttl_s)
        self.max_size = int(max_size)
        self._data: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()

    @property
    def size(self) -> int:
        return len(self._data)

    def get(self, key: str) -> Tuple[bool, Any]:
        entry = self._data.get(key)
        if entry is None:
            return False, None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._data.pop(key, None)
            return False, None
        self._data.move_to_end(key)
        return True, value

    def set(self, key: str, value: Any) -> None:
        expires_at = time.monotonic() + self.ttl_s
        if key in self._data:
            self._data.move_to_end(key)
        self._data[key] = (expires_at, value)
        while len(self._data) > self.max_size:
            self._data.popitem(last=False)

    def delete(self, key: str) -> bool:
        return self._data.pop(key, None) is not None

    def clear(self) -> None:
        self._data.clear()
