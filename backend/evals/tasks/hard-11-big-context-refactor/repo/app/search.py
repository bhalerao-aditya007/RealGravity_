from __future__ import annotations

from app.models import Account


def search_accounts(accounts: list[Account], query: str) -> list[Account]:
    q = query.strip().lower()
    return [a for a in accounts if q in a.name.lower()]
