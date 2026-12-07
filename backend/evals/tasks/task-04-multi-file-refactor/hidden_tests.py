import pytest
from python_pkg import average

def test_average_export_hidden():
    assert average([2.0, 4.0, 6.0]) == 4.0
    with pytest.raises(ValueError):
        average([])
