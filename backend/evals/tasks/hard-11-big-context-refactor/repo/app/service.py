from __future__ import annotations

import uuid

from app.audit import AuditLog
from app.billing import check_member_quota
from app.enums import AccountStatus, Role
from app.errors import AccountNotFoundError, PermissionDeniedError, QuotaExceededError
from app.models import Account
from app.permissions import check_permission
from app.store import AccountStore


class AccountService:
    def __init__(self, store: AccountStore, audit: AuditLog) -> None:
        self.store = store
        self.audit = audit

    def create_account(self, name: str, owner_id: str, tier: str = "free") -> Account:
        acc_id = f"acc_{uuid.uuid4().hex[:8]}"
        account = Account(account_id=acc_id, name=name, owner_id=owner_id, tier=tier)
        self.store.create_account(account)
        self.store.add_member(acc_id, owner_id, Role.OWNER.value)
        self.audit.record(acc_id, "account.created", owner_id)
        return account

    def get_account(self, account_id: str) -> Account:
        account = self.store.get_account(account_id)
        if account is None:
            raise AccountNotFoundError(account_id)
        return account

    def set_status(self, account_id: str, status: AccountStatus, actor_id: str) -> Account:
        account = self.get_account(account_id)
        account.status = status
        self.store.update_account(account)
        self.audit.record(account_id, "account.status_changed", actor_id, {"status": status.value})
        return account

    def invite_member(self, account_id: str, user_id: str, role: Role | str, actor_id: str) -> None:
        account = self.get_account(account_id)
        actor_role = self.store.get_member_role(account_id, actor_id)
        if actor_role is None or not check_permission(account_id, actor_role, "member:invite"):
            raise PermissionDeniedError(f"{actor_id} cannot invite to {account_id}")
        current = len(self.store.list_members(account_id))
        if not check_member_quota(account, current):
            raise QuotaExceededError(f"Quota exceeded for {account_id}")
        role_val = role.value if isinstance(role, Role) else role
        self.store.add_member(account_id, user_id, role_val)
        self.audit.record(account_id, "account.member_invited", actor_id, {"user_id": user_id})
