import pytest
from python_pkg.string_utils import reverse_string

def test_reverse_string_validation_hidden():
    assert reverse_string("real") == "laer"
    with pytest.raises(TypeError):
        reverse_string(123)  # type: ignore[arg-type]
