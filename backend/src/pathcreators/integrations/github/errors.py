"""The errors callers act on. None of them carries a token or a response body."""

from __future__ import annotations


class GitHubError(Exception):
    """Any GitHub failure the caller should surface (last error on the console, PROV-02)."""

    status: int | None = None
    """GitHub's HTTP status, when it answered with one."""


class GitHubUnavailableError(GitHubError):
    """GitHub couldn't give an answer right now: unreachable, too slow, a server error, or the
    App isn't set up on this server. Nothing is wrong with what was asked: try again later."""


class RateLimitError(GitHubUnavailableError):
    """Primary or secondary rate limit: retry after ``retry_after`` seconds."""

    def __init__(self, retry_after: float, *, secondary: bool) -> None:
        kind = "secondary" if secondary else "primary"
        super().__init__(f"GitHub {kind} rate limit; retry in {retry_after:.0f}s")
        self.retry_after = retry_after
        self.secondary = secondary


class PermissionMissingError(GitHubError):
    """The App's installation lacks a permission ("Resource not accessible by integration")."""


class GitHubConfigError(ValueError):
    """The GitHub settings are unsafe or incomplete for this environment. The API refuses to
    start."""


class CollaboratorLimitError(GitHubError):
    """GitHub refused an invitation: 50 invitations per repository per 24 hours, or no paid seat
    left for an outside collaborator on a private repository (ADR-004 "Limits")."""


class RepoNameTakenError(GitHubError):
    """A repository with this name exists in the org and wasn't made from our template."""


class RepoTransferRefusedError(GitHubError):
    """GitHub refused to transfer a repository (422): the new owner already has a repository
    with that name, or can't receive it. Asking again won't help until that changes."""
