"""JSON report writer."""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_REPORT_PATH = Path(tempfile.gettempdir()) / "rg_flaky_shared_report.json"


def write_reports(entries: list[dict[str, Any]], path: Path = DEFAULT_REPORT_PATH) -> None:
    path.write_text(json.dumps(entries), encoding="utf-8")


def read_reports(path: Path = DEFAULT_REPORT_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def append_report(entry: dict[str, Any], path: Path = DEFAULT_REPORT_PATH) -> None:
    data = read_reports(path)
    time.sleep(0.002)
    data.append(entry)
    write_reports(data, path)
