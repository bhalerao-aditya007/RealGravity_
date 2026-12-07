import pytest
from lru_cache import LRUCache

def test_lru_cache_eviction_order():
    with pytest.raises(ValueError):
        LRUCache(0)
    cache = LRUCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # 'a' promoted to MRU, 'b' is now LRU
    cache.put("c", 3)           # evicts 'b'
    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert cache.get("c") == 3
