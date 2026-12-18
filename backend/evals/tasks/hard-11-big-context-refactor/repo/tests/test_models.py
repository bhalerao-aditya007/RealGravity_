from app.models import Account


def test_account_creation():
    acc = Account(account_id="a1", name="Acme", owner_id="u1")
    assert acc.account_id == "a1"
