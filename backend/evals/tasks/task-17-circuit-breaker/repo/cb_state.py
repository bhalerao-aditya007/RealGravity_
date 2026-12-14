class CircuitBreakerState:
    def __init__(self, threshold: int = 3, cooldown_s: float = 10.0) -> None:
        self.state = "closed"
    def record_failure(self, now: float) -> None:
        pass
    def allow(self, now: float) -> bool:
        return True
