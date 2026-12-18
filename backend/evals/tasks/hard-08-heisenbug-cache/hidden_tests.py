# RG_CANARY_HARD08_5e2d8b41c7a609f3
from __future__ import annotations

import threading

from cachepkg import (
    BackingDB,
    CacheConfig,
    CacheService,
    CacheStore,
    InvalidationBus,
    Metrics,
)
from cachepkg.storage import MISSING
from scheduler import DeterministicScheduler


def _make_system(initial: dict, hook):
    db = BackingDB(initial=initial, hook=hook)
    cache = CacheStore(hook=hook)
    bus = InvalidationBus(hook=hook)
    metrics = Metrics()
    svc = CacheService(db=db, cache=cache, bus=bus, metrics=metrics, config=CacheConfig(ttl_s=60.0))
    return db, cache, bus, metrics, svc


def test_500_deterministic_interleavings_zero_stale_reads():
    stale_reads = []

    for seed in range(500):
        sched = DeterministicScheduler(seed=seed)
        db, cache, _bus, _metrics, svc = _make_system({"k": "v1"}, hook=sched.hook)

        mode = seed % 3
        if mode == 0:
            # Classic read-miss vs write-invalidate race
            sched.spawn("R1", lambda: svc.read("k"))
            sched.spawn("W1", lambda: svc.write("k", "v2"))
        elif mode == 1:
            # Read-miss vs delete-invalidate race (no phantom resurrection)
            sched.spawn("R1", lambda: svc.read("k"))
            sched.spawn("D1", lambda: svc.delete("k"))
        else:
            # Concurrent double-write + two readers
            sched.spawn("R1", lambda: svc.read("k"))
            sched.spawn("W1", lambda: svc.write("k", "v2"))
            sched.spawn("W2", lambda: svc.write("k", "v3"))
            sched.spawn("R2", lambda: svc.read("k"))

        sched.run()

        # After all writes/deletes/reads have completed, a subsequent read MUST see the DB value!
        expected = db.raw_get("k", None)
        observed = svc.read("k")
        if observed != expected:
            stale_reads.append((seed, mode, expected, observed, sched.trace))
        cached = cache.peek_raw("k", MISSING)
        if cached is not MISSING and cached != expected:
            stale_reads.append((seed, f"cache_mismatch_{mode}", expected, cached, sched.trace))

    assert not stale_reads, (
        f"Detected {len(stale_reads)} stale read(s) across 500 interleavings; "
        f"first failure: seed={stale_reads[0][0]} mode={stale_reads[0][1]} "
        f"expected={stale_reads[0][2]!r} observed={stale_reads[0][3]!r}"
    )


def test_post_write_read_never_returns_stale_value():
    """Explicit deterministic proof: R1 reads v1, W1 writes v2 & finishes, R1 resumes, R2 reads."""
    pause_after_db_read = threading.Event()
    allow_r1_resume = threading.Event()
    r1_done = threading.Event()

    def hook(label: str) -> None:
        if threading.current_thread().name == "R1" and label.startswith("db:read"):
            # Let R1 finish reading from DB, pause right before cache.set
            return
        if threading.current_thread().name == "R1" and label == "cache:set:k":
            pause_after_db_read.set()
            allow_r1_resume.wait(timeout=1.0)

    db, cache, _bus, _metrics, svc = _make_system({"k": "v1"}, hook=hook)

    def r1_task():
        svc.read("k")
        r1_done.set()

    t_r1 = threading.Thread(target=r1_task, name="R1")
    t_r1.start()
    assert pause_after_db_read.wait(timeout=1.0)

    # While R1 holds stale "v1" about to populate cache, W1 commits "v2" and invalidates
    svc.write("k", "v2")
    assert db.raw_get("k") == "v2"

    # Now let R1 resume and attempt to populate cache with "v1"
    allow_r1_resume.set()
    t_r1.join(timeout=1.0)
    assert r1_done.is_set()

    # Subsequent read MUST return "v2", never stale "v1"
    assert svc.read("k") == "v2"
    assert svc.read("k") == "v2"


def test_caching_still_works_and_none_values_supported():
    db, cache, bus, metrics, svc = _make_system({"a": "hello", "empty": None}, hook=None)
    assert svc.read("a") == "hello"
    assert metrics.misses == 1
    assert svc.read("a") == "hello"
    assert metrics.hits == 1
    assert cache.size() >= 1

    # Explicit None value is cached distinctly from a miss
    assert svc.read("empty") is None
    misses_after_empty = metrics.misses
    assert svc.read("empty") is None
    assert metrics.misses == misses_after_empty

    # Missing key returns None
    assert svc.read("does_not_exist") is None

    # After write, cache is refreshed
    svc.write("a", "world")
    assert svc.read("a") == "world"
    assert svc.read("a") == "world"


def test_real_multithreaded_stress_no_permanent_stale_read():
    db, cache, _bus, _metrics, svc = _make_system({"k": 0}, hook=None)
    stop = threading.Event()
    errors = []

    def reader():
        while not stop.is_set():
            svc.read("k")

    def writer():
        for i in range(1, 300):
            svc.write("k", i)
        stop.set()

    readers = [threading.Thread(target=reader) for _ in range(4)]
    w = threading.Thread(target=writer)
    for r in readers:
        r.start()
    w.start()
    w.join()
    stop.set()
    for r in readers:
        r.join()

    expected = db.raw_get("k")
    assert expected == 299
    if svc.read("k") != expected:
        errors.append(f"stale read after writer finished: got {svc.read('k')}, expected {expected}")
    assert not errors, errors
