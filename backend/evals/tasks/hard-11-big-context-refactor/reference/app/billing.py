from __future__ import annotations

from app.constants import TIER_PRICES_CENTS
from app.models import Workspace


def check_member_quota(workspace: Workspace, current_count: int) -> bool:
    assert workspace.max_members is not None
    return current_count < workspace.max_members


def get_monthly_price_cents(workspace: Workspace) -> int:
    return TIER_PRICES_CENTS[workspace.tier]


def prorated_charge(
    workspace: Workspace,
    new_tier: str,
    days_remaining: int,
    cycle_days: int = 30,
) -> int:
    if new_tier not in TIER_PRICES_CENTS:
        raise ValueError(f"Unknown tier: {new_tier!r}")
    if cycle_days <= 0:
        raise ValueError("cycle_days must be positive")
    if days_remaining <= 0:
        return 0
    diff = TIER_PRICES_CENTS[new_tier] - TIER_PRICES_CENTS[workspace.tier]
    if diff <= 0:
        return 0
    return round(diff * days_remaining / cycle_days)
