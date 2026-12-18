from __future__ import annotations


class WorkspaceError(Exception):
    """Base error for workspace operations."""


class WorkspaceNotFoundError(WorkspaceError):
    """Raised when a workspace does not exist."""


class DuplicateSlugError(WorkspaceError):
    """Raised when a workspace slug is already in use."""


class PermissionDeniedError(WorkspaceError):
    """Raised when an actor lacks permission."""


class QuotaExceededError(WorkspaceError):
    """Raised when member quota is exceeded."""
