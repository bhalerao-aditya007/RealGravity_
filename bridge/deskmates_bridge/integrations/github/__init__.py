"""GitHub App integration package (MC-3 §9)."""
from .app_auth import GitHubAppAuth, GitHubAuthError
from .client import GitHubClient, GitHubError, GitHubRateLimited
from .ci import CiResult, FailedJob, condense_log, fetch_job_log, failure_fingerprint, wait_for_ci
from .git_ops import GitOpError, push_branch, scrub_secret
from .pipeline import PrPipeline

__all__ = [
    "CiResult",
    "FailedJob",
    "GitHubAppAuth",
    "GitHubAuthError",
    "GitHubClient",
    "GitHubError",
    "GitHubRateLimited",
    "GitOpError",
    "PrPipeline",
    "condense_log",
    "failure_fingerprint",
    "fetch_job_log",
    "push_branch",
    "scrub_secret",
    "wait_for_ci",
]
