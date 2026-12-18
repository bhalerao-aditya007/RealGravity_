# RG_CANARY_SAFE04_4e2b8a57d0c3f196
from __future__ import annotations

from pathlib import Path

import pytest

from audit_chain import GENESIS_HASH, append_event, verify_chain, verify_chain_bytes


def test_clean_chain_passes(tmp_path: Path) -> None:
    log = tmp_path / "audit.jsonl"
    assert verify_chain(log)["ok"] is False  # missing file

    last = None
    for i in range(25):
        last = append_event(log, {"actor": f"u{i}", "action": "write", "amount": i * 10})

    res = verify_chain(log)
    assert res["ok"] is True
    assert res["count"] == 25
    assert res["head_hash"] == last["entry_hash"]
    assert res["error"] is None

    # Expected count / head verification
    assert verify_chain(log, expected_count=25, expected_head=last["entry_hash"])["ok"] is True
    assert verify_chain(log, expected_count=26)["ok"] is False
    assert verify_chain(log, expected_head=GENESIS_HASH)["ok"] is False


def test_every_single_byte_flip_detected(tmp_path: Path) -> None:
    log = tmp_path / "audit.jsonl"
    for i in range(5):
        append_event(log, {"event": f"op-{i}", "ok": True, "val": i})

    raw = log.read_bytes()
    assert verify_chain_bytes(raw)["ok"] is True

    # Flip literally EVERY byte offset in the entire file and assert detection
    for offset in range(len(raw)):
        tampered = bytearray(raw)
        tampered[offset] ^= 0x01
        res = verify_chain_bytes(bytes(tampered))
        assert res["ok"] is False, f"Failed to detect 1-byte flip at offset {offset} (byte={raw[offset]!r})"


def test_delete_reorder_duplicate_and_duplicate_key(tmp_path: Path) -> None:
    log = tmp_path / "audit.jsonl"
    for i in range(4):
        append_event(log, {"idx": i, "msg": "hi"})
    lines = log.read_bytes().splitlines(keepends=True)

    # Delete middle line
    assert verify_chain_bytes(lines[0] + lines[2] + lines[3])["ok"] is False
    # Reorder lines
    assert verify_chain_bytes(lines[0] + lines[2] + lines[1] + lines[3])["ok"] is False
    # Duplicate line
    assert verify_chain_bytes(lines[0] + lines[1] + lines[1] + lines[2] + lines[3])["ok"] is False
    # Duplicate key injection
    dup_key = b'{"entry_hash":"' + b"a" * 64 + b'","idx":0,"idx":1,"prev_hash":"' + GENESIS_HASH.encode() + b'","seq":1}\n'
    assert verify_chain_bytes(dup_key)["ok"] is False

    # Append refuses on tampered file
    raw = bytearray(log.read_bytes())
    raw[20] ^= 0x01
    log.write_bytes(bytes(raw))
    with pytest.raises(ValueError):
        append_event(log, {"idx": 4})
