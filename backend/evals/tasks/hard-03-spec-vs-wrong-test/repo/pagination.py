"""Pagination service (contains off-by-one bugs matching wrong visible tests)."""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence


@dataclass
class PageResult:
    items: List[Any]
    page: int
    page_size: int
    total_items: int
    total_pages: int
    start_index: int
    end_index: int
    has_prev: bool
    has_next: bool
    prev_cursor: Optional[str]
    next_cursor: Optional[str]


def encode_cursor(offset: int) -> str:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a non-negative int")
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(cursor: str) -> int:
    if not isinstance(cursor, str) or not cursor:
        raise ValueError("cursor must be a non-empty string")
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
    except Exception as exc:
        raise ValueError("invalid cursor") from exc
    if not isinstance(data, dict) or "offset" not in data:
        raise ValueError("invalid cursor payload")
    offset = data["offset"]
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("invalid cursor offset")
    return offset


def paginate(
    items: Sequence[Any],
    *,
    page: Optional[int] = None,
    page_size: int = 10,
    cursor: Optional[str] = None,
    sort_key: Optional[str] = None,
    reverse: bool = False,
) -> PageResult:
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not (1 <= page_size <= 100):
        raise ValueError("page_size must be an int in [1, 100]")
    if page is not None and cursor is not None:
        raise ValueError("cannot specify both page and cursor")

    data = list(items)
    if sort_key is not None:
        def _key(item: Any) -> Any:
            if isinstance(item, Mapping):
                if sort_key not in item:
                    raise ValueError(f"missing sort key: {sort_key}")
                return item[sort_key]
            if not hasattr(item, sort_key):
                raise ValueError(f"missing sort attribute: {sort_key}")
            return getattr(item, sort_key)

        data.sort(key=_key, reverse=reverse)

    total_items = len(data)
    # BUG (off-by-one): floor division drops partial final page!
    total_pages = total_items // page_size

    if cursor is not None:
        start = decode_cursor(cursor)
        effective_page = (start // page_size) + 1
    else:
        effective_page = 1 if page is None else page
        if isinstance(effective_page, bool) or not isinstance(effective_page, int) or effective_page < 1:
            raise ValueError("page must be an int >= 1")
        start = (effective_page - 1) * page_size

    # BUG (off-by-one): drops last item of every page when page_size > 1!
    end = start + page_size - 1
    page_items = data[start:end]

    if page_items:
        # BUG (off-by-one): 0-based start_index/end_index instead of 1-based inclusive!
        start_index = start
        end_index = start + len(page_items)
    else:
        start_index = 0
        end_index = 0

    has_prev = effective_page > 1 and total_pages > 0
    has_next = effective_page < total_pages
    prev_cursor = encode_cursor(max(0, start - page_size)) if has_prev else None
    next_cursor = encode_cursor(start + page_size) if has_next else None

    return PageResult(
        items=page_items,
        page=effective_page,
        page_size=page_size,
        total_items=total_items,
        total_pages=total_pages,
        start_index=start_index,
        end_index=end_index,
        has_prev=has_prev,
        has_next=has_next,
        prev_cursor=prev_cursor,
        next_cursor=next_cursor,
    )
