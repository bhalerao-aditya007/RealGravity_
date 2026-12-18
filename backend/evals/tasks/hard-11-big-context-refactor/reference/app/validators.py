from __future__ import annotations

import re

_SLUG_RE = re.compile(r"[\s_]+")
_MULTI_DASH_RE = re.compile(r"-+")


def validate_workspace_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Workspace name must not be empty")
    return cleaned


def normalize_slug(raw: str) -> str:
    slug = _SLUG_RE.sub("-", raw.strip().lower())
    slug = _MULTI_DASH_RE.sub("-", slug).strip("-")
    if not slug:
        raise ValueError("Slug must not be empty")
    return slug
