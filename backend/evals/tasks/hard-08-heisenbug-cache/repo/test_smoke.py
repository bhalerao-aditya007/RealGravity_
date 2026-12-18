"""Single-threaded smoke tests (intentionally insufficient to expose the race)."""
from cachepkg import BackingDB, CacheConfig, CacheService, CacheStore, InvalidationBus, Metrics


def test_single_threaded_read_write_delete():
    db = BackingDB({"k": "v1"})
    cache = CacheStore()
    bus = InvalidationBus()
    metrics = Metrics()
    svc = CacheService(db=db, cache=cache, bus=bus, metrics=metrics, config=CacheConfig(ttl_s=60.0))

    assert svc.read("k") == "v1"
    assert metrics.misses == 1
    assert metrics.hits == 0

    assert svc.read("k") == "v1"
    assert metrics.hits == 1

    svc.write("k", "v2")
    assert svc.read("k") == "v2"
    assert svc.read("k") == "v2"

    svc.delete("k")
    assert svc.read("k") is None
