import pytest
from pool_mod import ConnPool

def test_pool_reuse_and_expiry():
    p = ConnPool(max_size=1, max_idle_s=10.0)
    c1 = p.acquire(0.0)
    with pytest.raises(RuntimeError):
        p.acquire(1.0)
    p.release(c1, 2.0)
    assert p.acquire(5.0) == c1
    p.release(c1, 5.0)
    c2 = p.acquire(20.0)
    assert c2 != c1
