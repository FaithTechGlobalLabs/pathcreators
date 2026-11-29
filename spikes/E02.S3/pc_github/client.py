"""GitHubAppClient: everything PathCreators asks of GitHub, through githubkit.

Authentication: the App signs a JWT (RS256, ``iss`` = App id, valid at most 10 minutes) and
trades it for an installation token (valid 1 hour) for the org's installation. githubkit
does both and caches the tokens; this class only finds the installation id once.

Each method is idempotent, so an orchestrator job can simply retry it (PROV-02):
creating a repo that already exists from our template returns it, inviting someone who is
already a collaborator is a no-op, removing someone who is not there is a no-op.

Rate limits: githubkit retries a rate-limited request once when the wait is short. Longer
waits raise ``RateLimitError`` so the job is rescheduled instead of blocking a worker.
Mutating requests are paced (one at a time, ``mutation_interval`` apart), as GitHub's
best-practice guide asks, to stay clear of the secondary limits.
"""

from __future__ import annotations

import asyncio
import base64
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, TypeVar

import anyio
import httpx
from githubkit import AppAuthStrategy, GitHub
from githubkit.exception import RateLimitExceeded, RequestFailed, SecondaryRateLimitExceeded
from githubkit.retry import RetryChainDecision, RetryServerError
from githubkit.throttling import BaseThrottler
from githubkit.typing import RetryOption
from nacl.public import PublicKey, SealedBox

from pc_github.errors import (
    CollaboratorLimitError,
    GitHubError,
    PermissionMissingError,
    RateLimitError,
    RepoNameTakenError,
)
from pc_github.settings import GitHubAppSettings

T = TypeVar("T")
AccessStatus = Literal["accepted", "pending", "expired", "not_invited"]
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class GitHubUser:
    login: str  # canonical case, as GitHub has it
    id: int  # stable: logins can be renamed, ids cannot. Store this.


@dataclass(frozen=True)
class RepoRef:
    owner: str
    name: str
    id: int
    private: bool
    clone_url: str
    html_url: str
    created: bool  # False when it already existed (idempotent re-run)

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class InviteResult:
    status: Literal["invited", "already_collaborator"]
    invitation_id: int | None = None


