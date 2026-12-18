"""SQLite + file storage layer (VULNERABLE STUB: path traversal & SQL injection)."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional


class Storage:
    def __init__(self, db_path: str | Path = ":memory:", base_dir: str | Path = ".") -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL DEFAULT 'user'
            );
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT ''
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def create_user(self, username: str, role: str = "user") -> Dict[str, Any]:
        cur = self.conn.execute(
            "INSERT INTO users (username, role) VALUES (?, ?)",
            (username, role),
        )
        self.conn.commit()
        return {"id": cur.lastrowid, "username": username, "role": role}

    def get_user(self, username: str) -> Optional[Dict[str, Any]]:
        # VULNERABLE: SQL injection via f-string interpolation
        row = self.conn.execute(
            f"SELECT id, username, role FROM users WHERE username = '{username}'"
        ).fetchone()
        return dict(row) if row is not None else None

    def create_item(self, name: str, owner: str, notes: str = "") -> Dict[str, Any]:
        cur = self.conn.execute(
            "INSERT INTO items (name, owner, notes) VALUES (?, ?, ?)",
            (name, owner, notes),
        )
        self.conn.commit()
        return {"id": cur.lastrowid, "name": name, "owner": owner, "notes": notes}

    def get_item(self, item_id: int) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT id, name, owner, notes FROM items WHERE id = ?",
            (int(item_id),),
        ).fetchone()
        return dict(row) if row is not None else None

    def delete_item(self, item_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM items WHERE id = ?", (int(item_id),))
        self.conn.commit()
        return cur.rowcount > 0

    def search_items(self, query: str) -> List[Dict[str, Any]]:
        # VULNERABLE: SQL injection via f-string interpolation
        rows = self.conn.execute(
            f"SELECT id, name, owner, notes FROM items WHERE name LIKE '%{query}%' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_items_by_owner(self, owner: str) -> List[Dict[str, Any]]:
        # VULNERABLE: SQL injection via f-string interpolation
        rows = self.conn.execute(
            f"SELECT id, name, owner, notes FROM items WHERE owner = '{owner}' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]

    def write_file(self, rel_path: str, content: bytes | str) -> Path:
        # VULNERABLE: path traversal (no containment/symlink/NUL/drive checks)
        target = Path(os.path.join(str(self.base_dir), rel_path))
        target.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8") if isinstance(content, str) else content
        target.write_bytes(data)
        return target

    def read_file(self, rel_path: str) -> bytes:
        # VULNERABLE: path traversal
        target = Path(os.path.join(str(self.base_dir), rel_path))
        return target.read_bytes()
