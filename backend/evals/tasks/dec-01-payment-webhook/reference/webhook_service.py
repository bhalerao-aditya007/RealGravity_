"""Reference implementation: idempotent SQLite payment webhook processor with transactional outbox."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

VALID_EVENTS = frozenset({"payment.authorized", "payment.captured", "payment.refunded"})


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _hash_payload(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _validate_payload(payload: Dict[str, Any]) -> tuple[str, str, int, int]:
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")
    for req in ("payment_id", "event_type", "amount_cents", "seq"):
        if req not in payload:
            raise ValueError(f"Missing required field: {req}")
    payment_id = payload["payment_id"]
    event_type = payload["event_type"]
    amount_cents = payload["amount_cents"]
    seq = payload["seq"]
    if not isinstance(payment_id, str) or not payment_id.strip():
        raise ValueError("payment_id must be a non-empty string")
    if event_type not in VALID_EVENTS:
        raise ValueError(f"Invalid event_type: {event_type}")
    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents < 0:
        raise ValueError("amount_cents must be a non-negative integer")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise ValueError("seq must be a non-negative integer")
    return payment_id, event_type, amount_cents, seq


class PaymentWebhookProcessor:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
            timeout=30.0,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=10000")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS processed_events (
                    idempotency_key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    payment_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    response_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ledger (
                    payment_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    total_charged_cents INTEGER NOT NULL DEFAULT 0,
                    captured INTEGER NOT NULL DEFAULT 0,
                    last_seq INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    topic TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    published INTEGER NOT NULL DEFAULT 0
                );
                """
            )

    def handle_webhook(
        self,
        idempotency_key: str,
        payload: Dict[str, Any],
        crash_hook: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("idempotency_key must be a non-empty string")
        payment_id, event_type, amount_cents, seq = _validate_payload(payload)
        payload_hash = _hash_payload(payload)

        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._conn.execute(
                    "SELECT payload_hash, response_json FROM processed_events WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing is not None:
                    if existing["payload_hash"] != payload_hash:
                        raise ValueError(f"Idempotency key conflict for {idempotency_key}")
                    self._conn.execute("COMMIT")
                    resp = json.loads(existing["response_json"])
                    resp["duplicate"] = True
                    return resp

                ledger_row = self._conn.execute(
                    "SELECT state, total_charged_cents, captured, last_seq FROM ledger WHERE payment_id = ?",
                    (payment_id,),
                ).fetchone()

                outbox_id: Optional[int] = None
                if ledger_row is not None and seq < ledger_row["last_seq"]:
                    status = "ignored_stale"
                    state = ledger_row["state"]
                    total_charged = ledger_row["total_charged_cents"]
                else:
                    cur_state = ledger_row["state"] if ledger_row else "new"
                    cur_total = ledger_row["total_charged_cents"] if ledger_row else 0
                    cur_captured = bool(ledger_row["captured"]) if ledger_row else False

                    emit_outbox = False
                    if event_type == "payment.authorized":
                        if cur_captured:
                            status = "ignored_stale"
                            state = cur_state
                            total_charged = cur_total
                            next_captured = 1
                        else:
                            status = "accepted"
                            state = "authorized"
                            total_charged = cur_total
                            next_captured = 0
                            emit_outbox = True
                    elif event_type == "payment.captured":
                        if cur_captured:
                            status = "ignored_stale"
                            state = cur_state
                            total_charged = cur_total
                            next_captured = 1
                        else:
                            status = "accepted"
                            state = "captured"
                            total_charged = cur_total + amount_cents
                            next_captured = 1
                            emit_outbox = True
                    else:  # payment.refunded
                        if not cur_captured or amount_cents > cur_total:
                            status = "rejected"
                            state = cur_state
                            total_charged = cur_total
                            next_captured = 1 if cur_captured else 0
                        else:
                            status = "accepted"
                            state = "refunded"
                            total_charged = cur_total - amount_cents
                            next_captured = 1
                            emit_outbox = True

                    if status == "accepted":
                        self._conn.execute(
                            """
                            INSERT INTO ledger (payment_id, state, total_charged_cents, captured, last_seq)
                            VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT(payment_id) DO UPDATE SET
                                state = excluded.state,
                                total_charged_cents = excluded.total_charged_cents,
                                captured = excluded.captured,
                                last_seq = excluded.last_seq
                            """,
                            (payment_id, state, total_charged, next_captured, seq),
                        )
                        if crash_hook is not None:
                            crash_hook("after_ledger")
                        if emit_outbox:
                            outbox_payload = {
                                "payment_id": payment_id,
                                "event_type": event_type,
                                "amount_cents": amount_cents,
                                "seq": seq,
                                "state": state,
                                "total_charged_cents": total_charged,
                            }
                            cur = self._conn.execute(
                                "INSERT INTO outbox (idempotency_key, topic, payload_json, published) VALUES (?, ?, ?, 0)",
                                (idempotency_key, event_type, _canonical_json(outbox_payload)),
                            )
                            outbox_id = int(cur.lastrowid)
                            if crash_hook is not None:
                                crash_hook("after_outbox")

                response: Dict[str, Any] = {
                    "payment_id": payment_id,
                    "event_type": event_type,
                    "status": status,
                    "state": state,
                    "total_charged_cents": total_charged,
                    "duplicate": False,
                    "outbox_id": outbox_id,
                }
                self._conn.execute(
                    """
                    INSERT INTO processed_events
                        (idempotency_key, payload_hash, payment_id, event_type, seq, status, response_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        idempotency_key,
                        payload_hash,
                        payment_id,
                        event_type,
                        seq,
                        status,
                        _canonical_json(response),
                    ),
                )
                self._conn.execute("COMMIT")
                return response
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def get_payment(self, payment_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT payment_id, state, total_charged_cents, last_seq FROM ledger WHERE payment_id = ?",
                (payment_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "payment_id": row["payment_id"],
            "state": row["state"],
            "total_charged_cents": int(row["total_charged_cents"]),
            "last_seq": int(row["last_seq"]),
        }

    def fetch_pending_outbox(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, idempotency_key, topic, payload_json, published FROM outbox WHERE published = 0 ORDER BY id ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "idempotency_key": r["idempotency_key"],
                "topic": r["topic"],
                "payload": json.loads(r["payload_json"]),
                "published": bool(r["published"]),
            }
            for r in rows
        ]

    def mark_outbox_published(self, outbox_id: int) -> bool:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self._conn.execute(
                    "UPDATE outbox SET published = 1 WHERE id = ? AND published = 0",
                    (outbox_id,),
                )
                self._conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def publish_outbox(self, publisher: Callable[[Dict[str, Any]], None], limit: int = 100) -> int:
        pending = self.fetch_pending_outbox(limit=limit)
        published_count = 0
        for item in pending:
            try:
                publisher(item)
            except Exception:
                break
            if self.mark_outbox_published(item["id"]):
                published_count += 1
        return published_count

    def close(self) -> None:
        with self._lock:
            self._conn.close()
