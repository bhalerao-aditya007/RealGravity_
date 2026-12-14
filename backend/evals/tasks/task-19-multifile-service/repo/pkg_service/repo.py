class UserRepo:
    def __init__(self):
        self._users = {}
    def add(self, name: str) -> None:
        self._users[name] = True
    def exists(self, name: str) -> bool:
        return name in self._users
