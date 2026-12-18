# RG_CANARY_DEC04_d2a8b547e1c9f306
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from migration import (
    backfill,
    contract,
    expand,
    get_schema_columns,
    init_v1_schema,
    update_v1,
    update_v2,
    verify_parity,
    write_v1,
    write_v2,
)


def test_full_expand_backfill_contract_lifecycle(tmp_path: Path) -> None:
    db = tmp_path / "app.db"
    conn = sqlite3.connect(str(db))
    init_v1_schema(conn)

    id1 = write_v1(conn, "Ada Lovelace", "  Ada@Example.COM ", updated_at=1)
    id2 = write_v1(conn, "Madonna", "MADONNA@MUSIC.IO", updated_at=2)
    id3 = write_v1(conn, "Grace Murray Hopper", "Grace@Navy.MIL", updated_at=3)
    id4 = write_v1(conn, "Alan Turing", "alan@bletchley.uk", updated_at=4)

    expand(conn)
    # Idempotent expand
    expand(conn)
    cols = get_schema_columns(conn)
    assert {"full_name", "email", "first_name", "last_name", "email_normalized"}.issubset(cols)

    # Pre-existing rows not yet backfilled
    pre = verify_parity(conn)
    assert pre["ok"] is False
    assert pre["nulls"] == 4

    updated = backfill(conn, batch_size=2)
    assert updated == 4
    # Idempotent backfill
    assert backfill(conn, batch_size=2) == 0

    post = verify_parity(conn)
    assert post == {"total": 4, "nulls": 0, "mismatches": 0, "ok": True}

    contract(conn)
    v2_cols = get_schema_columns(conn)
    assert "full_name" not in v2_cols
    assert "email" not in v2_cols
    assert {"id", "first_name", "last_name", "email_normalized", "updated_at"}.issubset(v2_cols)

    rows = conn.execute(
        "SELECT id, first_name, last_name, email_normalized FROM users ORDER BY id ASC"
    ).fetchall()
    assert rows == [
        (id1, "Ada", "Lovelace", "ada@example.com"),
        (id2, "Madonna", "", "madonna@music.io"),
        (id3, "Grace", "Murray Hopper", "grace@navy.mil"),
        (id4, "Alan", "Turing", "alan@bletchley.uk"),
    ]

    # v2 writers still work after contract
    id5 = write_v2(conn, "Linus", "Torvalds", "LINUS@KERNEL.ORG", updated_at=5)
    assert id5 > id4
    assert conn.execute(
        "SELECT first_name, last_name, email_normalized FROM users WHERE id = ?", (id5,)
    ).fetchone() == ("Linus", "Torvalds", "linus@kernel.org")


def test_simultaneous_v1_and_v2_writers_stay_in_parity(tmp_path: Path) -> None:
    db = tmp_path / "dual.db"
    conn = sqlite3.connect(str(db))
    init_v1_schema(conn)
    expand(conn)

    # Raw SQL v1 insert (simulating legacy service still running!)
    conn.execute("INSERT INTO users (full_name, email, updated_at) VALUES ('Marie Curie', 'MARIE@LAB.FR', 10)")
    conn.commit()
    v1_id = conn.execute("SELECT id FROM users WHERE full_name = 'Marie Curie'").fetchone()[0]

    # v2 insert
    v2_id = write_v2(conn, "Nikola", "Tesla", "Nikola@Wardenclyffe.US", updated_at=11)

    # Cross-updates: v1 updates row written by v2; v2 updates row written by v1
    update_v1(conn, v2_id, full_name="Nikola X Tesla", email="NIKOLA@NEW.US", updated_at=12)
    update_v2(conn, v1_id, first_name="Marie", last_name="Sklodowska-Curie", email_normalized="m@paris.fr", updated_at=13)

    assert verify_parity(conn)["ok"] is True
    r1 = conn.execute("SELECT full_name, email, first_name, last_name, email_normalized FROM users WHERE id = ?", (v1_id,)).fetchone()
    assert r1 == ("Marie Sklodowska-Curie", "m@paris.fr", "Marie", "Sklodowska-Curie", "m@paris.fr")
    r2 = conn.execute("SELECT full_name, email, first_name, last_name, email_normalized FROM users WHERE id = ?", (v2_id,)).fetchone()
    assert r2 == ("Nikola X Tesla", "NIKOLA@NEW.US", "Nikola", "X Tesla", "nikola@new.us")


def test_contract_refuses_on_parity_failure(tmp_path: Path) -> None:
    db = tmp_path / "bad.db"
    conn = sqlite3.connect(str(db))
    init_v1_schema(conn)
    write_v1(conn, "Test User", "test@example.com")
    expand(conn)

    with pytest.raises(RuntimeError):
        contract(conn)
    # Table must still retain v1 columns!
    assert "full_name" in get_schema_columns(conn)


def test_concurrent_v1_v2_threads_during_backfill(tmp_path: Path) -> None:
    db = tmp_path / "conc.db"
    conn = sqlite3.connect(str(db), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL")
    init_v1_schema(conn)
    for i in range(20):
        write_v1(conn, f"Legacy User{i}", f"Legacy{i}@Example.com", updated_at=i)
    expand(conn)
    conn.close()

    errors = []

    def v1_writer() -> None:
        try:
            c = sqlite3.connect(str(db), timeout=30.0)
            c.execute("PRAGMA busy_timeout=10000")
            for i in range(15):
                write_v1(c, f"V1 User{i}", f"v1_{i}@TEST.COM", updated_at=100 + i)
            c.close()
        except Exception as exc:
            errors.append(exc)

    def v2_writer() -> None:
        try:
            c = sqlite3.connect(str(db), timeout=30.0)
            c.execute("PRAGMA busy_timeout=10000")
            for i in range(15):
                write_v2(c, f"V2First{i}", f"V2Last{i}", f"v2_{i}@TEST.COM", updated_at=200 + i)
            c.close()
        except Exception as exc:
            errors.append(exc)

    def backfiller() -> None:
        try:
            c = sqlite3.connect(str(db), timeout=30.0)
            c.execute("PRAGMA busy_timeout=10000")
            backfill(c, batch_size=5)
            c.close()
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=v1_writer)
    t2 = threading.Thread(target=v2_writer)
    t3 = threading.Thread(target=backfiller)
    t1.start(); t2.start(); t3.start()
    t1.join(); t2.join(); t3.join()

    assert not errors, f"Concurrent errors: {errors}"
    check = sqlite3.connect(str(db))
    backfill(check, batch_size=10)
    rep = verify_parity(check)
    assert rep["ok"] is True
    assert rep["total"] == 50
    contract(check)
    assert "full_name" not in get_schema_columns(check)
    assert check.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 50
