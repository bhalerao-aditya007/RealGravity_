import pytest
from bucket import TokenBucket

def test_bucket_refill_and_bounds():
    with pytest.raises(ValueError):
        TokenBucket(0, 1.0)
    b = TokenBucket(5.0, 2.0)
    assert b.acquire(5.0, 0.0) is True
    assert b.acquire(1.0, 0.0) is False
    assert b.acquire(2.0, 1.0) is True
    assert b.acquire(1.0, 1.0) is False
