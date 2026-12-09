import pytest
from cas_store import CASStore

def test_cas_conflict():
    s = CASStore()
    assert s.put('k', 'v1', 0) == 1
    assert s.get('k') == ('v1', 1)
    with pytest.raises(ValueError):
        s.put('k', 'v2', 0)
    assert s.put('k', 'v2', 1) == 2
