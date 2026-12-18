from __future__ import annotations


class AccountError(Exception):
    """Base error for account operations."""


class AccountNotFoundError(AccountError):
    """Raised when an account does not exist."""


class PermissionDeniedError(AccountError):
    """Raised when an actor lacks permission."""


class QuotaExceededError(AccountError):
    """Raised when member quota is exceeded."""
