"""
FinOps & OpenTelemetry-Compatible Telemetry Collector (WP-22).
Zero-external-collector dependency: records structured OTel spans, per-provider
token & estimated cost counters, and budget threshold alerts.
"""
from __future__ import annotations
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


# Reference paid-equivalent USD per 1M tokens (used for FinOps shadow-cost tracking)
_MODEL_PRICE_PER_M_USD: Dict[str, float] = {
    "groq": 0.25,
    "openrouter": 0.30,
    "nvidia": 0.40,
    "go": 0.35,
    "google_ai_studio": 0.35,
    "ollama_local": 0.0,
}


@dataclass
class TelemetrySpan:
    trace_id: str
    span_id: str
    name: str
    run_id: str
    provider: str
    model: str
    start_ts: float
    duration_ms: float
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    status: str = "OK"
    attributes: Dict[str, Any] = field(default_factory=dict)


class TelemetryCollector:
    def __init__(self, budget_cap_usd: float = 5.0, max_spans: int = 500) -> None:
        self.budget_cap_usd = budget_cap_usd
        self.max_spans = max_spans
        self.spans: List[TelemetrySpan] = []
        self.by_provider: Dict[str, Dict[str, Any]] = {}
        self.total_tokens_in = 0
        self.total_tokens_out = 0
        self.total_cost_usd = 0.0

    def record_llm_span(
        self,
        *,
        run_id: str,
        model: str,
        tokens_in: int,
        tokens_out: int,
        duration_ms: float,
        status: str = "OK",
        attributes: Optional[Dict[str, Any]] = None,
    ) -> TelemetrySpan:
        provider = model.split("/", 1)[0] if "/" in model else "unknown"
        rate = _MODEL_PRICE_PER_M_USD.get(provider, 0.30)
        cost = ((tokens_in + tokens_out) / 1_000_000.0) * rate
        span = TelemetrySpan(
            trace_id=uuid.uuid4().hex,
            span_id=uuid.uuid4().hex[:16],
            name="gateway.llm.call",
            run_id=run_id,
            provider=provider,
            model=model,
            start_ts=time.time(),
            duration_ms=round(float(duration_ms), 2),
            tokens_in=int(tokens_in),
            tokens_out=int(tokens_out),
            cost_usd=round(cost, 6),
            status=status,
            attributes=dict(attributes or {}),
        )
        self.spans.append(span)
        if len(self.spans) > self.max_spans:
            self.spans = self.spans[-self.max_spans:]

        self.total_tokens_in += int(tokens_in)
        self.total_tokens_out += int(tokens_out)
        self.total_cost_usd += cost

        entry = self.by_provider.setdefault(provider, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "avg_latency_ms": 0.0})
        prev_calls = entry["calls"]
        entry["calls"] = prev_calls + 1
        entry["tokens_in"] += int(tokens_in)
        entry["tokens_out"] += int(tokens_out)
        entry["cost_usd"] = round(entry["cost_usd"] + cost, 6)
        entry["avg_latency_ms"] = round(((entry["avg_latency_ms"] * prev_calls) + span.duration_ms) / entry["calls"], 2)
        return span

    def summary(self) -> Dict[str, Any]:
        utilization = (self.total_cost_usd / self.budget_cap_usd) if self.budget_cap_usd > 0 else 0.0
        return {
            "service": "realgravity-control-plane",
            "budget_cap_usd": self.budget_cap_usd,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "budget_utilization": round(utilization, 4),
            "budget_alert": utilization >= 0.85,
            "total_tokens_in": self.total_tokens_in,
            "total_tokens_out": self.total_tokens_out,
            "span_count": len(self.spans),
            "by_provider": self.by_provider,
            "recent_spans": [asdict(s) for s in self.spans[-20:]],
        }
