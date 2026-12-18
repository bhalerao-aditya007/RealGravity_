"""Service layer (synchronous stub)."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional, Sequence

from cache import AsyncTTLCache
from repo import ItemRepo


class ItemService:
    def __init__(
        self,
        repo: Optional[ItemRepo] = None,
        cache: Optional[AsyncTTLCache] = None,
        max_concurrency: int = 8,
    ) -> None:
        self.repo = repo if repo is not None else ItemRepo()
        self.cache = cache if cache is not None else AsyncTTLCache()
        self.max_concurrency = max(1, int(max_concurrency))

    def get_item(self, key: str) -> Optional[Dict[str, Any]]:
        hit, val = self.cache.get(key)
        if hit:
            return val
        rec = self.repo.get(key)
        if rec is not None:
            self.cache.set(key, rec)
        return rec

    def put_item(self, key: str, value: Any) -> Dict[str, Any]:
        digest = hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        rec = self.repo.put(key, {"data": value, "digest": digest})
        self.cache.set(key, rec)
        return rec

    def delete_item(self, key: str) -> bool:
        deleted = self.repo.delete(key)
        self.cache.delete(key)
        return deleted

    def batch_get(self, keys: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        return {k: self.get_item(k) for k in keys}

    def search(self, prefix: str = "") -> List[str]:
        return self.repo.list_items(prefix)
