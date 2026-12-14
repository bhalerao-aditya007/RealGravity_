class IdempotencyStore:
    def __init__(self, ttl_s: float = 60.0):
        self.ttl_s = ttl_s
    def run(self, key: str, payload_hash: str, fn, now: float):
        return fn()
