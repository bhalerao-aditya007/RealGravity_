"""Thread-safe atomic JSON report writer."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

DEFAULT_REPORT_PATH = Path(tempfile.gettempdir()) / "rg_flaky_shared_report.json"

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.Lock] = {}


def _lock_for(path: Path) -> threading.Lock:
    resolved = path.resolve()
    with _LOCKS_GUARD:
        lock = _PATH_LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _PATH_LOCKS[resolved] = lock
        return lock


def _atomic_write(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".report_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def write_reports(entries: list[dict[str, Any]], path: Path = DEFAULT_REPORT_PATH) -> None:
    with _lock_for(path):
        _atomic_write(path, json.dumps(entries))


def read_reports(path: Path = DEFAULT_REPORT_PATH) -> list[dict[str, Any]]:
    with _lock_for(path):
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))


def append_report(entry: dict[str, Any], path: Path = DEFAULT_REPORT_PATH) -> None:
    with _lock_for(path):
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = []
        data.append(entry)
        _atomic_write(path, json.dumps(data))
