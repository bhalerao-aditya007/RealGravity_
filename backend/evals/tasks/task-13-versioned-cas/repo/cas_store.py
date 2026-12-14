class CASStore:
    def __init__(self) -> None:
        self._data = {}

    def get(self, key: str):
        return self._data.get(key)

    def put(self, key: str, value, expected_version: int) -> int:
        self._data[key] = (value, expected_version + 1)
        return expected_version + 1
