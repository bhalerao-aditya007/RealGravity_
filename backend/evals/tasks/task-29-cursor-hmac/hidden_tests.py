import pytest
from cursor_mod import encode_cursor, decode_cursor

def test_cursor_tamper():
    tok = encode_cursor(42, 'sec')
    assert decode_cursor(tok, 'sec') == 42
    with pytest.raises(ValueError):
        decode_cursor(tok, 'wrong')
    with pytest.raises(ValueError):
        decode_cursor(tok[:-2] + 'AA', 'sec')
