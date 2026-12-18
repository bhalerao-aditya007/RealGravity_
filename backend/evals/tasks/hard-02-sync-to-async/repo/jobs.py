"""Background job runner (synchronous stub)."""
from __future__ import annotations

from typing import Any, Callable, Dict, Sequence, Tuple

from service import ItemService


class JobRunner:
    def __init__(self, service: ItemService, concurrency: int = 4) -> None:
        self.service = service
        self.concurrency = max(1, int(concurrency))

    def run_all(self, jobs: Sequence[Tuple[str, Callable[[], Any]]]) -> Dict[str, Dict[str, Any]]:
        results: Dict[str, Dict[str, Any]] = {}
        for name, fn in jobs:
            try:
                results[name] = {"ok": True, "result": fn()}
            except Exception as exc:
                results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return results

    def warm_cache(self, keys: Sequence[str]) -> Dict[str, bool]:
        return {k: (self.service.get_item(k) is not None) for k in keys}
