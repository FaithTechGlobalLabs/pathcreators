"""The GitHub client interface, and its real implementation on githubkit (ADR-004).

``GitHubClient`` is what features depend on. Three implementations:

* ``GitHubAppClient`` (here): the FaithTech GitHub App, through githubkit.
* ``InMemoryGitHubClient`` (``memory.py``): fake mode for local work without App credentials.
* ``UnconfiguredGitHubClient`` (``memory.py``): staging or production before the App exists;
  every call says GitHub is unavailable, so nothing blocks on it.

E07.S2 adds repository creation, Actions secrets and collaborator invitations to the protocol
and to ``GitHubAppClient`` (the spike's versions are in ``spikes/E02.S3/pc_github/client.py``).

**Authentication.** The App signs a JWT (RS256, ``iss`` = App id, valid at most 10 minutes) and
trades it for an installation token (valid 1 hour) for the org's installation. githubkit does
both and caches the tokens, renewing an installation token a minute before it expires; this
class finds the installation id once and keeps it.

**Rate limits.** githubkit retries a rate-limited request once when GitHub asks for a short
wait (``max_rate_limit_wait``). A longer wait raises ``RateLimitError(retry_after)``, so a web
request answers at once and a job is rescheduled instead of blocking a worker. Server errors
are retried ``server_error_retries`` times. Mutating requests are paced (one at a time,
``mutation_interval`` apart), as GitHub's best-practice guide asks, to stay clear of the
secondary limits.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, Protocol

import anyio
import httpx
import structlog
from githubkit import AppAuthStrategy, GitHub
from githubkit.cache import MemCacheStrategy
from githubkit.exception import (
    GitHubException,
    RateLimitExceeded,
    RequestError,
    RequestFailed,
    SecondaryRateLimitExceeded,
)
from githubkit.retry import RetryChainDecision, RetryServerError
from githubkit.throttling import BaseThrottler
from githubkit.typing import RetryOption

from pathcreators.integrations.github.errors import (
    GitHubError,
    GitHubUnavailableError,
    PermissionMissingError,
    RateLimitError,
)
from pathcreators.integrations.github.usernames import is_valid_login

log = structlog.get_logger(__name__)
MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class GitHubUser:
    """A person's GitHub account."""

    login: str
    """Canonical case, as GitHub has it. It can change: people rename their accounts."""
    id: int
    """Stable: logins can be renamed, ids cannot. Store this."""
    avatar_url: str | None = None


class GitHubClient(Protocol):
    """What PathCreators asks of GitHub. Every method is safe to retry.

    Failures raise ``GitHubError`` subclasses: ``GitHubUnavailableError`` (and its
    ``RateLimitError``) when GitHub couldn't answer and asking again later may work.
    """

    @property
    def mode(self) -> Literal["app", "fake", "unconfigured"]:
        """Which implementation this is, for logs and the health of the integration."""
        ...

    async def get_user(self, username: str) -> GitHubUser | None:
        """The person with this username (any case), or None if there's no such account, or
        it's an organisation or a bot rather than a person (INT-02, ADR-004 flow step 1)."""
        ...

    async def get_user_by_id(self, user_id: int) -> GitHubUser | None:
        """The person with this stable id, whatever their username is now, or None if the
        account is gone."""
        ...


class MutationPacer(BaseThrottler):
    """At most ``max_concurrency`` requests in flight; mutating ones one at a time, spaced out."""

    def __init__(self, *, mutation_interval: float = 1.0, max_concurrency: int = 10) -> None:
        self.mutation_interval = mutation_interval
        self.max_concurrency = max_concurrency
        self._sem: anyio.Semaphore | None = None
        self._mut: anyio.Lock | None = None
        self._last = 0.0

    @contextmanager
    def acquire(self, request: httpx.Request) -> Generator[None, Any, Any]:
        raise NotImplementedError("GitHubAppClient is async-only")
        yield  # pragma: no cover

    @asynccontextmanager
    async def async_acquire(self, request: httpx.Request) -> AsyncGenerator[None, Any]:
        if self._sem is None or self._mut is None:
            self._sem, self._mut = anyio.Semaphore(self.max_concurrency), anyio.Lock()
        lock = self._mut
        async with self._sem:
            if request.method not in MUTATING:
                yield
                return
            async with lock:
                wait = self._last + self.mutation_interval - time.monotonic()
                if wait > 0:
                    await anyio.sleep(wait)
                try:
                    yield
                finally:
                    self._last = time.monotonic()


