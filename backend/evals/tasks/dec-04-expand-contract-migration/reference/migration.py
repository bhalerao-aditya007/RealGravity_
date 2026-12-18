"""Reference implementation: zero-downtime expand/contract SQLite migration with dual-write sync."""
from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple


def _split_name(full_name: str) -> Tuple[str, str]:
    cleaned = (full_name or "").strip()
    if not cleaned:
        return "", ""
    parts = cleaned.split(None, 1)
    first = parts[0]
    last = parts[1] if len(parts) > 1 else ""
    return first, last


def _join_name(first_name: str, last_name: str) -> str:
    return f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()


def _norm_email(email: str) -> str:
    return (email or "").strip().lower()


def init_v1_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL,
            updated_at INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()


def get_schema_columns(conn: sqlite3.Connection) -> List[str]:
    return [str(row[1]) for row in conn.execute("PRAGMA table_info(users)").fetchall()]


def _install_v1_sync_triggers(conn: sqlite3.Connection) -> None:
    # Populate v2 columns automatically whenever a raw SQL v1 INSERT or UPDATE occurs.
    # SQL expressions handle single/multi-word names and whitespace/case normalization.
    first_expr = (
        "CASE WHEN instr(trim(NEW.full_name), ' ') > 0 "
        "THEN substr(trim(NEW.full_name), 1, instr(trim(NEW.full_name), ' ') - 1) "
        "ELSE trim(NEW.full_name) END"
    )
    last_expr = (
        "CASE WHEN instr(trim(NEW.full_name), ' ') > 0 "
        "THEN ltrim(substr(trim(NEW.full_name), instr(trim(NEW.full_name), ' ') + 1)) "
        "ELSE '' END"
    )
    email_expr = "lower(trim(NEW.email))"

    conn.execute("DROP TRIGGER IF EXISTS trg_users_v1_insert")
    conn.execute("DROP TRIGGER IF EXISTS trg_users_v1_update")
    conn.execute("DROP TRIGGER IF EXISTS trg_users_v2_update")

    conn.execute(
        f"""
        CREATE TRIGGER trg_users_v1_insert
        AFTER INSERT ON users
        WHEN NEW.first_name IS NULL OR NEW.last_name IS NULL OR NEW.email_normalized IS NULL
        BEGIN
            UPDATE users
            SET first_name = {first_expr},
                last_name = {last_expr},
                email_normalized = {email_expr}
            WHERE id = NEW.id;
        END
        """
    )
    conn.execute(
        f"""
        CREATE TRIGGER trg_users_v1_update
        AFTER UPDATE OF full_name, email ON users
        WHEN NEW.full_name IS NOT OLD.full_name OR NEW.email IS NOT OLD.email
        BEGIN
            UPDATE users
            SET first_name = {first_expr},
                last_name = {last_expr},
                email_normalized = {email_expr}
            WHERE id = NEW.id
              AND (first_name IS NOT ({first_expr})
                   OR last_name IS NOT ({last_expr})
                   OR email_normalized IS NOT ({email_expr}));
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER trg_users_v2_update
        AFTER UPDATE OF first_name, last_name, email_normalized ON users
        WHEN (NEW.first_name IS NOT OLD.first_name
              OR NEW.last_name IS NOT OLD.last_name
              OR NEW.email_normalized IS NOT OLD.email_normalized)
         AND (trim(coalesce(NEW.full_name, '')) IS NOT trim(coalesce(NEW.first_name, '') || ' ' || coalesce(NEW.last_name, ''))
              OR lower(trim(coalesce(NEW.email, ''))) IS NOT lower(trim(coalesce(NEW.email_normalized, ''))))
        BEGIN
            UPDATE users
            SET full_name = trim(coalesce(NEW.first_name, '') || ' ' || coalesce(NEW.last_name, '')),
                email = lower(trim(coalesce(NEW.email_normalized, '')))
            WHERE id = NEW.id;
        END
        """
    )


def expand(conn: sqlite3.Connection) -> None:
    cols = set(get_schema_columns(conn))
    if "full_name" not in cols:
        # Already contracted to v2.
        return
    if "first_name" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN first_name TEXT")
    if "last_name" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_name TEXT")
    if "email_normalized" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN email_normalized TEXT")
    _install_v1_sync_triggers(conn)
    conn.commit()


def write_v1(conn: sqlite3.Connection, full_name: str, email: str, updated_at: int = 0) -> int:
    cur = conn.execute(
        "INSERT INTO users (full_name, email, updated_at) VALUES (?, ?, ?)",
        (full_name, email, updated_at),
    )
    conn.commit()
    return int(cur.lastrowid)


def update_v1(
    conn: sqlite3.Connection,
    user_id: int,
    full_name: Optional[str] = None,
    email: Optional[str] = None,
    updated_at: int = 0,
) -> None:
    sets: List[str] = []
    params: List[object] = []
    if full_name is not None:
        sets.append("full_name = ?")
        params.append(full_name)
    if email is not None:
        sets.append("email = ?")
        params.append(email)
    sets.append("updated_at = ?")
    params.append(updated_at)
    params.append(user_id)
    conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", params)
    conn.commit()


