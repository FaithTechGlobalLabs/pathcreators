"""The errors callers act on. None of them carries the token or a response body.

``retryable`` says whether trying again later can help: a rate limit, a server error or a
dropped connection can; a bad token, a missing permission or a missing template can't (a person
has to fix the setting first).
"""

from __future__ import annotations


class MiroError(Exception):
    """Any Miro failure. ``message`` is safe to store and show to an organiser."""

    retryable: bool = False
    status: int | None = None
    """Miro's HTTP status, when it answered."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


class MiroUnavailableError(MiroError):
    """Miro couldn't answer right now: unreachable, too slow or a server error."""

    retryable = True


class MiroRateLimitError(MiroUnavailableError):
    """Miro asked us to slow down for longer than we wait inline."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"Miro rate limit; retry in {retry_after:.0f}s", status=429)
        self.retry_after = retry_after


class MiroAuthError(MiroError):
    """The token is missing, wrong, revoked or expired (401)."""


class MiroForbiddenError(MiroError):
    """The token works but may not do this (403): a missing scope, or the plan doesn't allow it
    (public editing needs Starter or above, ADR-007)."""


class MiroNotFoundError(MiroError):
    """No such board or item (404): deleted in Miro, or a wrong template id."""


class MiroRequestError(MiroError):
    """Miro refused the request as malformed (other 4xx). A bug or an API change."""


class MiroNotConfiguredError(MiroError):
    """The token or the template board isn't set on this server yet."""


class MiroConfigError(ValueError):
    """The Miro settings are unsafe for this environment. The API refuses to start."""