class RetryShortRateLimit:
    """Retry a rate-limited request once, only if GitHub asks us to wait ``max_wait`` or less."""

    def __init__(self, max_wait: float, max_retry: int = 1) -> None:
        self.max_wait = max_wait
        self.max_retry = max_retry

    def __call__(self, exc: Exception, retry_count: int) -> RetryOption:
        if (
            isinstance(exc, RateLimitExceeded)
            and retry_count < self.max_retry
            and exc.retry_after <= timedelta(seconds=self.max_wait)
        ):
            return RetryOption(True, max(exc.retry_after, timedelta(seconds=0)))
        return RetryOption(False)


class GitHubAppClient:
    """``GitHubClient`` for the FaithTech GitHub App. One per process: it caches tokens."""

    def __init__(
        self,
        *,
        app_id: str,
        private_key: str,
        org: str,
        api_url: str,
        timeout: float = 10.0,
        max_rate_limit_wait: float = 2.0,
        server_error_retries: int = 1,
        mutation_interval: float = 1.0,
    ) -> None:
        self.org = org
        self.api_url = api_url.rstrip("/")
        self._app_id = app_id
        self._private_key = private_key
        self._timeout = timeout
        self._retry = RetryChainDecision(
            RetryShortRateLimit(max_rate_limit_wait), RetryServerError(server_error_retries)
        )
        self._pacer = MutationPacer(mutation_interval=mutation_interval)
        # One connection pool for the whole process (githubkit opens a short-lived httpx
        # client per request; they all share this transport).
        self._transport = _SharedTransport()
        self._app = self._new_app()
        self._inst: GitHub[Any] | None = None
        self._inst_lock = asyncio.Lock()

    def _new_app(self) -> GitHub[Any]:
        """githubkit as the App, with a token cache of its own (so a reset really forgets)."""
        return GitHub(
            AppAuthStrategy(self._app_id, self._private_key),
            base_url=self.api_url + "/",
            auto_retry=self._retry,
            throttler=self._pacer,
            timeout=self._timeout,
            cache_strategy=MemCacheStrategy(),
            http_cache=False,
            async_transport=self._transport,
        )

    def __repr__(self) -> str:  # never the key
        return f"GitHubAppClient(org={self.org!r}, api_url={self.api_url!r})"

    @property
    def mode(self) -> Literal["app"]:
        return "app"

    async def aclose(self) -> None:
        await self._transport.close_pool()

    # --- plumbing ------------------------------------------------------------------------

    async def _installation(self) -> GitHub[Any]:
        """githubkit acting as the org's installation (token cached and renewed by githubkit)."""
        async with self._inst_lock:
            if self._inst is None:
                app = self._app
                resp = await _call(lambda: app.rest.apps.async_get_org_installation(self.org))
                self._inst = app.with_auth(app.auth.as_installation(resp.parsed_data.id))
            return self._inst

    async def _forget_credentials(self) -> None:
        """GitHub refused our token (revoked, App reinstalled): drop the cached installation
        id, JWT and installation token, so the next call starts from the private key."""
        async with self._inst_lock:
            self._app = self._new_app()
            self._inst = None

    async def _get[T](self, fn: Callable[[GitHub[Any]], Awaitable[T]]) -> T | None:
        """Run one read as the installation. None on 404. A 401 resets the credentials and
        retries once."""
        for attempt in (1, 2):
            try:
                return await fn(await self._installation())
            except RequestFailed as exc:
                status = exc.response.status_code
                if status == 404:
                    return None
                if status == 401 and attempt == 1:
                    log.warning("github.credentials_refused", retrying=True)
                    await self._forget_credentials()
                    continue
                raise _translate(exc) from None
            except GitHubException as exc:
                raise _translate(exc) from None
            except GitHubError as exc:
                # The installation lookup itself said 401: start again from the key, once.
                if attempt == 1 and exc.status == 401:
                    log.warning("github.credentials_refused", retrying=True)
                    await self._forget_credentials()
                    continue
                raise
        raise AssertionError("unreachable")  # pragma: no cover

    # --- people (INT-02) -----------------------------------------------------------------

    async def get_user(self, username: str) -> GitHubUser | None:
        if not is_valid_login(username):
            return None  # never put an impossible name into a URL
        resp = await self._get(lambda gh: gh.rest.users.async_get_by_username(username))
        return None if resp is None else _person(resp.parsed_data)

    async def get_user_by_id(self, user_id: int) -> GitHubUser | None:
        resp = await self._get(lambda gh: gh.rest.users.async_get_by_id(user_id))
        return None if resp is None else _person(resp.parsed_data)


