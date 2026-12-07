from collections import OrderedDict
from typing import Any, Optional

class LRUCache:
    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self._data: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        # BUG: does not move key to most-recently-used end
        return self._data.get(key)

    def put(self, key: str, value: Any) -> None:
        self._data[key] = value
        if len(self._data) > self.capacity:
            self._data.popitem(last=True)  # BUG: evicts MRU instead of LRU!
