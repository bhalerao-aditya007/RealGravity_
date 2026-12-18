"""In-memory session cache with isolated cache instances."""
from __future__ import annotations


class SessionCache:
    def __init__(self) -> None:
        self._sessions: dict[str, str] = {}

    def set_session(self, user_id: str, token: str) -> None:
        self._sessions[user_id] = token

    def get_session(self, user_id: str) -> str | None:
        return self._sessions.get(user_id)

    def active_count(self) -> int:
        return len(self._sessions)

    def clear_sessions(self) -> None:
        self._sessions.clear()


_DEFAULT = SessionCache()


def set_session(user_id: str, token: str) -> None:
    _DEFAULT.set_session(user_id, token)


def get_session(user_id: str) -> str | None:
    return _DEFAULT.get_session(user_id)


def active_count() -> int:
    return _DEFAULT.active_count()


def clear_sessions() -> None:
    _DEFAULT.clear_sessions()
