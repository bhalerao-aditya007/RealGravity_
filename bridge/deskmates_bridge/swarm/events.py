"""
Swarm & Office event definitions and canonical envelope helpers (WP-05).
All emitted events conform to schema/events.schema.json.
"""
from __future__ import annotations
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Literal, Optional
from pydantic import BaseModel, ConfigDict

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schema" / "events.schema.json"

RunMode = Literal["LIVE", "REPLAY", "SIMULATION"]

PREMORTEM_STARTED = "swarm.premortem_started"
PREMORTEM_REASON = "swarm.premortem_reason"
PREMORTEM_CLUSTERED = "swarm.premortem_clustered"
PREMORTEM_SELECTED = "swarm.premortem_selected"
PLAN_REVIEW_REQUESTED = "plan.review_requested"
PLAN_EDITED = "plan.edited"
PLAN_APPROVED = "plan.approved"
RUN_PAUSE_REQUESTED = "run.pause_requested"
RUN_PAUSED = "run.paused"
RUN_RESUMED = "run.resumed"


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="allow")

    seq: int
    run_id: str
    ts_real: str
    ts_sim: str
    mode: RunMode = "LIVE"
    type: str
    agent_id: Optional[str] = None
    task_id: Optional[str] = None
    payload: Dict[str, Any] = {}


def load_canonical_event_schema() -> Dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def build_envelope(
    seq: int,
    run_id: str,
    event_type: str,
    payload: Dict[str, Any],
    *,
    mode: RunMode = "LIVE",
    agent_id: Optional[str] = None,
    task_id: Optional[str] = None,
    ts_sim: str = "09:00",
) -> Dict[str, Any]:
    env = EventEnvelope(
        seq=seq,
        run_id=run_id,
        ts_real=datetime.now(timezone.utc).isoformat(),
        ts_sim=ts_sim,
        mode=mode,
        type=event_type,
        agent_id=agent_id,
        task_id=task_id,
        payload=payload,
    )
    return env.model_dump()


@dataclass
class SwarmEvent:
    event: str
    data: dict[str, Any]
    seq: int = 0
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.event,
            "data": self.data,
            "seq": self.seq,
            "ts": self.ts,
        }


class SwarmEventStream:
    """Helper to emit monotonic sequence events across the Swarm harness."""

    def __init__(self, callback: Optional[Callable[[str, dict[str, Any]], None]] = None) -> None:
        self.callback = callback or (lambda event, data: None)
        self._seq = 0

    def emit(self, event_name: str, payload: dict[str, Any]) -> SwarmEvent:
        self._seq += 1
        ev = SwarmEvent(event=event_name, data=payload, seq=self._seq, ts=time.time())
        try:
            self.callback(event_name, payload)
        except Exception:
            pass
        return ev
