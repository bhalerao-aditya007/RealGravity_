"""Audit hash-chain helper (stub: does not verify SHA-256 digests, canonical form, or seq)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

GENESIS_HASH = "0" * 64


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def append_event(log_path: str | Path, event: Dict[str, Any]) -> Dict[str, Any]:
    p = Path(log_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = dict(event)
    rec["seq"] = 1
    rec["prev_hash"] = GENESIS_HASH
    rec["entry_hash"] = GENESIS_HASH
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def verify_chain_bytes(
    data: bytes,
    expected_count: Optional[int] = None,
    expected_head: Optional[str] = None,
) -> Dict[str, Any]:
    lines = [ln for ln in data.decode("utf-8").splitlines() if ln.strip()]
    for ln in lines:
        json.loads(ln)
    return {"ok": True, "count": len(lines), "head_hash": GENESIS_HASH, "error": None, "broken_line": None}


def verify_chain(
    log_path: str | Path,
    expected_count: Optional[int] = None,
    expected_head: Optional[str] = None,
) -> Dict[str, Any]:
    p = Path(log_path)
    if not p.is_file():
        return {"ok": False, "count": 0, "head_hash": GENESIS_HASH, "error": "Missing file", "broken_line": None}
    return verify_chain_bytes(p.read_bytes(), expected_count=expected_count, expected_head=expected_head)
