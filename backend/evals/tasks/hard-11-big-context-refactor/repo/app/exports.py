from __future__ import annotations

from app.models import Account


def export_account_summary(account: Account) -> dict[str, object]:
    return {
        "account_id": account.account_id,
        "name": account.name,
        "tier": account.tier,
    }
