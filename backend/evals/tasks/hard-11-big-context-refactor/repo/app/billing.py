from __future__ import annotations

from app.constants import DEFAULT_MEMBER_LIMIT, TIER_PRICES_CENTS
from app.models import Account


def check_member_quota(account: Account, current_count: int) -> bool:
    del account
    return current_count < DEFAULT_MEMBER_LIMIT


def get_monthly_price_cents(account: Account) -> int:
    return TIER_PRICES_CENTS[account.tier]
