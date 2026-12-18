from __future__ import annotations

from app.models import Account


def build_webhook_payload(event_type: str, account: Account) -> dict[str, str]:
    return {
        "event": event_type,
        "account_id": account.account_id,
        "tier": account.tier,
    }
