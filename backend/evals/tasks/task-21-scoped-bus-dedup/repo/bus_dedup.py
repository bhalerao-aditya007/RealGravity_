class EventBus:
    def __init__(self):
        self._seen = set()
    def publish(self, run_id: str, agent_id: str, topic: str, payload: str) -> bool:
        if payload in self._seen:
            return False
        self._seen.add(payload)
        return True
