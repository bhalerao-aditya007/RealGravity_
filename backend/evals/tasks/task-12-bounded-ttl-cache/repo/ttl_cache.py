class TTLCache:
    def __init__(self, max_size: int = 16) -> None:
        self.max_size = max_size
        self.store = {}

    def set(self, key: str, value, ttl_s: float, now: float) -> None:
        self.store[key] = (value, now + ttl_s)

    def get(self, key: str, now: float):
        item = self.store.get(key)
        return item[0] if item else None
