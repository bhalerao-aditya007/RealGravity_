from session_cache import active_count, clear_sessions, get_session, set_session


def test_seed_alice():
    set_session("alice", "tok-a")
    assert get_session("alice") == "tok-a"


def test_alice_present():
    assert get_session("alice") == "tok-a"


def test_add_bob_and_count():
    set_session("bob", "tok-b")
    assert active_count() == 2


def test_clear_sessions():
    clear_sessions()
    assert active_count() == 0
