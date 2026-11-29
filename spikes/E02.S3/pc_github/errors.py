"""Errors the orchestrator acts on. None of them carries a token or a response body."""

from __future__ import annotations


class GitHubError(Exception):
    """Any GitHub failure the caller should surface (last error on the console, PROV-02)."""


class RateLimitError(GitHubError):
    """Primary or secondary rate limit: retry the job after ``retry_after`` seconds."""

    def __init__(self, retry_after: float, *, secondary: bool) -> None:
        kind = "secondary" if secondary else "primary"
        super().__init__(f"GitHub {kind} rate limit; retry in {retry_after:.0f}s")
        self.retry_after = retry_after
        self.secondary = secondary


class CollaboratorLimitError(GitHubError):
    """GitHub refused a collaborator: 50 invitations / repo / 24 h, or no paid seat left."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"GitHub refused the invitation: {reason}")
        self.reason = reason


class RepoNameTakenError(GitHubError):
    """A repository with this name exists in the org and was not made from our template."""


class PermissionMissingError(GitHubError):
    """The App's installation lacks a permission ("Resource not accessible by integration")."""
