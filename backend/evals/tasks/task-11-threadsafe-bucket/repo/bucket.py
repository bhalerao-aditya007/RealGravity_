import threading

class TokenBucket:
    def __init__(self, capacity: float, rate_per_s: float) -> None:
        self.capacity = capacity
        self.rate = rate_per_s
        self.tokens = capacity
        self.last = 0.0

    def acquire(self, tokens: float, now: float) -> bool:
        if self.tokens >= tokens:
            self.tokens -= tokens
            return True
        return False
