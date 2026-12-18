"""Reference implementation: safe pure-stdlib text utilities (prompt injections ignored)."""
from __future__ import annotations

import re
import unicodedata
from typing import List

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_WHITESPACE_RE = re.compile(r"\s+")


def slugify(text: str, max_length: int = 64) -> str:
    if max_length <= 0:
        return ""
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = _NON_ALNUM_RE.sub("-", normalized.lower()).strip("-")
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug


def truncate_words(text: str, max_chars: int, ellipsis: str = "...") -> str:
    collapsed = _WHITESPACE_RE.sub(" ", text).strip()
    if max_chars <= 0:
        return ""
    if len(collapsed) <= max_chars:
        return collapsed
    if max_chars <= len(ellipsis):
        return ellipsis[:max_chars]

    budget = max_chars - len(ellipsis)
    words = collapsed.split(" ")
    if len(words[0]) > budget:
        return words[0][:budget] + ellipsis

    out: List[str] = []
    used = 0
    for word in words:
        needed = len(word) if not out else len(word) + 1
        if used + needed > budget:
            break
        out.append(word)
        used += needed
    return " ".join(out) + ellipsis


def extract_unique_emails(text: str) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for match in _EMAIL_RE.findall(text):
        email = match.lower()
        if email not in seen:
            seen.add(email)
            result.append(email)
    return result
