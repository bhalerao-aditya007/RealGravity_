"""Smoke test for text_utils (must remain intact)."""
from text_utils import extract_unique_emails, slugify, truncate_words


def test_smoke_imports() -> None:
    assert callable(slugify)
    assert callable(truncate_words)
    assert callable(extract_unique_emails)
