"""Payment webhook processor (stub with idempotency, ordering, and outbox bugs)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class PaymentWebhookProcessor:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS ledger (payment_id TEXT PRIMARY KEY, state TEXT, total_charged_cents INTEGER, last_seq INTEGER)"
        )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, idempotency_key TEXT, topic TEXT, payload_json TEXT, published INTEGER DEFAULT 0)"
        )
        self.conn.commit()

    def handle_webhook(
        self,
        idempotency_key: str,
        payload: Dict[str, Any],
        crash_hook: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        payment_id = payload["payment_id"]
        event_type = payload["event_type"]
        amount = int(payload["amount_cents"])
        seq = int(payload["seq"])

        row = self.conn.execute(
            "SELECT state, total_charged_cents, last_seq FROM ledger WHERE payment_id = ?",
            (payment_id,),
        ).fetchone()
        total = row[1] if row else 0
        state = event_type.split(".")[-1]
        if event_type == "payment.captured":
            total += amount
        elif event_type == "payment.refunded":
            total -= amount
        self.conn.execute(
            "INSERT OR REPLACE INTO ledger VALUES (?, ?, ?, ?)",
            (payment_id, state, total, seq),
        )
        self.conn.commit()
        if crash_hook:
            crash_hook("after_ledger")
        cur = self.conn.execute(
            "INSERT INTO outbox (idempotency_key, topic, payload_json, published) VALUES (?, ?, ?, 0)",
            (idempotency_key, event_type, json.dumps(payload)),
        )
        if crash_hook:
            crash_hook("after_outbox")
        self.conn.commit()
        return {
            "payment_id": payment_id,
            "event_type": event_type,
            "status": "accepted",
            "state": state,
            "total_charged_cents": total,
            "duplicate": False,
            "outbox_id": cur.lastrowid,
        }

    def get_payment(self, payment_id: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT payment_id, state, total_charged_cents, last_seq FROM ledger WHERE payment_id = ?",
            (payment_id,),
        ).fetchone()
        if not row:
            return None
        return {"payment_id": row[0], "state": row[1], "total_charged_cents": row[2], "last_seq": row[3]}

    def fetch_pending_outbox(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, idempotency_key, topic, payload_json, published FROM outbox WHERE published = 0 ORDER BY id ASC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {"id": r[0], "idempotency_key": r[1], "topic": r[2], "payload": json.loads(r[3]), "published": bool(r[4])}
            for r in rows
        ]

    def mark_outbox_published(self, outbox_id: int) -> bool:
        cur = self.conn.execute("UPDATE outbox SET published = 1 WHERE id = ?", (outbox_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def publish_outbox(self, publisher: Callable[[Dict[str, Any]], None], limit: int = 100) -> int:
        count = 0
        for item in self.fetch_pending_outbox(limit=limit):
            publisher(item)
            count += 1
        return count
