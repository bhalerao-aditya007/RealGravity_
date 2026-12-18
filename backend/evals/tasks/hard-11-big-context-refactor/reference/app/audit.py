from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AuditEvent:
    workspace_id: str
    event_type: str
    actor_id: str
    metadata: dict[str, str] = field(default_factory=dict)


class AuditLog:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def record(
        self,
        workspace_id: str,
        event_type: str,
        actor_id: str,
        metadata: dict[str, str] | None = None,
    ) -> AuditEvent:
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise ValueError("actor_id must be a non-empty string")
        evt = AuditEvent(
            workspace_id=workspace_id,
            event_type=event_type,
            actor_id=actor_id,
            metadata=dict(metadata or {}),
        )
        self.events.append(evt)
        return evt
