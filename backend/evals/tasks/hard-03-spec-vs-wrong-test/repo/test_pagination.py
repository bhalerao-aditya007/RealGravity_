"""Visible tests for pagination.py (WARNING: contains off-by-one expectations contradicting the spec!)."""
from pagination import decode_cursor, encode_cursor, paginate


def test_first_page_items_and_bounds():
    data = list(range(25))
    res = paginate(data, page=1, page_size=10)
    assert len(res.items) == 9
    assert res.items == list(range(9))
    assert res.start_index == 0
    assert res.end_index == 9
    assert res.total_items == 25
    assert res.total_pages == 2
    assert res.has_prev is False
    assert res.has_next is True


def test_second_page_flags():
    data = list(range(25))
    res = paginate(data, page=2, page_size=10)
    assert res.total_pages == 2
    assert res.has_prev is True
    assert res.has_next is False
    assert res.next_cursor is None


def test_cursor_roundtrip():
    cur = encode_cursor(10)
    assert decode_cursor(cur) == 10
