from scheduler import TokenWindow, current_bucket


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_token_active_before_ttl():
    clock = _FakeClock()
    win = TokenWindow(ttl_s=0.008, clock=clock)
    clock.advance(0.003)
    assert not win.is_expired()


def test_token_expires_after_ttl():
    clock = _FakeClock()
    win = TokenWindow(ttl_s=0.015, clock=clock)
    clock.advance(0.025)
    assert win.is_expired()


def test_remaining_seconds_positive():
    clock = _FakeClock()
    win = TokenWindow(ttl_s=0.010, clock=clock)
    clock.advance(0.002)
    assert win.remaining() > 0.0


def test_batch_same_window_bucket():
    clock = _FakeClock(start=100.2)
    b1 = current_bucket(width_s=1, clock=clock)
    clock.advance(0.01)
    b2 = current_bucket(width_s=1, clock=clock)
    assert b1 == b2
