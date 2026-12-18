"""Unified-diff applier stub."""
from __future__ import annotations


class PatchConflictError(ValueError):
    """Raised when a patch cannot be cleanly applied."""

    def __init__(self, path: str, hunk_index: int, reason: str) -> None:
        super().__init__(f"{path} (hunk {hunk_index}): {reason}")
        self.path = path
        self.hunk_index = hunk_index
        self.reason = reason


def apply_unified_diff(
    files: dict[str, str],
    diff_text: str,
    *,
    max_fuzz: int = 3,
    max_offset: int = 50,
) -> dict[str, str]:
    raise NotImplementedError("Implement apply_unified_diff")
