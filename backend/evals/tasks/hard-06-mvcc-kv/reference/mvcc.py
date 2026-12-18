"""In-memory, thread-safe MVCC key-value store with Snapshot Isolation."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set


class TransactionError(Exception):
    """Raised when performing an operation on an inactive transaction."""


class SerializationError(TransactionError):
    """Raised when first-committer-wins detects a write-write conflict."""


_TOMBSTONE = object()


@dataclass(frozen=True)
class _Version:
    commit_ts: int
    value: Any  # _TOMBSTONE marks a committed deletion


class Transaction:
    """Snapshot-isolated transaction with read-your-own-writes and FCW commit."""

    def __init__(self, store: "MVCCStore", snapshot_ts: int) -> None:
        self._store = store
        self._snapshot_ts = snapshot_ts
        self._active = True
        self._write_set: Dict[str, Any] = {}

    @property
    def snapshot_ts(self) -> int:
        return self._snapshot_ts

    @property
    def active(self) -> bool:
        return self._active

    def _ensure_active(self) -> None:
        if not self._active:
            raise TransactionError("Transaction is no longer active")

    def get(self, key: str, default: Any = None) -> Any:
        with self._store._lock:
            self._ensure_active()
            if key in self._write_set:
                val = self._write_set[key]
                return default if val is _TOMBSTONE else val
            ver = self._store._find_visible_version(key, self._snapshot_ts)
            if ver is None or ver.value is _TOMBSTONE:
                return default
            return ver.value

    def exists(self, key: str) -> bool:
        with self._store._lock:
            self._ensure_active()
            if key in self._write_set:
                return self._write_set[key] is not _TOMBSTONE
            ver = self._store._find_visible_version(key, self._snapshot_ts)
            return ver is not None and ver.value is not _TOMBSTONE

    def put(self, key: str, value: Any) -> None:
        with self._store._lock:
            self._ensure_active()
            self._write_set[key] = value

    def delete(self, key: str) -> None:
        with self._store._lock:
            self._ensure_active()
            self._write_set[key] = _TOMBSTONE

    def scan(self, prefix: str = "") -> Dict[str, Any]:
        with self._store._lock:
            self._ensure_active()
            result: Dict[str, Any] = {}
            for key in self._store._versions:
                if not key.startswith(prefix):
                    continue
                if key in self._write_set:
                    val = self._write_set[key]
                    if val is not _TOMBSTONE:
                        result[key] = val
                else:
                    ver = self._store._find_visible_version(key, self._snapshot_ts)
                    if ver is not None and ver.value is not _TOMBSTONE:
                        result[key] = ver.value
            for key, val in self._write_set.items():
                if key.startswith(prefix) and key not in result and val is not _TOMBSTONE:
                    result[key] = val
            return result

    def commit(self) -> int:
        return self._store._commit(self)

    def abort(self) -> None:
        self._store._abort(self)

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

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._current_ts: int = 0
        # Map key -> list of _Version sorted ascending by commit_ts
        self._versions: Dict[str, List[_Version]] = {}
        # Track highest commit_ts ever written per key (survives GC of tombstones)
        self._latest_write_ts: Dict[str, int] = {}
        self._active: Set[Transaction] = set()

    def _find_visible_version(self, key: str, snapshot_ts: int) -> Optional[_Version]:
        chain = self._versions.get(key)
        if not chain:
            return None
        # Iterate from newest to oldest; chain is strictly ascending by commit_ts
        for ver in reversed(chain):
            if ver.commit_ts <= snapshot_ts:
                return ver
        return None

    def begin(self) -> Transaction:
        with self._lock:
            txn = Transaction(self, self._current_ts)
            self._active.add(txn)
            return txn

    def _commit(self, txn: Transaction) -> int:
        with self._lock:
            if not txn._active:
                raise TransactionError("Transaction is no longer active")
            if not txn._write_set:
                txn._active = False
                self._active.discard(txn)
                return txn._snapshot_ts

            # First-committer-wins conflict check across entire write set
            for key in txn._write_set:
                latest_ts = self._latest_write_ts.get(key, 0)
                if latest_ts > txn._snapshot_ts:
                    txn._active = False
                    txn._write_set.clear()
                    self._active.discard(txn)
                    raise SerializationError(f"Write-write conflict on key {key!r}")

            self._current_ts += 1
            commit_ts = self._current_ts
            for key, value in txn._write_set.items():
                chain = self._versions.setdefault(key, [])
                chain.append(_Version(commit_ts=commit_ts, value=value))
                self._latest_write_ts[key] = commit_ts

            txn._active = False
            txn._write_set.clear()
            self._active.discard(txn)
            return commit_ts

    def _abort(self, txn: Transaction) -> None:
        with self._lock:
            if not txn._active:
                raise TransactionError("Transaction is no longer active")
            txn._active = False
            txn._write_set.clear()
            self._active.discard(txn)

    def gc(self) -> int:
        with self._lock:
            if self._active:
                horizon = min(t.snapshot_ts for t in self._active)
            else:
                horizon = self._current_ts

            removed = 0
            empty_keys: List[str] = []
            for key, chain in self._versions.items():
                if not chain:
                    empty_keys.append(key)
                    continue
                # Split into versions <= horizon and versions > horizon
                floor_idx = -1
                for i, ver in enumerate(chain):
                    if ver.commit_ts <= horizon:
                        floor_idx = i
                    else:
                        break
                if floor_idx == -1:
                    # All versions are strictly newer than horizon; keep them all
                    continue
                floor_ver = chain[floor_idx]
                newer = chain[floor_idx + 1 :]
                if floor_ver.value is _TOMBSTONE:
                    # Floor is a tombstone at or before horizon: no active/future txn sees it
                    new_chain = newer
                else:
                    new_chain = [floor_ver] + newer
                removed += len(chain) - len(new_chain)
                if new_chain:
                    self._versions[key] = new_chain
                else:
                    empty_keys.append(key)

            for key in empty_keys:
                self._versions.pop(key, None)
            return removed

    def version_count(self, key: Optional[str] = None) -> int:
        with self._lock:
            if key is not None:
                return len(self._versions.get(key, ()))
            return sum(len(chain) for chain in self._versions.values())

    def active_transaction_count(self) -> int:
        with self._lock:
            return len(self._active)
