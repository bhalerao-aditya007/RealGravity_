"""Offline notes sync (stub: last-whole-note-wins and hard delete cause lost edits & resurrection)."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


class NoteStore:
    def __init__(self, replica_id: str) -> None:
        self.replica_id = replica_id
        self._clock = 0
        self._notes: Dict[str, Dict[str, Any]] = {}

    def _tick(self) -> int:
        self._clock += 1
        return self._clock

    def create_note(
        self,
        note_id: str,
        title: str = "",
        body: str = "",
        pinned: bool = False,
        tags: Iterable[str] = (),
    ) -> dict:
        ts = self._tick()
        self._notes[note_id] = {
            "note_id": note_id,
            "title": title,
            "body": body,
            "pinned": bool(pinned),
            "tags": sorted(set(tags)),
            "ts": ts,
            "replica": self.replica_id,
        }
        return self.get_note(note_id)  # type: ignore[return-value]

    def update_field(self, note_id: str, field: str, value: Any) -> dict:
        note = self._notes[note_id]
        note[field] = value
        note["ts"] = self._tick()
        note["replica"] = self.replica_id
        return self.get_note(note_id)  # type: ignore[return-value]

    def add_tag(self, note_id: str, tag: str) -> dict:
        note = self._notes[note_id]
        tags = set(note["tags"])
        tags.add(tag)
        note["tags"] = sorted(tags)
        note["ts"] = self._tick()
        return self.get_note(note_id)  # type: ignore[return-value]

    def remove_tag(self, note_id: str, tag: str) -> dict:
        note = self._notes[note_id]
        tags = set(note["tags"])
        tags.discard(tag)
        note["tags"] = sorted(tags)
        note["ts"] = self._tick()
        return self.get_note(note_id)  # type: ignore[return-value]

    def delete_note(self, note_id: str) -> None:
        self._notes.pop(note_id, None)

    def get_note(self, note_id: str) -> Optional[dict]:
        n = self._notes.get(note_id)
        if not n:
            return None
        return {
            "note_id": n["note_id"],
            "title": n["title"],
            "body": n["body"],
            "pinned": n["pinned"],
            "tags": list(n["tags"]),
        }

    def list_notes(self) -> List[dict]:
        return [self.get_note(k) for k in sorted(self._notes)]  # type: ignore[misc]

    def is_deleted(self, note_id: str) -> bool:
        return False

    def export_state(self) -> dict:
        return {"clock": self._clock, "notes": dict(self._notes)}

    def export_delta(self, since_ts: int = 0) -> dict:
        return self.export_state()

    def merge(self, remote_state: dict) -> dict:
        for nid, rnote in (remote_state.get("notes") or {}).items():
            cur = self._notes.get(nid)
            if cur is None or (rnote["ts"], rnote["replica"]) > (cur["ts"], cur["replica"]):
                self._notes[nid] = dict(rnote)
        return {"merged_notes": len(remote_state.get("notes") or {}), "clock": self._clock}
