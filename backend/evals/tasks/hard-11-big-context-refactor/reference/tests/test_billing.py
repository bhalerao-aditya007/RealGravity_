from app.billing import check_member_quota, prorated_charge
from app.models import Workspace


def test_quota_and_proration():
    ws = Workspace(workspace_id="w1", name="Acme", slug="acme", owner_id="u1", tier="free")
    assert check_member_quota(ws, 4) is True
    assert check_member_quota(ws, 5) is False
    assert prorated_charge(ws, "pro", 15, 30) == 2450
