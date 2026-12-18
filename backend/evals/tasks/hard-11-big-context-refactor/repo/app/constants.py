from __future__ import annotations

TIER_MAX_MEMBERS: dict[str, int] = {
    "free": 5,
    "pro": 25,
    "enterprise": 250,
}

TIER_PRICES_CENTS: dict[str, int] = {
    "free": 0,
    "pro": 4900,
    "enterprise": 19900,
}

DEFAULT_MEMBER_LIMIT = 10
