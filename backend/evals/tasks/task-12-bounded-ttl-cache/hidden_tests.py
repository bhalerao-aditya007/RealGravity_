import pytest
from ttl_cache import TTLCache

def test_ttl_and_lru():
    c = TTLCache(max_size=2)
    c.set('a', 1, 5.0, 0.0)
    c.set('b', 2, 10.0, 0.0)
    assert c.get('a', 4.9) == 1
    c.set('c', 3, 10.0, 4.9)
    assert c.get('b', 4.9) is None
    assert c.get('a', 5.0) is None
    assert c.get('c', 5.0) == 3
