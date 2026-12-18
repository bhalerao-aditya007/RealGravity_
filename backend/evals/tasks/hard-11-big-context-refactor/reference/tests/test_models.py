from app.models import Workspace


def test_workspace_creation():
    ws = Workspace(workspace_id="w1", name="Acme", slug="Acme Inc", owner_id="u1")
    assert ws.workspace_id == "w1"
    assert ws.slug == "acme-inc"
    assert ws.max_members == 5
