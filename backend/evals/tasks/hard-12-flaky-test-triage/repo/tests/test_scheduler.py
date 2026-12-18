import time

from scheduler import TokenWindow, current_bucket


def test_token_active_before_ttl():
    win = TokenWindow(ttl_s=0.008)
    time.sleep(0.003)
    assert not win.is_expired()


def test_token_expires_after_ttl():
    win = TokenWindow(ttl_s=0.015)
    time.sleep(0.025)
    assert win.is_expired()


def test_remaining_seconds_positive():
    win = TokenWindow(ttl_s=0.010)
    time.sleep(0.002)
    assert win.remaining() > 0.0


def test_batch_same_window_bucket():
    b1 = current_bucket(width_s=1)
    time.sleep(0.01)
    b2 = current_bucket(width_s=1)
    assert b1 == b2
