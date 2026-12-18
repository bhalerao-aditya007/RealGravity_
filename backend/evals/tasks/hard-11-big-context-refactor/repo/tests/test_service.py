from app.audit import AuditLog
from app.enums import Role
from app.service import AccountService
from app.store import AccountStore


def test_service_invite():
    svc = AccountService(AccountStore(), AuditLog())
    acc = svc.create_account("Acme", "u1")
    svc.invite_member(acc.account_id, "u2", Role.MEMBER, actor_id="u1")
    assert svc.store.get_member_role(acc.account_id, "u2") == "member"
