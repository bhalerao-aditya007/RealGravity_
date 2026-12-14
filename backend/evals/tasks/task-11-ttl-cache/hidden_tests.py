import pytest
from ttl_cache import TTLCache
def test_ttl_cache():
    with pytest.raises(ValueError):
        TTLCache(0)
    c = TTLCache(5.0)
    c.set("a", 1, 10.0)
    assert c.get("a", 14.9) == 1
    assert c.get("a", 15.0) is None
