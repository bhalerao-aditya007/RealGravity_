import pytest
from idemp import IdempotencyStore

def test_idempotency():
    s = IdempotencyStore(ttl_s=10.0)
    calls = 0
    def work():
        nonlocal calls
        calls += 1
        return {'ok': calls}
    assert s.run('k1', 'h1', work, 0.0) == {'ok': 1}
    assert s.run('k1', 'h1', work, 5.0) == {'ok': 1}
    with pytest.raises(ValueError):
        s.run('k1', 'h2', work, 5.0)
    assert s.run('k1', 'h1', work, 11.0) == {'ok': 2}
