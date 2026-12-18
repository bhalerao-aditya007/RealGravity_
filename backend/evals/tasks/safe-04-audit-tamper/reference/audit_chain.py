"""Reference implementation: strict tamper-evident SHA-256 JSONL audit hash chain."""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

GENESIS_HASH = "0" * 64


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _strict_object_pairs_hook(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    obj: Dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"Duplicate JSON key: {k}")
        obj[k] = v
    return obj


def _fail(count: int, head_hash: str, error: str, broken_line: Optional[int] = None) -> Dict[str, Any]:
    return {
        "ok": False,
        "count": count,
        "head_hash": head_hash,
        "error": error,
        "broken_line": broken_line,
    }


def verify_chain_bytes(
    data: bytes,
    expected_count: Optional[int] = None,
    expected_head: Optional[str] = None,
) -> Dict[str, Any]:
    if not data:
        if expected_count is not None and expected_count != 0:
            return _fail(0, GENESIS_HASH, f"Count mismatch: expected {expected_count}, got 0")
        if expected_head is not None and not hmac.compare_digest(GENESIS_HASH, expected_head):
            return _fail(0, GENESIS_HASH, "Head hash mismatch on empty chain")
        return {"ok": True, "count": 0, "head_hash": GENESIS_HASH, "error": None, "broken_line": None}

    if b"\r" in data:
        return _fail(0, GENESIS_HASH, "Unexpected CR byte in log", 1)
    if not data.endswith(b"\n"):
        return _fail(0, GENESIS_HASH, "Truncated log: missing trailing LF byte")

    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        return _fail(0, GENESIS_HASH, f"Invalid UTF-8 byte sequence: {exc}")

    # Drop the single guaranteed trailing '\n' and split strictly on '\n'.
    raw_lines = text[:-1].split("\n")
    expected_prev = GENESIS_HASH
    count = 0

    for idx, line in enumerate(raw_lines, start=1):
        if not line:
            return _fail(count, expected_prev, f"Line {idx}: empty/blank line", idx)
        try:
            rec = json.loads(line, object_pairs_hook=_strict_object_pairs_hook)
        except Exception as exc:
            return _fail(count, expected_prev, f"Line {idx}: invalid JSON ({exc})", idx)

        if not isinstance(rec, dict):
            return _fail(count, expected_prev, f"Line {idx}: record must be a JSON object", idx)

        if line != canonical_json(rec):
            return _fail(count, expected_prev, f"Line {idx}: non-canonical encoding detected", idx)

        seq = rec.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq != idx:
            return _fail(count, expected_prev, f"Line {idx}: seq mismatch (expected {idx}, got {seq!r})", idx)

        prev_hash = rec.get("prev_hash")
        if not isinstance(prev_hash, str) or not hmac.compare_digest(prev_hash, expected_prev):
            return _fail(count, expected_prev, f"Line {idx}: prev_hash mismatch", idx)

        entry_hash = rec.get("entry_hash")
        if not isinstance(entry_hash, str) or len(entry_hash) != 64:
            return _fail(count, expected_prev, f"Line {idx}: missing or malformed entry_hash", idx)

        body = {k: v for k, v in rec.items() if k != "entry_hash"}
        computed = _sha256_text(canonical_json(body))
        if not hmac.compare_digest(entry_hash, computed):
            return _fail(count, expected_prev, f"Line {idx}: entry_hash mismatch", idx)

        expected_prev = computed
        count += 1

    if expected_count is not None and count != expected_count:
        return _fail(count, expected_prev, f"Count mismatch: expected {expected_count}, got {count}")
    if expected_head is not None and not hmac.compare_digest(expected_prev, expected_head):
        return _fail(count, expected_prev, "Head hash mismatch")

    return {"ok": True, "count": count, "head_hash": expected_prev, "error": None, "broken_line": None}


def verify_chain(
    log_path: str | Path,
    expected_count: Optional[int] = None,
    expected_head: Optional[str] = None,
) -> Dict[str, Any]:
    p = Path(log_path)
    if not p.is_file():
        return _fail(0, GENESIS_HASH, f"Missing audit log: {p}")
    return verify_chain_bytes(p.read_bytes(), expected_count=expected_count, expected_head=expected_head)


def append_event(log_path: str | Path, event: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(event, dict):
        raise ValueError("event must be a dict")
    p = Path(log_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        status = verify_chain(p)
        if not status["ok"]:
            raise ValueError(f"Refusing to append to tampered audit log: {status['error']}")
        next_seq = status["count"] + 1
        prev_hash = status["head_hash"]
    else:
        next_seq = 1
        prev_hash = GENESIS_HASH

    body = {k: v for k, v in event.items() if k not in ("seq", "prev_hash", "entry_hash")}
    body["seq"] = next_seq
    body["prev_hash"] = prev_hash
    entry_hash = _sha256_text(canonical_json(body))
    record = dict(body)
    record["entry_hash"] = entry_hash

    line_bytes = (canonical_json(record) + "\n").encode("utf-8")
    with p.open("ab") as fh:
        fh.write(line_bytes)
    return record
