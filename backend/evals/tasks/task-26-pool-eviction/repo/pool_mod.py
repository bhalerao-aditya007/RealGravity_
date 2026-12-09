class ConnPool:
    def __init__(self, max_size: int = 2, max_idle_s: float = 30.0):
        self.created = 0
    def acquire(self, now: float) -> int:
        self.created += 1
        return self.created
    def release(self, conn_id: int, now: float, broken: bool = False) -> None:
        pass
