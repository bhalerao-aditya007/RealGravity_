"""Repository layer (synchronous stub)."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Sequence


class ItemRepo:
    def __init__(self, latency: float = 0.05) -> None:
        self.latency = float(latency)
        self._store: Dict[str, Dict[str, Any]] = {}

    def _simulate_io(self) -> None:
        if self.latency > 0:
            time.sleep(self.latency)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        self._simulate_io()
        val = self._store.get(key)
        return dict(val) if val is not None else None

    def put(self, key: str, value: Any) -> Dict[str, Any]:
        self._simulate_io()
        record = {"key": key, "value": value, "updated_at": time.time()}
        self._store[key] = record
        return dict(record)

    def delete(self, key: str) -> bool:
        self._simulate_io()
        return self._store.pop(key, None) is not None

    def list_items(self, prefix: str = "") -> List[str]:
        self._simulate_io()
        return sorted(k for k in self._store if k.startswith(prefix))

    def fetch_many(self, keys: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        return {k: self.get(k) for k in keys}
