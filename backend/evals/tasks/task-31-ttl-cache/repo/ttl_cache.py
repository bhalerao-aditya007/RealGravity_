class TTLCache:
    def __init__(self, ttl_s: float) -> None:
        self.ttl_s = ttl_s
        self._store = {}
    def set(self, k: str, v, now: float) -> None:
        self._store[k] = (v, now)
    def get(self, k: str, now: float):
        return self._store.get(k, (None,))[0]
