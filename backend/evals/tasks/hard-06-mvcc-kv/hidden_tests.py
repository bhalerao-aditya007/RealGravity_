# RG_CANARY_HARD06_3c8e51a9d02f7b44
from __future__ import annotations

import random
import threading
from typing import Dict, List

import pytest

from mvcc import MVCCStore, SerializationError, TransactionError


def test_repeatable_read_and_snapshot_isolation():
    store = MVCCStore()
    t0 = store.begin()
    t0.put("a", 1)
    t0.put("b", 2)
    t0.commit()

    reader = store.begin()
    assert reader.get("a") == 1
    assert reader.get("b") == 2
    assert reader.scan() == {"a": 1, "b": 2}

    writer = store.begin()
    writer.put("a", 100)
    writer.delete("b")
    writer.put("c", 300)
    writer.commit()

    # Reader still observes its original snapshot (repeatable read, no phantom)
    assert reader.get("a") == 1
    assert reader.get("b") == 2
    assert reader.exists("b") is True
    assert reader.get("c", "missing") == "missing"
    assert reader.exists("c") is False
    assert reader.scan() == {"a": 1, "b": 2}
    reader.commit()

    fresh = store.begin()
    assert fresh.scan() == {"a": 100, "c": 300}
    assert fresh.exists("b") is False
    fresh.commit()


def test_read_your_own_writes_and_none_values():
    store = MVCCStore()
    t = store.begin()
    assert t.exists("x") is False
    assert t.get("x", "sentinel") == "sentinel"

    t.put("x", None)
    assert t.exists("x") is True
    assert t.get("x", "sentinel") is None
    assert t.scan() == {"x": None}

    # Invisible to concurrent reader until commit
    other = store.begin()
    assert other.exists("x") is False

    t.put("y", "v1")
    t.put("y", "v2")
    t.delete("y")
    assert t.exists("y") is False
    assert t.get("y", "gone") == "gone"
    assert t.scan() == {"x": None}

    t.commit()
    assert other.exists("x") is False
    other.abort()

    after = store.begin()
    assert after.exists("x") is True
    assert after.get("x", "sentinel") is None
    assert after.exists("y") is False
    after.commit()


def test_lost_update_forbidden_first_committer_wins():
    store = MVCCStore()
    init = store.begin()
    init.put("counter", 10)
    init.commit()

    t1 = store.begin()
    t2 = store.begin()

    v1 = t1.get("counter")
    v2 = t2.get("counter")
    assert v1 == 10 and v2 == 10

    t1.put("counter", v1 + 1)
    t2.put("counter", v2 + 5)

    t1.commit()
    with pytest.raises(SerializationError):
        t2.commit()

    assert t2.active is False
    check = store.begin()
    assert check.get("counter") == 11
    check.commit()


def test_delete_and_same_value_conflicts():
    store = MVCCStore()
    init = store.begin()
    init.put("k", "v")
    init.commit()

    # Delete vs put on existing key
    t1 = store.begin()
    t2 = store.begin()
    t1.delete("k")
    t2.put("k", "v2")
    t1.commit()
    with pytest.raises(SerializationError):
        t2.commit()

    # Put vs delete on non-existent key
    t3 = store.begin()
    t4 = store.begin()
    t3.put("ghost", 1)
    t4.delete("ghost")
    t3.commit()
    with pytest.raises(SerializationError):
        t4.commit()

    # Same-value overwrite still conflicts
    t5 = store.begin()
    t6 = store.begin()
    t5.put("ghost", 1)
    t6.put("ghost", 1)
    t5.commit()
    with pytest.raises(SerializationError):
        t6.commit()


def test_write_skew_is_allowed():
    """Classic Snapshot Isolation test: disjoint write sets commit cleanly."""
    store = MVCCStore()
    init = store.begin()
    init.put("doc_alice", True)
    init.put("doc_bob", True)
    init.commit()

    t1 = store.begin()
    t2 = store.begin()

    # Both observe both doctors on call
    assert t1.get("doc_alice") is True and t1.get("doc_bob") is True
    assert t2.get("doc_alice") is True and t2.get("doc_bob") is True

    # Each takes a different doctor off call
    t1.put("doc_alice", False)
    t2.put("doc_bob", False)

    t1.commit()
    t2.commit()  # MUST succeed under Snapshot Isolation!

    check = store.begin()
    assert check.get("doc_alice") is False
    assert check.get("doc_bob") is False
    check.commit()


def test_multi_key_atomicity_on_conflict():
    store = MVCCStore()
    init = store.begin()
    init.put("a", 0)
    init.put("b", 0)
    init.commit()

    t1 = store.begin()
    t2 = store.begin()

    t1.put("a", 1)
    t1.put("b", 1)
    t1.put("new_key", 99)

    t2.put("b", 2)
    t2.commit()

    with pytest.raises(SerializationError):
        t1.commit()

    check = store.begin()
    assert check.get("a") == 0
    assert check.get("b") == 2
    assert check.exists("new_key") is False
    check.commit()


def test_readonly_txn_does_not_conflict_or_advance_ts():
    store = MVCCStore()
    init = store.begin()
    init.put("k", 1)
    c1 = init.commit()

    ro = store.begin()
    assert ro.get("k") == 1
    w = store.begin()
    w.put("k", 2)
    c2 = w.commit()
    assert c2 > c1

    assert ro.commit() == ro.snapshot_ts
    assert store.active_transaction_count() == 0

    w2 = store.begin()
    assert w2.snapshot_ts == c2
    w2.commit()


