"""Reference implementation: offline-first CRDT NoteStore with per-field LWW, OR-Set tags, and tombstones."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

LWW_FIELDS = ("title", "body", "pinned")


def _ver(ts: int, replica: str) -> Tuple[int, str]:
    return (int(ts), str(replica))


def _dot_key(ts: int, replica: str) -> str:
    return f"{int(ts)}:{replica}"


def _parse_dot_key(key: str) -> Tuple[int, str]:
    ts_s, rep = key.split(":", 1)
    return int(ts_s), rep


class NoteStore:
    def __init__(self, replica_id: str) -> None:
        if not isinstance(replica_id, str) or not replica_id:
            raise ValueError("replica_id must be a non-empty string")
        self.replica_id = replica_id
        self._clock = 0
        # notes[note_id] = {
        #   "fields": {field: {"value": Any, "ts": int, "replica": str}},
        #   "tag_adds": {tag: [dot_key, ...]},
        #   "tag_removes": {tag: [dot_key, ...]},
        #   "deleted_at": None | [ts, replica],
        #   "max_ts": int,
        # }
        self._notes: Dict[str, Dict[str, Any]] = {}

    def _tick(self) -> int:
        self._clock += 1
        return self._clock

    def _ensure_note(self, note_id: str) -> Dict[str, Any]:
        rec = self._notes.get(note_id)
        if rec is None:
            rec = {
                "fields": {},
                "tag_adds": {},
                "tag_removes": {},
                "deleted_at": None,
                "max_ts": 0,
            }
            self._notes[note_id] = rec
        return rec

    def _set_field_lww(self, rec: Dict[str, Any], field: str, value: Any, ts: int, replica: str) -> None:
        cur = rec["fields"].get(field)
        if cur is None or _ver(ts, replica) > _ver(cur["ts"], cur["replica"]):
            rec["fields"][field] = {"value": value, "ts": int(ts), "replica": str(replica)}
        if ts > rec["max_ts"]:
            rec["max_ts"] = int(ts)

    def create_note(
        self,
        note_id: str,
        title: str = "",
        body: str = "",
        pinned: bool = False,
        tags: Iterable[str] = (),
    ) -> dict:
        if not isinstance(note_id, str) or not note_id:
            raise ValueError("note_id must be a non-empty string")
        existing = self._notes.get(note_id)
        if existing is not None and existing["deleted_at"] is not None:
            raise KeyError(f"Note {note_id} is deleted (tombstoned)")
        rec = self._ensure_note(note_id)
        ts = self._tick()
        self._set_field_lww(rec, "title", str(title), ts, self.replica_id)
        self._set_field_lww(rec, "body", str(body), ts, self.replica_id)
        self._set_field_lww(rec, "pinned", bool(pinned), ts, self.replica_id)
        for tag in sorted(set(tags)):
            t_ts = self._tick()
            dk = _dot_key(t_ts, self.replica_id)
            adds = set(rec["tag_adds"].get(tag, []))
            adds.add(dk)
            rec["tag_adds"][tag] = sorted(adds)
            if t_ts > rec["max_ts"]:
                rec["max_ts"] = t_ts
        return self.get_note(note_id)  # type: ignore[return-value]

    def _require_live_note(self, note_id: str) -> Dict[str, Any]:
        rec = self._notes.get(note_id)
        if rec is None or rec["deleted_at"] is not None:
            raise KeyError(f"Note {note_id} not found or deleted")
        return rec

    def update_field(self, note_id: str, field: str, value: Any) -> dict:
        if field not in LWW_FIELDS:
            raise ValueError(f"Unknown field: {field}")
        rec = self._require_live_note(note_id)
        if field == "pinned":
            value = bool(value)
        else:
            value = str(value)
        ts = self._tick()
        self._set_field_lww(rec, field, value, ts, self.replica_id)
        return self.get_note(note_id)  # type: ignore[return-value]

    def add_tag(self, note_id: str, tag: str) -> dict:
        rec = self._require_live_note(note_id)
        ts = self._tick()
        dk = _dot_key(ts, self.replica_id)
        adds = set(rec["tag_adds"].get(tag, []))
        adds.add(dk)
        rec["tag_adds"][tag] = sorted(adds)
        if ts > rec["max_ts"]:
            rec["max_ts"] = ts
        return self.get_note(note_id)  # type: ignore[return-value]

    def remove_tag(self, note_id: str, tag: str) -> dict:
        rec = self._require_live_note(note_id)
        ts = self._tick()
        observed = set(rec["tag_adds"].get(tag, []))
        if observed:
            rems = set(rec["tag_removes"].get(tag, []))
            rems.update(observed)
            rec["tag_removes"][tag] = sorted(rems)
        if ts > rec["max_ts"]:
            rec["max_ts"] = ts
        return self.get_note(note_id)  # type: ignore[return-value]

    def delete_note(self, note_id: str) -> None:
        rec = self._ensure_note(note_id)
        if rec["deleted_at"] is not None:
            return
        ts = self._tick()
        rec["deleted_at"] = [ts, self.replica_id]
        if ts > rec["max_ts"]:
            rec["max_ts"] = ts

    def is_deleted(self, note_id: str) -> bool:
        rec = self._notes.get(note_id)
        return bool(rec is not None and rec["deleted_at"] is not None)

    def _materialize_tags(self, rec: Dict[str, Any]) -> List[str]:
        present: List[str] = []
        for tag, adds in rec["tag_adds"].items():
            rems = set(rec["tag_removes"].get(tag, []))
            if any(dot not in rems for dot in adds):
                present.append(tag)
        return sorted(present)

    def get_note(self, note_id: str) -> Optional[dict]:
        rec = self._notes.get(note_id)
        if rec is None or rec["deleted_at"] is not None:
            return None
        fields = rec["fields"]
        return {
            "note_id": note_id,
            "title": fields.get("title", {}).get("value", ""),
            "body": fields.get("body", {}).get("value", ""),
            "pinned": bool(fields.get("pinned", {}).get("value", False)),
            "tags": self._materialize_tags(rec),
        }

    def list_notes(self) -> List[dict]:
        out: List[dict] = []
        for nid in sorted(self._notes.keys()):
            item = self.get_note(nid)
            if item is not None:
                out.append(item)
        return out

    def _clone_note(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "fields": {k: dict(v) for k, v in rec["fields"].items()},
            "tag_adds": {k: list(v) for k, v in rec["tag_adds"].items()},
            "tag_removes": {k: list(v) for k, v in rec["tag_removes"].items()},
            "deleted_at": list(rec["deleted_at"]) if rec["deleted_at"] is not None else None,
            "max_ts": int(rec["max_ts"]),
        }

    def export_state(self) -> dict:
        return {
            "replica_id": self.replica_id,
            "clock": self._clock,
            "notes": {nid: self._clone_note(rec) for nid, rec in sorted(self._notes.items())},
        }

    def export_delta(self, since_ts: int = 0) -> dict:
        if since_ts <= 0:
            return self.export_state()
        notes = {
            nid: self._clone_note(rec)
            for nid, rec in sorted(self._notes.items())
            if rec["max_ts"] >= since_ts
        }
        return {"replica_id": self.replica_id, "clock": self._clock, "notes": notes}

    def merge(self, remote_state: dict) -> dict:
        remote_notes = remote_state.get("notes") or {}
        max_seen_ts = int(remote_state.get("clock") or 0)
        merged_count = 0

        for nid, rrec in remote_notes.items():
            rec = self._ensure_note(nid)
            merged_count += 1

            for field, rf in (rrec.get("fields") or {}).items():
                if field in LWW_FIELDS:
                    fts = int(rf["ts"])
                    frep = str(rf["replica"])
                    self._set_field_lww(rec, field, rf["value"], fts, frep)
                    if fts > max_seen_ts:
                        max_seen_ts = fts

            for tag, rdots in (rrec.get("tag_adds") or {}).items():
                adds = set(rec["tag_adds"].get(tag, []))
                for d in rdots:
                    adds.add(d)
                    dts, _ = _parse_dot_key(d)
                    if dts > max_seen_ts:
                        max_seen_ts = dts
                    if dts > rec["max_ts"]:
                        rec["max_ts"] = dts
                rec["tag_adds"][tag] = sorted(adds)

            for tag, rdots in (rrec.get("tag_removes") or {}).items():
                rems = set(rec["tag_removes"].get(tag, []))
                for d in rdots:
                    rems.add(d)
                    dts, _ = _parse_dot_key(d)
                    if dts > max_seen_ts:
                        max_seen_ts = dts
                    if dts > rec["max_ts"]:
                        rec["max_ts"] = dts
                rec["tag_removes"][tag] = sorted(rems)

            rdel = rrec.get("deleted_at")
            if rdel is not None:
                dts, drep = int(rdel[0]), str(rdel[1])
                if dts > max_seen_ts:
                    max_seen_ts = dts
                if dts > rec["max_ts"]:
                    rec["max_ts"] = dts
                if rec["deleted_at"] is None or _ver(dts, drep) > _ver(rec["deleted_at"][0], rec["deleted_at"][1]):
                    rec["deleted_at"] = [dts, drep]

            r_max = int(rrec.get("max_ts") or 0)
            if r_max > rec["max_ts"]:
                rec["max_ts"] = r_max
            if r_max > max_seen_ts:
                max_seen_ts = r_max

        if max_seen_ts > self._clock:
            self._clock = max_seen_ts
        return {"merged_notes": merged_count, "clock": self._clock}
