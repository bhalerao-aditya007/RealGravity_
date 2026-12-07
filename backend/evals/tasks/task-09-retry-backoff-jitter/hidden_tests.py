import pytest
from retry import retry_with_backoff

def test_retry_validation_and_transient_backoff():
    with pytest.raises(ValueError):
        retry_with_backoff(lambda: 1, max_retries=-1)

    calls = 0
    def non_transient():
        nonlocal calls
        calls += 1
        raise ValueError("bad input")

    with pytest.raises(ValueError):
        retry_with_backoff(non_transient, max_retries=3, sleep_fn=lambda _: None)
    assert calls == 1

    delays = []
    flaky_calls = 0
    def flaky():
        nonlocal flaky_calls
        flaky_calls += 1
        if flaky_calls < 3:
            raise TimeoutError("transient")
        return "ok"

    res = retry_with_backoff(flaky, max_retries=3, base_delay=0.5, sleep_fn=delays.append)
    assert res == "ok"
    assert delays == [0.5, 1.0]
