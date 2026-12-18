from __future__ import annotations

from app.errors import DuplicateSlugError
from app.models import Workspace


class WorkspaceStore:
    def __init__(self) -> None:
        self._workspaces: dict[str, Workspace] = {}
        self._slug_index: dict[str, str] = {}
        self._members: dict[str, dict[str, str]] = {}

    def create_workspace(self, workspace: Workspace) -> Workspace:
        if workspace.slug in self._slug_index:
            raise DuplicateSlugError(f"Slug already exists: {workspace.slug!r}")
        self._workspaces[workspace.workspace_id] = workspace
        self._slug_index[workspace.slug] = workspace.workspace_id
        self._members.setdefault(workspace.workspace_id, {})
        return workspace

    def get_workspace(self, workspace_id: str) -> Workspace | None:
        return self._workspaces.get(workspace_id)

    def get_by_slug(self, slug: str) -> Workspace | None:
        ws_id = self._slug_index.get(slug)
        return self._workspaces.get(ws_id) if ws_id else None

    def update_workspace(self, workspace: Workspace) -> Workspace:
        owner = self._slug_index.get(workspace.slug)
        if owner is not None and owner != workspace.workspace_id:
            raise DuplicateSlugError(f"Slug already exists: {workspace.slug!r}")
        prev = self._workspaces.get(workspace.workspace_id)
        if prev is not None and prev.slug != workspace.slug:
            self._slug_index.pop(prev.slug, None)
        self._workspaces[workspace.workspace_id] = workspace
        self._slug_index[workspace.slug] = workspace.workspace_id
        return workspace

    def delete_workspace(self, workspace_id: str) -> None:
        prev = self._workspaces.pop(workspace_id, None)
        if prev is not None:
            self._slug_index.pop(prev.slug, None)
        self._members.pop(workspace_id, None)

    def add_member(self, workspace_id: str, user_id: str, role: str) -> None:
        self._members.setdefault(workspace_id, {})[user_id] = role

    def get_member_role(self, workspace_id: str, user_id: str) -> str | None:
        return self._members.get(workspace_id, {}).get(user_id)

    def list_members(self, workspace_id: str) -> list[tuple[str, str]]:
        return sorted(self._members.get(workspace_id, {}).items())
