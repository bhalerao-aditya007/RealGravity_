from __future__ import annotations

from app.models import Account


def build_invite_notification(account: Account, user_id: str) -> dict[str, str]:
    return {
        "to": user_id,
        "subject": f"Invitation to account {account.name}",
        "account_id": account.account_id,
    }
