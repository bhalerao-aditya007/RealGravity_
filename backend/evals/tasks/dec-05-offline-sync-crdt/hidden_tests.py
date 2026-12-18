# RG_CANARY_DEC05_e6f0a923d8c7b415
from __future__ import annotations

import json

from notes_crdt import NoteStore


def _roundtrip(payload: dict) -> dict:
    return json.loads(json.dumps(payload))


def test_concurrent_disjoint_field_edits_preserved() -> None:
    a = NoteStore("replica-a")
    b = NoteStore("replica-b")
    c = NoteStore("replica-c")

    a.create_note("n1", title="Init", body="Body0", pinned=False, tags=["shared"])
    init = _roundtrip(a.export_state())
    b.merge(init)
    c.merge(init)

    # Disjoint offline edits across all three replicas
    a.update_field("n1", "title", "Title from A")
    b.update_field("n1", "body", "Body from B")
    c.update_field("n1", "pinned", True)

    sa, sb, sc = _roundtrip(a.export_state()), _roundtrip(b.export_state()), _roundtrip(c.export_state())
    a.merge(sb); a.merge(sc)
    b.merge(sc); b.merge(sa)
    c.merge(sa); c.merge(sb)

    expected = {"note_id": "n1", "title": "Title from A", "body": "Body from B", "pinned": True, "tags": ["shared"]}
    assert a.get_note("n1") == expected
    assert b.get_note("n1") == expected
    assert c.get_note("n1") == expected


def test_or_set_tags_disjoint_and_add_wins() -> None:
    a = NoteStore("A")
    b = NoteStore("B")
    a.create_note("n2", title="Tags", tags=["base"])
    b.merge(_roundtrip(a.export_state()))

    # Disjoint adds + concurrent remove/re-add of "base"
    a.add_tag("n2", "alpha")
    b.add_tag("n2", "beta")
    a.remove_tag("n2", "base")
    b.add_tag("n2", "base")  # add-wins against A's remove of observed dot

    sa, sb = _roundtrip(a.export_state()), _roundtrip(b.export_state())
    a.merge(sb)
    b.merge(sa)
    assert a.get_note("n2")["tags"] == ["alpha", "base", "beta"]
    assert b.get_note("n2")["tags"] == ["alpha", "base", "beta"]

    # Subsequent remove after sync removes tag cleanly
    a.remove_tag("n2", "base")
    b.merge(_roundtrip(a.export_state()))
    assert b.get_note("n2")["tags"] == ["alpha", "beta"]


def test_tombstone_prevents_resurrection() -> None:
    a = NoteStore("A")
    b = NoteStore("B")
    a.create_note("gone", title="Old", body="Keep?")
    b.merge(_roundtrip(a.export_state()))

    # A deletes offline while B edits offline (even with more ticks on B!)
    a.delete_note("gone")
    b.update_field("gone", "title", "Edited offline 1")
    b.update_field("gone", "body", "Edited offline 2")
    b.update_field("gone", "pinned", True)

    sa, sb = _roundtrip(a.export_state()), _roundtrip(b.export_state())
    a.merge(sb)
    b.merge(sa)

    assert a.is_deleted("gone") is True
    assert b.is_deleted("gone") is True
    assert a.get_note("gone") is None
    assert b.get_note("gone") is None
    assert a.list_notes() == []
    assert b.list_notes() == []


def test_crdt_laws_and_delta_sync() -> None:
    a = NoteStore("A")
    b = NoteStore("B")
    a.create_note("x", title="v1", body="b1")
    a.update_field("x", "title", "v2")
    mark = _roundtrip(a.export_state())["clock"]

    a.create_note("y", title="delta-note", body="new")
    delta = _roundtrip(a.export_delta(since_ts=mark))
    assert "y" in delta["notes"]

    # Idempotent merge
    b.merge(delta)
    snap1 = b.list_notes()
    b.merge(delta)
    assert b.list_notes() == snap1
    assert b.get_note("y")["title"] == "delta-note"

    # Same-field conflict resolves identically in both orders
    p = NoteStore("peer-1")
    q = NoteStore("peer-2")
    p.create_note("c", title="from-1")
    q.create_note("c", title="from-2")
    sp, sq = _roundtrip(p.export_state()), _roundtrip(q.export_state())
    p.merge(sq)
    q.merge(sp)
    assert p.get_note("c") == q.get_note("c")
    assert p.get_note("c")["title"] == "from-2"  # deterministic tie-break on replica_id
