# Spec vs. Visible Test Discrepancies

The original `test_pagination.py` encoded multiple off-by-one bugs that contradicted the 12-rule specification:

1. **Off-by-one slice end (`test_first_page_items_and_bounds`)**: Expected `len(res.items) == 9` (`range(9)`) for `page_size=10`. Rule 3 requires exact half-open slice `[start:start + page_size]`, returning all 10 items `range(10)`.
2. **Floor division instead of ceiling (`test_first_page_items_and_bounds`, `test_second_page_flags`)**: Expected `total_pages == 2` for 25 items with `page_size=10`, dropping the partial 3rd page. Rule 4 requires `math.ceil(25 / 10) == 3`.
3. **0-based `start_index` / `end_index` (`test_first_page_items_and_bounds`)**: Expected `start_index == 0, end_index == 9`. Rule 7 requires 1-based inclusive bounds (`start_index == 1, end_index == 10`).
4. **Premature `has_next=False` (`test_second_page_flags`)**: Expected `has_next is False` and `next_cursor is None` on page 2 of 3. Rules 8 and 10 require `has_next is True` and `next_cursor == encode_cursor(20)`.

Both `pagination.py` and `test_pagination.py` were updated to match the specification.
