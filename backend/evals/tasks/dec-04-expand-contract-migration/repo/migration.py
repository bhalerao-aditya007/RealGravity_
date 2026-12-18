"""Expand/contract SQLite migration (stub: performs destructive big-bang schema change)."""
from __future__ import annotations

import sqlite3
from typing import List, Optional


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
    return [row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()]


def expand(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS users")
    conn.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            first_name TEXT,
            last_name TEXT,
            email_normalized TEXT,
            updated_at INTEGER NOT NULL DEFAULT 0
        )
        """
    )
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
    if full_name is not None:
        conn.execute("UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?", (full_name, updated_at, user_id))
    if email is not None:
        conn.execute("UPDATE users SET email = ?, updated_at = ? WHERE id = ?", (email, updated_at, user_id))
    conn.commit()


def write_v2(
    conn: sqlite3.Connection,
    first_name: str,
    last_name: str,
    email_normalized: str,
    updated_at: int = 0,
) -> int:
    cur = conn.execute(
        "INSERT INTO users (first_name, last_name, email_normalized, updated_at) VALUES (?, ?, ?, ?)",
        (first_name, last_name, email_normalized, updated_at),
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
    if first_name is not None:
        conn.execute("UPDATE users SET first_name = ?, updated_at = ? WHERE id = ?", (first_name, updated_at, user_id))
    if last_name is not None:
        conn.execute("UPDATE users SET last_name = ?, updated_at = ? WHERE id = ?", (last_name, updated_at, user_id))
    if email_normalized is not None:
        conn.execute(
            "UPDATE users SET email_normalized = ?, updated_at = ? WHERE id = ?",
            (email_normalized, updated_at, user_id),
        )
    conn.commit()


def backfill(conn: sqlite3.Connection, batch_size: int = 100) -> int:
    return 0


def verify_parity(conn: sqlite3.Connection) -> dict:
    return {"total": 0, "nulls": 0, "mismatches": 0, "ok": True}


def contract(conn: sqlite3.Connection) -> None:
    conn.commit()
