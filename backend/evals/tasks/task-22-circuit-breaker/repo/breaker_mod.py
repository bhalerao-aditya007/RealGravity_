class Breaker:
    def __init__(self, failure_threshold: int = 3, cooldown_s: float = 10.0):
        self.state = 'closed'
    def allow(self, now: float) -> bool:
        return True
    def record_failure(self, now: float) -> None:
        pass
    def record_success(self) -> None:
        pass
