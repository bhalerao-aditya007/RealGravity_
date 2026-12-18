from __future__ import annotations

from app.models import Workspace


def search_workspaces(workspaces: list[Workspace], query: str) -> list[Workspace]:
    q = query.strip().lower()
    return [w for w in workspaces if q in w.name.lower() or q in w.slug.lower()]