def test_gc_respects_active_snapshots_and_reclaims_tombstones():
    store = MVCCStore()

    t1 = store.begin()
    t1.put("k", "v1")
    t1.commit()

    t2 = store.begin()
    t2.put("k", "v2")
    t2.commit()

    # Active reader pinned at v2
    old_reader = store.begin()
    assert old_reader.get("k") == "v2"

    t3 = store.begin()
    t3.put("k", "v3")
    t3.commit()

    t4 = store.begin()
    t4.delete("k")
    t4.commit()

    assert store.version_count("k") == 4
    removed = store.gc()
    # v1 is strictly older than old_reader's horizon (v2), so v1 must be dropped.
    # v2, v3, tombstone@t4 must remain.
    assert removed == 1
    assert store.version_count("k") == 3
    assert old_reader.get("k") == "v2"

    # Close old reader: now horizon moves past tombstone -> ALL versions reclaimable
    old_reader.commit()
    removed2 = store.gc()
    assert removed2 == 3
    assert store.version_count("k") == 0
    assert store.version_count() == 0

    # Deleted key stays absent and conflict detection survives GC
    after = store.begin()
    assert after.exists("k") is False
    after.commit()


def test_gc_preserves_conflict_detection_after_tombstone_gc():
    store = MVCCStore()
    t0 = store.begin()
    t0.put("k", "v0")
    t0.commit()

    stale = store.begin()
    # Another txn deletes k and commits
    deleter = store.begin()
    deleter.delete("k")
    deleter.commit()

    # Even if stale is active, GC keeps tombstone; verify stale still conflicts
    store.gc()
    stale.put("k", "resurrect")
    with pytest.raises(SerializationError):
        stale.commit()


def test_lifecycle_errors_and_context_manager():
    store = MVCCStore()
    with store.begin() as tx:
        tx.put("a", 1)
    assert tx.active is False

    with pytest.raises(TransactionError):
        tx.get("a")
    with pytest.raises(TransactionError):
        tx.put("a", 2)
    with pytest.raises(TransactionError):
        tx.delete("a")
    with pytest.raises(TransactionError):
        tx.exists("a")
    with pytest.raises(TransactionError):
        tx.scan()
    with pytest.raises(TransactionError):
        tx.commit()
    with pytest.raises(TransactionError):
        tx.abort()

    with pytest.raises(RuntimeError):
        with store.begin() as tx2:
            tx2.put("a", 999)
            raise RuntimeError("boom")
    assert tx2.active is False
    assert store.active_transaction_count() == 0

    check = store.begin()
    assert check.get("a") == 1
    check.commit()


def test_randomized_interleaving_against_reference_model():
    rng = random.Random(20250601)
    keys = [f"k{i}" for i in range(6)]

    for _ in range(120):
        store = MVCCStore()
        # Reference history: list of snapshots (dict[str, object]) indexed by ts (0..current_ts)
        history: List[Dict[str, object]] = [{}]
        latest_write_ts: Dict[str, int] = {}
        active: List[tuple] = []  # (txn, snap_ts, write_set)

        for _step in range(30):
            op = rng.choice(["begin", "get", "exists", "put", "delete", "scan", "commit", "abort", "gc"])
            if op == "begin" or not active:
                t = store.begin()
                assert t.snapshot_ts == len(history) - 1
                active.append((t, t.snapshot_ts, {}))
            elif op == "gc":
                store.gc()
            else:
                idx = rng.randrange(len(active))
                t, snap_ts, wset = active[idx]
                base = history[snap_ts]
                k = rng.choice(keys)
                if op == "get":
                    expected = wset[k] if k in wset else base.get(k, "__absent__")
                    if expected == "__del__":
                        expected = "__absent__"
                    assert t.get(k, "__absent__") == expected
                elif op == "exists":
                    if k in wset:
                        exp = wset[k] != "__del__"
                    else:
                        exp = k in base
                    assert t.exists(k) is exp
                elif op == "put":
                    val = rng.choice([None, rng.randint(0, 50), "s"])
                    t.put(k, val)
                    wset[k] = val
                elif op == "delete":
                    t.delete(k)
                    wset[k] = "__del__"
                elif op == "scan":
                    exp_map = dict(base)
                    for wk, wv in wset.items():
                        if wv == "__del__":
                            exp_map.pop(wk, None)
                        else:
                            exp_map[wk] = wv
                    assert t.scan("k") == exp_map
                elif op == "abort":
                    t.abort()
                    active.pop(idx)
                elif op == "commit":
                    active.pop(idx)
                    if not wset:
                        assert t.commit() == snap_ts
                    else:
                        conflict = any(latest_write_ts.get(wk, 0) > snap_ts for wk in wset)
                        if conflict:
                            with pytest.raises(SerializationError):
                                t.commit()
                        else:
                            cts = t.commit()
                            assert cts == len(history)
                            new_snap = dict(history[-1])
                            for wk, wv in wset.items():
                                if wv == "__del__":
                                    new_snap.pop(wk, None)
                                else:
                                    new_snap[wk] = wv
                                latest_write_ts[wk] = cts
                            history.append(new_snap)

        for t, _, _ in active:
            t.abort()
        store.gc()


def test_multithreaded_counter_no_lost_updates():
    store = MVCCStore()
    init = store.begin()
    init.put("n", 0)
    init.commit()

    num_threads = 8
    increments_per_thread = 40
    barrier = threading.Barrier(num_threads)

    def worker() -> None:
        barrier.wait()
        for _ in range(increments_per_thread):
            while True:
                tx = store.begin()
                cur = tx.get("n")
                tx.put("n", cur + 1)
                try:
                    tx.commit()
                    break
                except SerializationError:
                    continue

    threads = [threading.Thread(target=worker) for _ in range(num_threads)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    check = store.begin()
    assert check.get("n") == num_threads * increments_per_thread
    check.commit()
    assert store.active_transaction_count() == 0