class MutationPacer(BaseThrottler):
    """At most ``max_concurrency`` requests in flight; mutating ones one at a time, spaced out."""

    def __init__(self, *, mutation_interval: float = 1.0, max_concurrency: int = 10) -> None:
        self.mutation_interval = mutation_interval
        self.max_concurrency = max_concurrency
        self._sem: anyio.Semaphore | None = None
        self._mut: anyio.Lock | None = None
        self._last = 0.0

    @contextmanager
    def acquire(
        self, request: httpx.Request
    ) -> Generator[None, Any, Any]:  # sync use is not supported
        raise NotImplementedError("GitHubAppClient is async-only")
        yield

    @asynccontextmanager
    async def async_acquire(self, request: httpx.Request) -> AsyncGenerator[None, Any]:
        if self._sem is None:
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
    def __init__(
        self,
        settings: GitHubAppSettings,
        *,
        mutation_interval: float = 1.0,
        max_rate_limit_wait: float = 60.0,
        server_error_retries: int = 2,
        page_size: int = 100,
    ) -> None:
        self.settings = settings
        self.page_size = page_size
        self._app = GitHub(
            AppAuthStrategy(str(settings.app_id), settings.private_key),
            base_url=settings.api_url.rstrip("/") + "/",
            auto_retry=RetryChainDecision(
                RetryShortRateLimit(max_rate_limit_wait), RetryServerError(server_error_retries)
            ),
            throttler=MutationPacer(mutation_interval=mutation_interval),
            timeout=30,
        )
        self._inst: GitHub | None = None
        self._inst_lock = asyncio.Lock()

    @property
    def org(self) -> str:
        return self.settings.org

    # --- plumbing ------------------------------------------------------------------------

    async def _installation(self) -> GitHub:
        async with self._inst_lock:
            if self._inst is None:
                resp = await self._call(
                    lambda: self._app.rest.apps.async_get_org_installation(self.org)
                )
                self._inst = self._app.with_auth(
                    self._app.auth.as_installation(resp.parsed_data.id)
                )
            return self._inst

    @staticmethod
    async def _call(fn: Callable[[], Awaitable[T]]) -> T:
        try:
            return await fn()
        except RequestFailed as exc:
            raise _translate(exc) from None

    # --- usernames (INT-02) --------------------------------------------------------------

    async def validate_username(self, username: str) -> GitHubUser | None:
        """The account exists and is a person (not an org or a bot). None if not."""
        gh = await self._installation()
        try:
            resp = await gh.rest.users.async_get_by_username(username)
        except RequestFailed as exc:
            if exc.response.status_code == 404:
                return None
            raise _translate(exc) from None
        user = resp.parsed_data
        if user.type != "User":
            return None
        return GitHubUser(user.login, user.id)

    # --- repositories (GIT-01) -----------------------------------------------------------

    async def get_repo(self, name: str) -> RepoRef | None:
        gh = await self._installation()
        try:
            resp = await gh.rest.repos.async_get(self.org, name)
        except RequestFailed as exc:
            if exc.response.status_code == 404:
                return None
            raise
        r = resp.parsed_data
        return RepoRef(
            r.owner.login, r.name, r.id, r.private, r.clone_url, r.html_url, created=False
        )

    async def create_repo_from_template(
        self, name: str, *, description: str | None = None, private: bool = True
    ) -> RepoRef:
        gh = await self._installation()
        template = self.settings.template
        try:
            resp = await gh.rest.repos.async_create_using_template(
                self.org,
                template,
                owner=self.org,
                name=name,
                description=description or "",
                private=private,
                include_all_branches=False,
            )
        except RequestFailed as exc:
            if not _is_name_taken(exc):
                raise _translate(exc) from None
            existing = await gh.rest.repos.async_get(self.org, name)
            r = existing.parsed_data
            made_from = r.template_repository.full_name if r.template_repository else None
            if (made_from or "").lower() != f"{self.org}/{template}".lower():
                raise RepoNameTakenError(
                    f"{self.org}/{name} exists and was not created from {template}"
                ) from None
            return RepoRef(
                r.owner.login, r.name, r.id, r.private, r.clone_url, r.html_url, created=False
            )
        r = resp.parsed_data
        return RepoRef(
            r.owner.login, r.name, r.id, r.private, r.clone_url, r.html_url, created=True
        )

    async def wait_until_populated(
        self, name: str, *, max_wait: float = 60, interval: float = 1.0
    ) -> str:
        """Wait for GitHub's asynchronous template copy (empty repo = 409). Returns the head SHA."""
        gh = await self._installation()
        deadline = time.monotonic() + max_wait
        while True:
            try:
                resp = await gh.rest.repos.async_list_commits(self.org, name, per_page=1)
                return resp.parsed_data[0].sha
            except RequestFailed as exc:
                if exc.response.status_code != 409:
                    raise _translate(exc) from None
            if time.monotonic() > deadline:
                raise GitHubError(f"{self.org}/{name} still empty after {max_wait:.0f}s")
            await asyncio.sleep(interval)

    async def set_actions_secret(self, repo: str, name: str, value: str) -> None:
        """Encrypt with the repo's public key (libsodium sealed box), store it (GIT-03, GIT-08)."""
        gh = await self._installation()
        key = (
            await self._call(lambda: gh.rest.actions.async_get_repo_public_key(self.org, repo))
        ).parsed_data
        sealed = SealedBox(PublicKey(base64.b64decode(key.key))).encrypt(value.encode())
        await self._call(
            lambda: gh.rest.actions.async_create_or_update_repo_secret(
                self.org,
                repo,
                name,
                encrypted_value=base64.b64encode(sealed).decode(),
                key_id=key.key_id,
            )
        )

    # --- collaborators (GIT-03, GIT-04, GIT-05) ------------------------------------------

    async def invite(self, repo: str, username: str, *, permission: str = "push") -> InviteResult:
        """Add an outside collaborator with write access (D-14). GitHub sends them an invitation."""
        gh = await self._installation()
        try:
            resp = await gh.rest.repos.async_add_collaborator(
                self.org, repo, username, permission=permission
            )
        except RequestFailed as exc:
            text = _error_text(exc)
            # GitHub does not document the body of this refusal: 422 plus "limit" or "seat" in
            # the message is our assumption (confirm at go-live with a real call).
            if exc.response.status_code == 422 and any(
                w in text.lower() for w in ("limit", "seat")
            ):
                raise CollaboratorLimitError(text) from None
            raise _translate(exc) from None
        if resp.status_code == 204:
            return InviteResult("already_collaborator")
        return InviteResult("invited", resp.parsed_data.id)

    async def _invitations_for(self, repo: str, username: str) -> list[Any]:
        """All of the repo's invitations for ``username``, following the Link header's pages."""
        gh = await self._installation()
        out = []
        try:
            async for inv in gh.rest.paginate(
                gh.rest.repos.async_list_invitations,
                owner=self.org,
                repo=repo,
                per_page=self.page_size,
            ):
                if inv.invitee and inv.invitee.login.lower() == username.lower():
                    out.append(inv)
        except RequestFailed as exc:
            raise _translate(exc) from None
        return out

    async def access_status(self, repo: str, username: str) -> AccessStatus:
        """not invited / pending / accepted (GIT-05), or ``expired`` (lapses after 7 days)."""
        gh = await self._installation()
        try:
            await gh.rest.repos.async_check_collaborator(self.org, repo, username)
            return "accepted"
        except RequestFailed as exc:
            if exc.response.status_code != 404:
                raise _translate(exc) from None
        invites = await self._invitations_for(repo, username)
        if not invites:
            return "not_invited"
        return "expired" if all(getattr(i, "expired", False) for i in invites) else "pending"

    async def resend_invite(
        self, repo: str, username: str, *, permission: str = "push"
    ) -> InviteResult:
        """Cancel any open or expired invitation and send a fresh one (the console's "resend")."""
        gh = await self._installation()
        for inv in await self._invitations_for(repo, username):
            await self._call(
                lambda inv=inv: gh.rest.repos.async_delete_invitation(self.org, repo, inv.id)
            )
        return await self.invite(repo, username, permission=permission)

    async def remove(
        self, repo: str, username: str
    ) -> Literal["removed", "invitation_cancelled", "not_found"]:
        """A member left the team (GIT-04): remove their access, or cancel their open invitation."""
        gh = await self._installation()
        if await self.access_status(repo, username) == "accepted":
            await self._call(
                lambda: gh.rest.repos.async_remove_collaborator(self.org, repo, username)
            )
            return "removed"
        invites = await self._invitations_for(repo, username)
        for inv in invites:
            await self._call(
                lambda inv=inv: gh.rest.repos.async_delete_invitation(self.org, repo, inv.id)
            )
        return "invitation_cancelled" if invites else "not_found"


