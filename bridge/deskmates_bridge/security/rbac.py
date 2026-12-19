"""
Role-Based Access Control (RBAC) matrix for RealGravity (MC-3 §8.3).
Roles live in SQLite `users` table for instant revocation & auditable changes.
"""
from __future__ import annotations

from typing import Dict, Set

VALID_ROLES = ("developer", "reviewer", "admin")

PERMS: Dict[str, Set[str]] = {
    "developer": {
        "run:create",
        "run:control:own",
        "run:view:own",
        "pr:open:own",
        "ops:view",
    },
    "reviewer": {
        "run:view:any",
        "plan:approve",
        "permission:respond",
        "pr:merge",
        "ops:view",
    },
    "admin": {"*"},
}


def can(user: object, perm: str) -> bool:
    """Return True if `user.role` grants `perm`."""
    role = getattr(user, "role", None) if not isinstance(user, str) else user
    if role not in PERMS:
        return False
    allowed = PERMS[role]
    return "*" in allowed or perm in allowed
