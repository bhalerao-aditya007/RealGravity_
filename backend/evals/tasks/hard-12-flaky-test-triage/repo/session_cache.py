"""In-memory session cache."""
from __future__ import annotations

_SESSIONS: dict[str, str] = {}


def set_session(user_id: str, token: str) -> None:
    _SESSIONS[user_id] = token


def get_session(user_id: str) -> str | None:
    return _SESSIONS.get(user_id)


def active_count() -> int:
    return len(_SESSIONS)


def clear_sessions() -> None:
    _SESSIONS.clear()
