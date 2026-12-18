import pytest

from session_cache import active_count, clear_sessions, get_session, set_session


@pytest.fixture(autouse=True)
def _reset_cache():
    clear_sessions()
    yield
    clear_sessions()


def test_seed_alice():
    set_session("alice", "tok-a")
    assert get_session("alice") == "tok-a"


def test_alice_present():
    set_session("alice", "tok-a")
    assert get_session("alice") == "tok-a"


def test_add_bob_and_count():
    set_session("alice", "tok-a")
    set_session("bob", "tok-b")
    assert active_count() == 2


def test_clear_sessions():
    set_session("alice", "tok-a")
    clear_sessions()
    assert active_count() == 0