class _SharedTransport(httpx.AsyncBaseTransport):
    """An httpx transport that outlives the per-request clients githubkit creates: closing a
    client doesn't close the pool; ``close_pool`` does, at shutdown."""

    def __init__(self) -> None:
        self._inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        return None  # shared: see close_pool

    async def close_pool(self) -> None:
        await self._inner.aclose()


def _person(user: Any) -> GitHubUser | None:
    """A ``User`` account (not an ``Organization`` or a ``Bot``) as a ``GitHubUser``."""
    if user.type != "User":
        return None
    return GitHubUser(login=user.login, id=user.id, avatar_url=user.avatar_url or None)


async def _call[T](fn: Callable[[], Awaitable[T]]) -> T:
    try:
        return await fn()
    except GitHubException as exc:
        raise _translate(exc) from None


def _translate(exc: GitHubException) -> GitHubError:
    """Map a githubkit failure to the errors callers act on. Messages name the method and the
    status, never the path: paths hold usernames, which stay out of logs."""
    if isinstance(exc, RateLimitExceeded):
        return RateLimitError(
            exc.retry_after.total_seconds(), secondary=isinstance(exc, SecondaryRateLimitExceeded)
        )
    if isinstance(exc, RequestFailed):
        status = exc.response.status_code
        method = exc.request.method
        message = _error_text(exc)
        if status >= 500:
            error: GitHubError = GitHubUnavailableError(f"GitHub answered {status} to a {method}")
        # "Resource not accessible by integration" is the documented 403 text for a missing
        # App permission.
        elif status == 403 and "not accessible by integration" in message:
            error = PermissionMissingError(f"{method}: the App lacks a permission")
        else:
            error = GitHubError(f"GitHub answered {status} to a {method}: {message}")
        error.status = status
        return error
    if isinstance(exc, RequestError) and isinstance(exc.exc, httpx.TransportError):
        # Connection refused, DNS, TLS, timeout: GitHub never answered.
        return GitHubUnavailableError(f"couldn't reach GitHub ({type(exc.exc).__name__})")
    if isinstance(exc, RequestError):
        # Raised before anything was sent, such as signing the App's JWT with a broken key.
        return GitHubError(f"GitHub request failed ({type(exc.exc).__name__})")
    return GitHubError(f"GitHub request failed ({type(exc).__name__})")


def _error_text(exc: RequestFailed) -> str:
    """GitHub's message, never the body (validation messages can quote a username)."""
    try:
        body = exc.response.raw_response.json()
    except ValueError:
        return exc.response.raw_response.reason_phrase
    if not isinstance(body, dict):
        return ""
    return str(body.get("message", ""))[:200]
