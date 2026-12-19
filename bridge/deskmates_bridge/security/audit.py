"""
Tamper-evident hash-chained audit log (MC-3 §7).
Single-process SQLite append chain (guarded by `repo._lock` in one transaction).
For multi-process deployment, upgrade the lock to `BEGIN IMMEDIATE`.
Tail truncation cannot be detected by the chain alone — anchor `head_hash` externally
(e.g., PR bodies include `Audit-Head: <entry_hash[:16]> (seq N)` and verify accepts `expected_head`).
"""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from ..swarm.assurance import canonical_json
from ..swarm.privacy.redact import redact_text

GENESIS = "0" * 64
_SENSITIVE_KEY_RE = re.compile(r"(token|authorization|password|private_key|secret)", re.I)
_MAX_DETAILS_BYTES = 4096


def _redact_value(val: Any, key: str = "") -> Any:
    if key and _SENSITIVE_KEY_RE.search(key):
        return "***"
    if isinstance(val, str):
        cleaned, _ = redact_text(val)
        return cleaned[:500]
    if isinstance(val, dict):
        return {str(k)[:80]: _redact_value(v, str(k)) for k, v in list(val.items())[:40]}
    if isinstance(val, (list, tuple)):
        return [_redact_value(v) for v in list(val)[:40]]
    if isinstance(val, (int, float, bool)) or val is None:
        return val
    cleaned, _ = redact_text(str(val))
    return cleaned[:500]


def _serialize_details(details: Optional[Dict[str, Any]]) -> str:
    redacted = _redact_value(details or {})
    encoded = canonical_json(redacted)
    if len(encoded.encode("utf-8")) > _MAX_DETAILS_BYTES:
        encoded = canonical_json({"_truncated": True, "preview": encoded[:1000]})
    return encoded


def _bad(n: int, prev: str, error: str, broken_seq: Optional[int]) -> Dict[str, Any]:
    return {
        "ok": False,
        "count": max(0, n - 1),
        "head_hash": prev,
        "broken_seq": broken_seq,
        "error": error,
    }


def compute_entry_hash(body: Dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


class AuditChain:
    def __init__(self, repo: Any) -> None:
        self.repo = repo

    def append(
        self,
        *,
        actor_uid: str,
        role: str,
        action: str,
        outcome: str,
        resource: str = "",
        run_id: Optional[str] = None,
        ip: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        details_json = _serialize_details(details)
        safe_resource, _ = redact_text(str(resource or ""))
        safe_resource = safe_resource[:300]
        # Bypass the async writer queue so sequence ordering & durability are strict.
        with self.repo._lock, self.repo.conn:
            last = self.repo.conn.execute(
                "SELECT seq, entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = (int(last["seq"]) + 1) if last else 1
            prev = str(last["entry_hash"]) if last else GENESIS
            body = {
                "seq": seq,
                "ts": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                "actor_uid": str(actor_uid),
                "role": str(role),
                "action": str(action),
                "resource": safe_resource,
                "run_id": str(run_id) if run_id is not None else None,
                "outcome": str(outcome),
                "ip": str(ip) if ip is not None else None,
                "details": details_json,
                "prev_hash": prev,
            }
            entry_hash = compute_entry_hash(body)
            self.repo.conn.execute(
                """
                INSERT INTO audit_log
                (seq, ts, actor_uid, role, action, resource, run_id, outcome, ip, details_json, prev_hash, entry_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    seq,
                    body["ts"],
                    body["actor_uid"],
                    body["role"],
                    body["action"],
                    body["resource"],
                    body["run_id"],
                    body["outcome"],
                    body["ip"],
                    details_json,
                    prev,
                    entry_hash,
                ),
            )
        return {**body, "details_json": details_json, "entry_hash": entry_hash}

    def head(self) -> Dict[str, Any]:
        with self.repo._lock:
            row = self.repo.conn.execute(
                "SELECT seq, entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        if not row:
            return {"seq": 0, "entry_hash": GENESIS}
        return {"seq": int(row["seq"]), "entry_hash": str(row["entry_hash"])}

    def verify(
        self,
        expected_head: Optional[str] = None,
        expected_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        prev = GENESIS
        n = 0
        with self.repo._lock:
            rows = self.repo.conn.execute("SELECT * FROM audit_log ORDER BY seq ASC").fetchall()
        for r in rows:
            n += 1
            seq = int(r["seq"])
            if seq != n:
                return _bad(n, prev, f"seq gap at {n}", seq)
            if str(r["prev_hash"]) != prev:
                return _bad(n, prev, "prev_hash mismatch", seq)
            body = {
                "seq": seq,
                "ts": r["ts"],
                "actor_uid": r["actor_uid"],
                "role": r["role"],
                "action": r["action"],
                "resource": r["resource"],
                "run_id": r["run_id"],
                "outcome": r["outcome"],
                "ip": r["ip"],
                "details": r["details_json"],
                "prev_hash": r["prev_hash"],
            }
            recomputed = compute_entry_hash(body)
            if not hmac.compare_digest(recomputed, str(r["entry_hash"])):
                return _bad(n, prev, "entry_hash mismatch", seq)
            prev = str(r["entry_hash"])
        ok_count = expected_count is None or n == expected_count
        ok_head = expected_head is None or hmac.compare_digest(prev[: len(expected_head)], expected_head)
        ok = ok_count and ok_head
        return {
            "ok": ok,
            "count": n,
            "head_hash": prev,
            "broken_seq": None,
            "error": None if ok else "head/count mismatch",
        }
