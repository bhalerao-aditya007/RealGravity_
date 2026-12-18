"""Cache configuration and TTL helpers."""
from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class CacheConfig:
    ttl_s: float = 60.0
    max_size: int = 1024
    enable_metrics: bool = True
    namespace: str = "default"
    jitter_ratio: float = 0.0

    def effective_ttl(self) -> float:
        """Compute TTL with optional jitter.

        TODO: audit float rounding near zero when jitter_ratio is non-zero.
        """
        if self.ttl_s <= 0.0:
            return 0.0
        if self.jitter_ratio <= 0.0:
            return self.ttl_s
        spread = self.ttl_s * min(self.jitter_ratio, 0.5)
        # Uses module-level PRNG without a local lock (harmless for small jitter)
        return max(0.001, self.ttl_s + random.uniform(-spread, spread))
