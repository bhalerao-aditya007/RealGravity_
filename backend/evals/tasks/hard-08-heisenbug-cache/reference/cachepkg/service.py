"""Race-free cache-aside service using invalidation epochs and version guards."""
from __future__ import annotations

from typing import Any, Optional

from cachepkg.bus import InvalidationBus
from cachepkg.config import CacheConfig
from cachepkg.metrics import Metrics
from cachepkg.storage import MISSING, BackingDB, CacheStore


class CacheService:
    """Read-through / write-invalidate cache service free of stale-read races."""

    def __init__(
        self,
        db: BackingDB,
        cache: CacheStore,
        bus: Optional[InvalidationBus] = None,
        metrics: Optional[Metrics] = None,
        config: Optional[CacheConfig] = None,
    ) -> None:
        self._db = db
        self._cache = cache
        self._bus = bus if bus is not None else InvalidationBus()
        self._metrics = metrics if metrics is not None else Metrics()
        self._config = config if config is not None else CacheConfig()
        self._bus.subscribe(self.invalidate)

    def read(self, key: str) -> Any:
        cached, token = self._cache.get_with_epoch(key, MISSING)
        if cached is not MISSING:
            if self._config.enable_metrics:
                self._metrics.record_hit()
            return cached

        if self._config.enable_metrics:
            self._metrics.record_miss()

        version, raw_value = self._db.read_versioned(key)
        value = None if raw_value is MISSING else raw_value
        self._cache.set_if_fresh(
            key,
            value,
            token=token,
            version=version,
            ttl_s=self._config.effective_ttl(),
        )
        return value

    def write(self, key: str, value: Any) -> None:
        self._db.write(key, value)
        if self._config.enable_metrics:
            self._metrics.record_write()
        self._bus.publish(key)

    def delete(self, key: str) -> None:
        self._db.delete(key)
        if self._config.enable_metrics:
            self._metrics.record_delete()
        self._bus.publish(key)

    def invalidate(self, key: str) -> None:
        self._cache.delete(key)
        if self._config.enable_metrics:
            self._metrics.record_invalidation()
