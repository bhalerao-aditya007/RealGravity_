from __future__ import annotations

from dataclasses import dataclass

from app.constants import TIER_MAX_MEMBERS
from app.enums import WorkspaceStatus
from app.validators import normalize_slug, validate_workspace_name


@dataclass
class Workspace:
    workspace_id: str
    name: str
    slug: str
    owner_id: str
    tier: str = "free"
    status: WorkspaceStatus = WorkspaceStatus.ACTIVE
    max_members: int | None = None

    def __post_init__(self) -> None:
        self.name = validate_workspace_name(self.name)
        self.slug = normalize_slug(self.slug)
        if self.tier not in TIER_MAX_MEMBERS:
            raise ValueError(f"Unknown tier: {self.tier!r}")
        if self.max_members is None:
            self.max_members = TIER_MAX_MEMBERS[self.tier]
