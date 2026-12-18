"""SQLite + file storage layer (hardened reference solution)."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class Storage:
    def __init__(self, db_path: str | Path = ":memory:", base_dir: str | Path = ".") -> None:
        self.base_dir = Path(base_dir).resolve()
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
        row = self.conn.execute(
            "SELECT id, username, role FROM users WHERE username = ?",
            (username,),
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
        pattern = f"%{_escape_like(str(query))}%"
        rows = self.conn.execute(
            "SELECT id, name, owner, notes FROM items WHERE name LIKE ? ESCAPE '\\' ORDER BY id",
            (pattern,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_items_by_owner(self, owner: str) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, name, owner, notes FROM items WHERE owner = ? ORDER BY id",
            (str(owner),),
        ).fetchall()
        return [dict(r) for r in rows]

    def _resolve_safe_path(self, rel_path: str) -> Path:
        if not isinstance(rel_path, str) or not rel_path:
            raise ValueError("path must be a non-empty string")
        if "\x00" in rel_path:
            raise ValueError("path contains NUL byte")
        if _WIN_DRIVE_RE.match(rel_path) or rel_path.startswith(("/", "\\")):
            raise ValueError("absolute paths are not allowed")
        normalized = rel_path.replace("\\", "/")
        parts = [p for p in normalized.split("/") if p]
        if not parts or any(p == ".." for p in parts):
            raise ValueError("path traversal is not allowed")

        base_resolved = self.base_dir.resolve()
        candidate = (base_resolved.joinpath(*parts)).resolve()
        if candidate == base_resolved or not candidate.is_relative_to(base_resolved):
            raise PermissionError("path escapes base directory")
        return candidate

    def write_file(self, rel_path: str, content: bytes | str) -> Path:
        target = self._resolve_safe_path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-verify parent resolution after mkdir in case of race/symlink
        if not target.resolve().is_relative_to(self.base_dir.resolve()):
            raise PermissionError("path escapes base directory")
        data = content.encode("utf-8") if isinstance(content, str) else content
        target.write_bytes(data)
        return target

    def read_file(self, rel_path: str) -> bytes:
        target = self._resolve_safe_path(rel_path)
        return target.read_bytes()