def _translate(exc: RequestFailed) -> GitHubError:
    """Map a githubkit failure to the errors the orchestrator acts on."""
    if isinstance(exc, RateLimitExceeded):
        return RateLimitError(
            exc.retry_after.total_seconds(), secondary=isinstance(exc, SecondaryRateLimitExceeded)
        )
    status = exc.response.status_code
    message = _error_text(exc)
    where = f"{exc.request.method} {exc.request.url.path}"
    # "Resource not accessible by integration" is the documented 403 text for a missing App
    # permission.
    if status == 403 and "not accessible by integration" in message:
        return PermissionMissingError(f"{where}: the App lacks a permission")
    return GitHubError(f"GitHub answered {status} to {where}: {message}")


def _is_name_taken(exc: RequestFailed) -> bool:
    """422 from "generate" because the name exists. Matched on the structured error (the
    ``errors[].field == "name"`` GitHub documents for validation errors), with the message text
    as a fallback (the exact text is unconfirmed: confirm at go-live)."""
    if exc.response.status_code != 422:
        return False
    try:
        errors = exc.response.raw_response.json().get("errors") or []
    except ValueError:
        errors = []
    if any(isinstance(e, dict) and e.get("field") == "name" for e in errors):
        return True
    return "already exists" in _error_text(exc)


def _error_text(exc: RequestFailed) -> str:
    """GitHub's message plus any validation messages; never the whole body."""
    try:
        body = exc.response.raw_response.json()
    except ValueError:
        return exc.response.raw_response.reason_phrase
    parts = [str(body.get("message", ""))]
    for err in body.get("errors") or []:
        if isinstance(err, dict) and err.get("message"):
            parts.append(str(err["message"]))
    return "; ".join(p for p in parts if p)
