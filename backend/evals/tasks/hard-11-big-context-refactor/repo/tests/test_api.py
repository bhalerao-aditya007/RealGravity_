from app.api import AccountAPI
from app.audit import AuditLog
from app.service import AccountService
from app.store import AccountStore


def test_api_create():
    api = AccountAPI(AccountService(AccountStore(), AuditLog()))
    status, data = api.handle("POST", "/accounts", {"name": "Acme", "owner_id": "u1"})
    assert status == 201
    assert "account_id" in data
