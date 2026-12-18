from app.billing import check_member_quota
from app.models import Account


def test_quota():
    acc = Account(account_id="a1", name="Acme", owner_id="u1")
    assert check_member_quota(acc, 5) is True
