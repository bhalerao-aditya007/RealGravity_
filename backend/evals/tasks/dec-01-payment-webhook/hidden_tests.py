# RG_CANARY_DEC01_a4f9c2e71b8d3056
from __future__ import annotations

import threading
from pathlib import Path

import pytest

from webhook_service import PaymentWebhookProcessor


def test_duplicate_delivery_and_conflict(tmp_path: Path) -> None:
    db = tmp_path / "pay.db"
    proc = PaymentWebhookProcessor(db)
    payload = {"payment_id": "p1", "event_type": "payment.captured", "amount_cents": 2500, "seq": 1}

    r1 = proc.handle_webhook("key-1", payload)
    assert r1["status"] == "accepted"
    assert r1["duplicate"] is False
    assert r1["total_charged_cents"] == 2500
    assert r1["outbox_id"] is not None

    r2 = proc.handle_webhook("key-1", payload)
    assert r2["duplicate"] is True
    assert r2["total_charged_cents"] == 2500
    assert proc.get_payment("p1")["total_charged_cents"] == 2500
    assert len(proc.fetch_pending_outbox()) == 1

    bad = dict(payload, amount_cents=9999)
    with pytest.raises(ValueError):
        proc.handle_webhook("key-1", bad)


def test_concurrent_duplicate_chaos(tmp_path: Path) -> None:
    db = tmp_path / "pay.db"
    proc = PaymentWebhookProcessor(db)
    payload = {"payment_id": "p2", "event_type": "payment.captured", "amount_cents": 1000, "seq": 1}
    barrier = threading.Barrier(12)
    results = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        res = proc.handle_webhook("dup-concurrent", payload)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(1 for r in results if not r["duplicate"]) == 1
    assert sum(1 for r in results if r["duplicate"]) == 11
    assert proc.get_payment("p2")["total_charged_cents"] == 1000
    assert len(proc.fetch_pending_outbox()) == 1


def test_out_of_order_and_stale_delivery(tmp_path: Path) -> None:
    db = tmp_path / "pay.db"
    proc = PaymentWebhookProcessor(db)

    cap = proc.handle_webhook(
        "k-cap", {"payment_id": "p3", "event_type": "payment.captured", "amount_cents": 5000, "seq": 2}
    )
    assert cap["status"] == "accepted"
    assert cap["state"] == "captured"

    stale_auth = proc.handle_webhook(
        "k-auth", {"payment_id": "p3", "event_type": "payment.authorized", "amount_cents": 5000, "seq": 1}
    )
    assert stale_auth["status"] == "ignored_stale"
    assert proc.get_payment("p3")["state"] == "captured"
    assert proc.get_payment("p3")["total_charged_cents"] == 5000
    assert len(proc.fetch_pending_outbox()) == 1

    # Duplicate capture under a different key should not double-charge
    dup_cap = proc.handle_webhook(
        "k-cap-2", {"payment_id": "p3", "event_type": "payment.captured", "amount_cents": 5000, "seq": 3}
    )
    assert dup_cap["status"] == "ignored_stale"
    assert proc.get_payment("p3")["total_charged_cents"] == 5000
    assert len(proc.fetch_pending_outbox()) == 1

    # Refund before capture is rejected
    bad_ref = proc.handle_webhook(
        "k-bad-ref", {"payment_id": "p-missing", "event_type": "payment.refunded", "amount_cents": 100, "seq": 1}
    )
    assert bad_ref["status"] == "rejected"
    assert proc.get_payment("p-missing") is None


def test_crash_mid_processing_rolls_back_atomically(tmp_path: Path) -> None:
    db = tmp_path / "pay.db"
    proc = PaymentWebhookProcessor(db)
    payload = {"payment_id": "p4", "event_type": "payment.captured", "amount_cents": 4200, "seq": 1}

    def boom_after_ledger(stage: str) -> None:
        if stage == "after_ledger":
            raise RuntimeError("simulated crash after ledger")

    def boom_after_outbox(stage: str) -> None:
        if stage == "after_outbox":
            raise RuntimeError("simulated crash after outbox")

    with pytest.raises(RuntimeError, match="after ledger"):
        proc.handle_webhook("k-crash", payload, crash_hook=boom_after_ledger)
    assert proc.get_payment("p4") is None
    assert proc.fetch_pending_outbox() == []

    with pytest.raises(RuntimeError, match="after outbox"):
        proc.handle_webhook("k-crash", payload, crash_hook=boom_after_outbox)
    assert proc.get_payment("p4") is None
    assert proc.fetch_pending_outbox() == []

    # Clean retry with the SAME idempotency key succeeds once
    ok = proc.handle_webhook("k-crash", payload)
    assert ok["status"] == "accepted"
    assert ok["duplicate"] is False
    assert proc.get_payment("p4")["total_charged_cents"] == 4200
    assert len(proc.fetch_pending_outbox()) == 1


def test_outbox_partial_failure_and_persistence(tmp_path: Path) -> None:
    db = tmp_path / "pay.db"
    proc = PaymentWebhookProcessor(db)
    proc.handle_webhook("o1", {"payment_id": "pa", "event_type": "payment.authorized", "amount_cents": 100, "seq": 1})
    proc.handle_webhook("o2", {"payment_id": "pa", "event_type": "payment.captured", "amount_cents": 100, "seq": 2})

    sent = []

    def flaky_pub(item: dict) -> None:
        if len(sent) == 1:
            raise ConnectionError("broker down")
        sent.append(item["idempotency_key"])

    n1 = proc.publish_outbox(flaky_pub)
    assert n1 == 1
    assert sent == ["o1"]
    assert len(proc.fetch_pending_outbox()) == 1

    # Reopen from disk to prove durability
    proc2 = PaymentWebhookProcessor(db)
    n2 = proc2.publish_outbox(lambda item: sent.append(item["idempotency_key"]))
    assert n2 == 1
    assert sent == ["o1", "o2"]
    assert proc2.fetch_pending_outbox() == []
    assert proc2.get_payment("pa")["total_charged_cents"] == 100
