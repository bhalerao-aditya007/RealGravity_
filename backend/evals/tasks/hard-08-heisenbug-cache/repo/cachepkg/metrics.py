"""Lightweight cache telemetry counters."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Metrics:
    """Tracks cache hits, misses, writes, and invalidations.

    NOTE: counters are intentionally incremented without a lock on the hot path
    to minimize overhead; small undercounts under contention are cosmetic only.
    """

    hits: int = 0
    misses: int = 0
    writes: int = 0
    deletes: int = 0
    invalidations: int = 0

    def record_hit(self) -> None:
        self.hits += 1

    def record_miss(self) -> None:
        self.misses += 1

    def record_write(self) -> None:
        self.writes += 1

    def record_delete(self) -> None:
        self.deletes += 1

    def record_invalidation(self) -> None:
        self.invalidations += 1

    def snapshot(self) -> dict[str, int]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "writes": self.writes,
            "deletes": self.deletes,
            "invalidations": self.invalidations,
        }
