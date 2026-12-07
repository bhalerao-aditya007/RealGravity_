import pytest
from limiter import SlidingWindowLimiter

def test_sliding_window_expiry_and_validation():
    with pytest.raises(ValueError):
        SlidingWindowLimiter(0, 1.0)
    with pytest.raises(ValueError):
        SlidingWindowLimiter(2, 0.0)
    lim = SlidingWindowLimiter(2, 10.0)
    assert lim.allow(0.0) is True
    assert lim.allow(5.0) is True
    assert lim.allow(9.0) is False
    assert lim.allow(10.1) is True
