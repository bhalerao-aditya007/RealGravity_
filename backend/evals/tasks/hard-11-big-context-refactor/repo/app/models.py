from __future__ import annotations

from dataclasses import dataclass

from app.enums import AccountStatus
from app.validators import validate_account_name


@dataclass
class Account:
    account_id: str
    name: str
    owner_id: str
    tier: str = "free"
    status: AccountStatus = AccountStatus.ACTIVE
    max_members: int = 10

    def __post_init__(self) -> None:
        self.name = validate_account_name(self.name)
