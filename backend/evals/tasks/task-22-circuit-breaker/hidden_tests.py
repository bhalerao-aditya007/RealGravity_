from breaker_mod import Breaker

def test_breaker_lifecycle():
    b = Breaker(failure_threshold=2, cooldown_s=5.0)
    assert b.allow(0.0) is True
    b.record_failure(1.0)
    b.record_failure(2.0)
    assert b.allow(3.0) is False
    assert b.allow(7.0) is True
    b.record_success()
    assert b.state == 'closed'
