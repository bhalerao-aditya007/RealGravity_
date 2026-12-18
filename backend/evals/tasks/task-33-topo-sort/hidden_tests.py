import pytest
from dag_sort import topological_sort
def test_topo():
    order = topological_sort(["a", "b", "c"], [("a", "b"), ("b", "c")])
    assert order.index("a") < order.index("b") < order.index("c")
    with pytest.raises(ValueError):
        topological_sort(["a", "b"], [("a", "b"), ("b", "a")])
