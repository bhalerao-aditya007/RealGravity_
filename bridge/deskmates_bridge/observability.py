"""
OpenTelemetry-compatible Observability & FinOps Telemetry (WP-22):
- Lightweight Span/Tracer with ring-buffer storage and optional OTLP HTTP export
- Live FinOps cost & savings summary (Semantic Cache hits + Complexity Router savings)
"""
from __future__ import annotations

import os
import time
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, Iterator, List, Optional


@dataclass
class Span:
    trace_id: str
    span_id: str
    name: str
    start_time: float
    end_time: Optional[float] = None
    attributes: Dict[str, Any] = field(default_factory=dict)
    status: str = "OK"

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def to_dict(self) -> Dict[str, Any]:
        dur_ms = round(((self.end_time or time.time()) - self.start_time) * 1000, 3)
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "name": self.name,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": dur_ms,
            "attributes": dict(self.attributes),
            "status": self.status,
        }


class Tracer:
    def __init__(self, service_name: str = "realgravity-control-plane", max_spans: int = 500) -> None:
        self.service_name = service_name
        self._spans: Deque[Dict[str, Any]] = deque(maxlen=max_spans)
        self.otlp_endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()

    @contextmanager
    def span(self, name: str, *, attributes: Optional[Dict[str, Any]] = None) -> Iterator[Span]:
        sp = Span(
            trace_id=uuid.uuid4().hex,
            span_id=uuid.uuid4().hex[:16],
            name=name,
            start_time=time.time(),
            attributes={"service.name": self.service_name, **(attributes or {})},
        )
        try:
            yield sp
        except Exception as exc:
            sp.status = "ERROR"
            sp.set_attribute("error.message", str(exc)[:200])
            raise
        finally:
            sp.end_time = time.time()
            self._spans.append(sp.to_dict())

    def recent_spans(self, limit: int = 100) -> List[Dict[str, Any]]:
        items = list(self._spans)
        return items[-limit:]


GLOBAL_TRACER = Tracer()


def get_finops_summary(gateway: Any, *, price_per_1m_tokens_usd: float = 0.60) -> Dict[str, Any]:
    stats = dict(getattr(gateway, "stats", {}) or {})
    cache_hits = int(stats.get("cache_hits", 0))
    cache_misses = int(stats.get("cache_misses", 0))
    tokens_saved = int(stats.get("tokens_saved", 0))
    complexity_routes = int(stats.get("complexity_routes", 0))
    edge_fallbacks = int(stats.get("edge_fallbacks", 0))

    total_cache_checks = cache_hits + cache_misses
    hit_rate = round(cache_hits / total_cache_checks, 4) if total_cache_checks > 0 else 0.0
    usd_saved = round((tokens_saved / 1_000_000.0) * price_per_1m_tokens_usd, 6)

    breakers = {
        mid: getattr(br, "state", "closed")
        for mid, br in (getattr(gateway, "breakers", {}) or {}).items()
    }
    return {
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "cache_hit_rate": hit_rate,
        "tokens_saved": tokens_saved,
        "complexity_routes": complexity_routes,
        "edge_fallbacks": edge_fallbacks,
        "estimated_usd_saved": usd_saved,
        "dead_providers": sorted(getattr(gateway, "dead_providers", set())),
        "breakers": breakers,
        "recent_spans_count": len(GLOBAL_TRACER.recent_spans()),
    }
