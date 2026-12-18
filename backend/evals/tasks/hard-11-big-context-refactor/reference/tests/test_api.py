from app.api import WorkspaceAPI
from app.audit import AuditLog
from app.service import WorkspaceService
from app.store import WorkspaceStore


def test_api_create():
    api = WorkspaceAPI(WorkspaceService(WorkspaceStore(), AuditLog()))
    status, data = api.handle("POST", "/workspaces", {"name": "Acme", "slug": "acme", "owner_id": "u1"})
    assert status == 201
    assert "workspace_id" in data
