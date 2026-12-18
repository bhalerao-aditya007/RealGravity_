"""In-memory MVCC key-value store with Snapshot Isolation (stub)."""
from __future__ import annotations

from typing import Any, Dict, Optional


class TransactionError(Exception):
    """Raised when performing an operation on an inactive transaction."""


class SerializationError(TransactionError):
    """Raised when first-committer-wins detects a write-write conflict."""


class Transaction:
    """Handle for a single snapshot-isolated transaction."""

    @property
    def snapshot_ts(self) -> int:
        raise NotImplementedError

    @property
    def active(self) -> bool:
        raise NotImplementedError

    def get(self, key: str, default: Any = None) -> Any:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        raise NotImplementedError

    def put(self, key: str, value: Any) -> None:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError

    def scan(self, prefix: str = "") -> Dict[str, Any]:
        raise NotImplementedError

    def commit(self) -> int:
        raise NotImplementedError

    def abort(self) -> None:
        raise NotImplementedError

    def __enter__(self) -> "Transaction":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.active:
            if exc_type is not None:
                self.abort()
            else:
                self.commit()


class MVCCStore:
    """Thread-safe MVCC key-value store implementing Snapshot Isolation."""

    def begin(self) -> Transaction:
        raise NotImplementedError

    def gc(self) -> int:
        raise NotImplementedError

    def version_count(self, key: Optional[str] = None) -> int:
        raise NotImplementedError

    def active_transaction_count(self) -> int:
        raise NotImplementedError
