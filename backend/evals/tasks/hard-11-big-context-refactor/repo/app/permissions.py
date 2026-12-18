from __future__ import annotations

from app.enums import Role

_ROLE_PERMISSIONS: dict[str, set[str]] = {
    Role.OWNER.value: {"*"},
    Role.ADMIN.value: {"member:invite", "member:remove", "settings:write", "settings:read"},
    Role.BILLING_ADMIN.value: {"billing:read", "billing:write", "settings:read"},
    Role.MEMBER.value: {"settings:read"},
    Role.VIEWER.value: {"settings:read"},
}


def check_permission(account_id: str, role: Role | str, action: str) -> bool:
    del account_id
    role_val = role.value if isinstance(role, Role) else role
    perms = _ROLE_PERMISSIONS.get(role_val, set())
    return "*" in perms or action in perms
