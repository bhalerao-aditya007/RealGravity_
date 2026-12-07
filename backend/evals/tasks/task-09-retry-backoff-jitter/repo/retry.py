import time
from typing import Callable, TypeVar

T = TypeVar("T")

def retry_with_backoff(
    fn: Callable[[], T],
    max_retries: int = 3,
    base_delay: float = 0.1,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    # BUG: swallows all exceptions, loops wrong count when max_retries == 0, ignores negative max_retries
    attempt = 0
    while True:
        try:
            return fn()
        except Exception:
            attempt += 1
            if attempt > max_retries:
                raise
            sleep_fn(base_delay)
