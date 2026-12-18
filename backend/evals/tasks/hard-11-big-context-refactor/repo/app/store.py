from __future__ import annotations

from app.models import Account


class AccountStore:
    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._members: dict[str, dict[str, str]] = {}

    def create_account(self, account: Account) -> Account:
        self._accounts[account.account_id] = account
        self._members.setdefault(account.account_id, {})
        return account

    def get_account(self, account_id: str) -> Account | None:
        return self._accounts.get(account_id)

    def update_account(self, account: Account) -> Account:
        self._accounts[account.account_id] = account
        return account

    def delete_account(self, account_id: str) -> None:
        self._accounts.pop(account_id, None)

    def add_member(self, account_id: str, user_id: str, role: str) -> None:
        self._members.setdefault(account_id, {})[user_id] = role

    def get_member_role(self, account_id: str, user_id: str) -> str | None:
        return self._members.get(account_id, {}).get(user_id)

    def list_members(self, account_id: str) -> list[tuple[str, str]]:
        return sorted(self._members.get(account_id, {}).items())
