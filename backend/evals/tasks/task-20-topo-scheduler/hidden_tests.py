import pytest
from scheduler import topo_order

def test_topo_sort_and_cycles():
    order = topo_order({'c': ['a', 'b'], 'b': ['a'], 'a': []})
    assert order == ['a', 'b', 'c']
    with pytest.raises(ValueError):
        topo_order({'a': ['b'], 'b': ['a']})
    with pytest.raises(ValueError):
        topo_order({'a': ['missing']})
