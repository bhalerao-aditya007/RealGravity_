import pytest
from chunker import split_chunks
def test_split():
    with pytest.raises(ValueError):
        split_chunks("abc", 0)
    parts = split_chunks("abcdefgh", 3)
    assert parts == ["abc", "def", "gh"]
