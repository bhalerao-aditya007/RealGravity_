"""Tamper-evident hash-chained audit log tests (MC-3 §7.5)."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from deskmates_bridge.security.audit import AuditChain
from deskmates_bridge.swarm.store.repo import SwarmRepository


def test_clean_chain_and_external_anchor():
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)
    e1 = audit.append(actor_uid="u1", role="developer", action="run.create", outcome="ok", run_id="r1")
    e2 = audit.append(actor_uid="u2", role="reviewer", action="plan.approve", outcome="ok", run_id="r1")
    res = audit.verify(expected_head=e2["entry_hash"][:16], expected_count=2)
    assert res["ok"] is True
    assert res["count"] == 2
    assert res["head_hash"] == e2["entry_hash"]
    # Truncation anchor check fails if count/head differs
    bad_anchor = audit.verify(expected_head=e1["entry_hash"][:16], expected_count=2)
    assert bad_anchor["ok"] is False


def test_append_only_triggers_block_update_and_delete():
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)
    audit.append(actor_uid="u1", role="admin", action="config.patch", outcome="ok")
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute("UPDATE audit_log SET action = 'tampered' WHERE seq = 1")
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute("DELETE FROM audit_log WHERE seq = 1")


def test_sql_tamper_detection_and_delete_gap(tmp_path: Path):
    db_file = tmp_path / "audit.db"
    repo = SwarmRepository(db_file)
    audit = AuditChain(repo)
    for i in range(5):
        audit.append(actor_uid=f"u{i}", role="developer", action="run.create", outcome="ok", details={"i": i})
    assert audit.verify()["ok"] is True

    # Simulate offline attacker dropping triggers and flipping a single byte in details_json.
    raw = sqlite3.connect(db_file)
    raw.execute("DROP TRIGGER audit_no_update")
    raw.execute("DROP TRIGGER audit_no_delete")
    raw.execute("UPDATE audit_log SET details_json = '{\"i\":9}' WHERE seq = 3")
    raw.commit()
    raw.close()

    bad = audit.verify()
    assert bad["ok"] is False
    assert bad["broken_seq"] == 3

    # Delete row 2 and verify sequence gap is caught.
    raw = sqlite3.connect(db_file)
    raw.execute("UPDATE audit_log SET details_json = '{\"i\":2}' WHERE seq = 3")
    raw.execute("DELETE FROM audit_log WHERE seq = 2")
    raw.commit()
    raw.close()
    gap = audit.verify()
    assert gap["ok"] is False
    assert gap["broken_seq"] is not None


def test_audit_redacts_secrets_and_sensitive_keys():
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)
    fake_gh = "ghs_" + "A" * 30
    row = audit.append(
        actor_uid="u1",
        role="admin",
        action="test.secret",
        outcome="ok",
        details={"msg": f"leaked {fake_gh}", "authorization": "Bearer super-secret-value", "nested": {"token": "abc"}},
    )
    assert fake_gh not in row["details_json"]
    assert "super-secret-value" not in row["details_json"]
    assert "***" in row["details_json"]


def test_concurrent_appends_stay_contiguous():
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)

    def _worker(tid: int) -> None:
        for i in range(15):
            audit.append(actor_uid=f"t{tid}", role="developer", action="concurrent.test", outcome="ok", details={"i": i})

    threads = [threading.Thread(target=_worker, args=(t,)) for t in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    res = audit.verify()
    assert res["ok"] is True
    assert res["count"] == 120