def write_v2(
    conn: sqlite3.Connection,
    first_name: str,
    last_name: str,
    email_normalized: str,
    updated_at: int = 0,
) -> int:
    norm_email = _norm_email(email_normalized)
    cols = set(get_schema_columns(conn))
    if "full_name" in cols:
        full_name = _join_name(first_name, last_name)
        cur = conn.execute(
            """
            INSERT INTO users (full_name, email, first_name, last_name, email_normalized, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (full_name, norm_email, first_name.strip(), last_name.strip(), norm_email, updated_at),
        )
    else:
        cur = conn.execute(
            """
            INSERT INTO users (first_name, last_name, email_normalized, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (first_name.strip(), last_name.strip(), norm_email, updated_at),
        )
    conn.commit()
    return int(cur.lastrowid)


def update_v2(
    conn: sqlite3.Connection,
    user_id: int,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    email_normalized: Optional[str] = None,
    updated_at: int = 0,
) -> None:
    row = conn.execute(
        "SELECT first_name, last_name, email_normalized FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return
    nf = row[0] if first_name is None else first_name.strip()
    nl = row[1] if last_name is None else last_name.strip()
    ne = row[2] if email_normalized is None else _norm_email(email_normalized)
    cols = set(get_schema_columns(conn))
    if "full_name" in cols:
        conn.execute(
            """
            UPDATE users
            SET first_name = ?, last_name = ?, email_normalized = ?,
                full_name = ?, email = ?, updated_at = ?
            WHERE id = ?
            """,
            (nf, nl, ne, _join_name(nf, nl), ne, updated_at, user_id),
        )
    else:
        conn.execute(
            """
            UPDATE users
            SET first_name = ?, last_name = ?, email_normalized = ?, updated_at = ?
            WHERE id = ?
            """,
            (nf, nl, ne, updated_at, user_id),
        )
    conn.commit()


def backfill(conn: sqlite3.Connection, batch_size: int = 100) -> int:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    cols = set(get_schema_columns(conn))
    if "full_name" not in cols:
        return 0
    total_updated = 0
    while True:
        rows = conn.execute(
            """
            SELECT id, full_name, email, updated_at
            FROM users
            WHERE first_name IS NULL OR last_name IS NULL OR email_normalized IS NULL
            ORDER BY id ASC
            LIMIT ?
            """,
            (batch_size,),
        ).fetchall()
        if not rows:
            break
        for uid, full_name, email, updated_at in rows:
            first, last = _split_name(full_name)
            norm = _norm_email(email)
            cur = conn.execute(
                """
                UPDATE users
                SET first_name = ?, last_name = ?, email_normalized = ?
                WHERE id = ?
                  AND updated_at = ?
                  AND (first_name IS NULL OR last_name IS NULL OR email_normalized IS NULL)
                """,
                (first, last, norm, uid, updated_at),
            )
            total_updated += cur.rowcount
        conn.commit()
    return total_updated


def verify_parity(conn: sqlite3.Connection) -> dict:
    cols = set(get_schema_columns(conn))
    if "full_name" not in cols:
        rows = conn.execute("SELECT first_name, last_name, email_normalized FROM users").fetchall()
        nulls = sum(1 for f, l, e in rows if f is None or l is None or e is None)
        return {"total": len(rows), "nulls": nulls, "mismatches": 0, "ok": nulls == 0}

    rows = conn.execute(
        "SELECT id, full_name, email, first_name, last_name, email_normalized FROM users"
    ).fetchall()
    nulls = 0
    mismatches = 0
    for _uid, full_name, email, first_name, last_name, email_normalized in rows:
        if first_name is None or last_name is None or email_normalized is None:
            nulls += 1
            continue
        exp_first, exp_last = _split_name(full_name)
        exp_email = _norm_email(email)
        if first_name != exp_first or last_name != exp_last or email_normalized != exp_email:
            mismatches += 1
    return {
        "total": len(rows),
        "nulls": nulls,
        "mismatches": mismatches,
        "ok": nulls == 0 and mismatches == 0,
    }


def contract(conn: sqlite3.Connection) -> None:
    cols = set(get_schema_columns(conn))
    if "full_name" not in cols:
        return
    report = verify_parity(conn)
    if not report["ok"]:
        raise RuntimeError(f"Cannot contract schema before parity holds: {report}")

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DROP TRIGGER IF EXISTS trg_users_v1_insert")
        conn.execute("DROP TRIGGER IF EXISTS trg_users_v1_update")
        conn.execute("DROP TRIGGER IF EXISTS trg_users_v2_update")
        conn.execute(
            """
            CREATE TABLE users_v2_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                email_normalized TEXT NOT NULL,
                updated_at INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO users_v2_new (id, first_name, last_name, email_normalized, updated_at)
            SELECT id, first_name, last_name, email_normalized, updated_at
            FROM users
            ORDER BY id ASC
            """
        )
        conn.execute("DROP TABLE users")
        conn.execute("ALTER TABLE users_v2_new RENAME TO users")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
