"""Visible tests updated to match the 12-rule specification."""
from pagination import decode_cursor, encode_cursor, paginate


def test_first_page_items_and_bounds():
    data = list(range(25))
    res = paginate(data, page=1, page_size=10)
    assert len(res.items) == 10
    assert res.items == list(range(10))
    assert res.start_index == 1
    assert res.end_index == 10
    assert res.total_items == 25
    assert res.total_pages == 3
    assert res.has_prev is False
    assert res.has_next is True


def test_second_page_flags():
    data = list(range(25))
    res = paginate(data, page=2, page_size=10)
    assert res.total_pages == 3
    assert res.has_prev is True
    assert res.has_next is True
    assert res.next_cursor == encode_cursor(20)


def test_cursor_roundtrip():
    cur = encode_cursor(10)
    assert decode_cursor(cur) == 10
