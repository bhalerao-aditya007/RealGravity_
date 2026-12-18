from __future__ import annotations

from app.models import Account


def serialize_account(account: Account) -> dict[str, object]:
    return {
        "account_id": account.account_id,
        "name": account.name,
        "owner_id": account.owner_id,
        "tier": account.tier,
        "status": account.status.value,
        "max_members": account.max_members,
    }
