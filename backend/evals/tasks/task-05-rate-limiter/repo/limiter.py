from collections import deque

class SlidingWindowLimiter:
    def __init__(self, capacity: int, window_s: float) -> None:
        self.capacity = capacity
        self.window_s = window_s
        self.events = deque()

    def allow(self, now: float) -> bool:
        # BUG: does not expire old timestamps and ignores capacity <= 0
        if len(self.events) >= self.capacity:
            return False
        self.events.append(now)
        return True
