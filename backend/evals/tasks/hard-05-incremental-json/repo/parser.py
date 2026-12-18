"""Streaming incremental RFC 8259 JSON parser (stub)."""
from __future__ import annotations

from typing import List


class JSONParseError(ValueError):
    """Raised when the JSON stream violates strict RFC 8259 grammar."""

    def __init__(self, message: str, offset: int) -> None:
        self.message = message
        self.offset = offset
        super().__init__(f"{message} at offset {offset}")


class StreamingJSONParser:
    """Incremental streaming JSON parser.

    TODO: Implement strict RFC 8259 streaming parsing without using `json`.
    """

    def __init__(self, max_depth: int = 128) -> None:
        if max_depth < 1:
            raise ValueError("max_depth must be >= 1")
        self.max_depth = max_depth

    def feed(self, chunk: str) -> List[object]:
        raise NotImplementedError("StreamingJSONParser.feed is not implemented")

    def finish(self) -> List[object]:
        raise NotImplementedError("StreamingJSONParser.finish is not implemented")
