class TokenBucket:
    def __init__(self, capacity: float, rate_per_s: float) -> None:
        self.capacity = capacity
        self.rate = rate_per_s
    def consume(self, tokens: float, now: float) -> bool:
        return True
