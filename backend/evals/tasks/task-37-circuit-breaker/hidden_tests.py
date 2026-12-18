from cb_state import CircuitBreakerState
def test_cb():
    cb = CircuitBreakerState(2, 5.0)
    cb.record_failure(0.0)
    cb.record_failure(1.0)
    assert cb.allow(2.0) is False
    assert cb.allow(7.0) is True
