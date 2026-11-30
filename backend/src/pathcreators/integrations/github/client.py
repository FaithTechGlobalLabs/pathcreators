"""The GitHub client interface, and its real implementation on githubkit (ADR-004).

``GitHubClient`` is what features depend on. Three implementations:

* ``GitHubAppClient`` (here): the FaithTech GitHub App, through githubkit.
* ``InMemoryGitHubClient`` (``memory.py``): fake mode for local work without App credentials.
* ``UnconfiguredGitHubClient`` (``memory.py``): staging or production before the App exists;
  every call says GitHub is unavailable, so nothing blocks on it.

Repositories (E07.S2, ADR-004 flow steps 2 to 7): create a team repo from the template, wait
for GitHub's asynchronous copy, store Actions secrets (sealed-box encrypted) and variables,
invite outside collaborators, list invitations (following the ``Link`` header's pages), cancel
them and remove collaborators. Every method is safe to retry: creating a repo that already exists
from our template returns it, inviting a collaborator again is a no-op, removing someone who
isn't there is a no-op. Methods take the repository *name*; the org is the client's.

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
import base64
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol, cast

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
from githubkit.versions.latest.models import FullRepository
from nacl.public import PublicKey, SealedBox

from pathcreators.integrations.github.errors import (
    CollaboratorLimitError,
    GitHubError,
    GitHubUnavailableError,
    PermissionMissingError,
    RateLimitError,
    RepoNameTakenError,
    RepoTransferRefusedError,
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


@dataclass(frozen=True)
class RepoRef:
    """A repository in the org."""

    owner: str
    name: str
    id: int
    """Stable: a repository can be renamed, its id stays. Webhooks carry it."""
    private: bool
    clone_url: str
    html_url: str
    template_full_name: str | None = None
    """``owner/name`` of the template it was generated from, if any."""
    created: bool = False
    """True when this call created it; False when it already existed (a retry)."""
    archived: bool = False
    """Archived: read-only for everyone (the close policy, E13.S2)."""
    owner_id: int | None = None
    """The owning account's stable id (an org, or a person after a transfer)."""
    created_at: datetime | None = None
    """When GitHub created it."""
    description: str | None = None
    """F-07: our creation attempt's nonce is in it, which tells our own repository apart."""

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class ScopedToken:
    """An installation token limited to some repositories and permissions (GitHub: 1 hour)."""

    token: str
    expires_at: datetime

    def __repr__(self) -> str:  # never the token
        return f"ScopedToken(expires_at={self.expires_at.isoformat()})"


@dataclass(frozen=True)
class InviteResult:
    status: Literal["invited", "already_collaborator"]
    invitation_id: int | None = None


@dataclass(frozen=True)
class RepoInvitation:
    """An open (or expired) invitation to a repository."""

    id: int
    invitee_login: str | None
    invitee_id: int | None
    expired: bool
    created_at: datetime | None = None


@dataclass(frozen=True)
class WorkflowJob:
    """One job of a GitHub Actions run (E10.S2: why a deploy failed, GIT-09)."""

    id: int
    name: str
    status: str
    """``queued``, ``in_progress`` or ``completed``."""
    conclusion: str | None
    """``success``, ``failure``, ``cancelled``... once completed."""
    failed_steps: tuple[str, ...] = ()
    """The names of the steps that failed, in order."""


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

    # --- repositories (E07.S2) -------------------------------------------------------------

    async def get_repo(self, name: str) -> RepoRef | None:
        """The org's repository with this name, or None."""
        ...

    async def create_repo_from_template(
        self, name: str, *, template: str, description: str = "", private: bool = True
    ) -> RepoRef:
        """Generate ``name`` from the org's ``template`` (GIT-01). If it exists already and was
        made from that template (a retry after a timeout), it is returned with
        ``created=False``; if it exists otherwise, ``RepoNameTakenError``."""
        ...

    async def wait_until_populated(
        self, name: str, *, max_wait: float = 60.0, interval: float = 1.0
    ) -> str:
        """Wait for GitHub's asynchronous template copy (an empty repository answers 409).
        Returns the first commit's SHA; ``GitHubUnavailableError`` if still empty after
        ``max_wait`` seconds."""
        ...

    async def set_actions_secret(self, repo: str, name: str, value: str) -> None:
        """Encrypt ``value`` with the repository's public key and store it (GIT-03, GIT-08)."""
        ...

    async def set_actions_variable(self, repo: str, name: str, value: str) -> None:
        """Create or update a plain-text Actions variable (non-secret deploy settings)."""
        ...

    async def delete_actions_secret(self, repo: str, name: str) -> None:
        """Delete a repository-wide Actions secret. Already gone is fine. Needs Secrets
        (write)."""
        ...

    async def delete_actions_variable(self, repo: str, name: str) -> None:
        """Delete an Actions variable. Already gone is fine. Needs Variables (write)."""
        ...

    async def ensure_environment(self, repo: str, name: str, *, branch: str) -> None:
        """Create or update the deployment environment ``name`` so that only runs on
        ``branch`` may use it (a custom deployment branch policy with exactly that branch;
        any other policy is removed). Needs Administration (write) (F-03). On GitHub Free,
        private repositories have no environments: GitHub refuses (403/404/422), which the
        caller reports as a setup failure (``PATHCREATORS_GITHUB_ENVIRONMENTS``)."""
        ...

    async def set_environment_secret(
        self, repo: str, environment: str, name: str, value: str
    ) -> None:
        """Encrypt ``value`` with the environment's public key and store it as an environment
        secret: only jobs that run in that environment receive it. Needs Environments (write)
        (F-03)."""
        ...

    async def list_collaborators(self, repo: str) -> list[GitHubUser]:
        """Every direct collaborator of the repository (outside collaborators and org members
        added to it; not owners or teams), all pages (F-07). Needs Metadata (read)."""
        ...

    async def invite_collaborator(
        self, repo: str, username: str, *, permission: str = "push"
    ) -> InviteResult:
        """Add an outside collaborator (D-14); GitHub emails them an invitation. A second call
        while it is open returns the same invitation. ``CollaboratorLimitError`` when GitHub
        refuses (invitation limit, no seat)."""
        ...

    async def is_collaborator(self, repo: str, username: str) -> bool:
        """True once they accepted (or were added directly)."""
        ...

    async def list_invitations(self, repo: str) -> list[RepoInvitation]:
        """Every open or expired invitation of the repository, all pages."""
        ...

    async def cancel_invitation(self, repo: str, invitation_id: int) -> None:
        """Delete an invitation. Already gone is fine."""
        ...

    async def remove_collaborator(self, repo: str, username: str) -> None:
        """Take a collaborator's access away. Not a collaborator is fine."""
        ...

    async def repo_token(self, repo: str, permissions: dict[str, str]) -> ScopedToken:
        """An installation token for this one repository with only ``permissions`` (for
        example ``{"packages": "read"}`` for the cluster to pull the team's image)."""
        ...

    # --- after the event (E13.S2, D-10) ----------------------------------------------------

    async def get_repo_by_id(self, repo_id: int) -> RepoRef | None:
        """The repository with this stable id, wherever it is now, or None when the App can't
        see it any more: deleted, or transferred out of the org (the App is installed on the
        org only)."""
        ...

    async def get_repo_at(self, owner: str, name: str) -> RepoRef | None:
        """``owner/name`` anywhere on GitHub (a repository transferred to a person), or None
        if it isn't there or the App can't see it (a private repository outside the org)."""
        ...

    async def set_archived(self, repo: str, archived: bool) -> RepoRef:
        """Archive the org's repository (read-only for everyone, collaborators included) or
        un-archive it. Archiving an archived repository changes nothing."""
        ...

    async def transfer_repo(self, repo: str, new_owner: str) -> RepoRef:
        """Ask GitHub to move the org's repository to ``new_owner`` (a person's login), keeping
        its name. GitHub finishes it asynchronously (and may ask the new owner to accept), so
        check with ``get_repo_by_id``. ``RepoTransferRefusedError`` when GitHub refuses (the
        account already has a repository with that name, for example). Needs the App's
        Administration (write) permission."""
        ...

    # --- deploy runs (E10.S2, GIT-09) --------------------------------------------------------

    async def list_run_jobs(self, repo: str, run_id: int, attempt: int) -> list[WorkflowJob]:
        """The jobs of one attempt of an Actions run in the org's repository (first page,
        enough for the one-job deploy workflow). Empty if the run is gone. Needs the App's
        Actions (read) permission."""
        ...

    async def job_log_tail(self, repo: str, job_id: int, max_bytes: int) -> str:
        """The last ``max_bytes`` of a job's plain-text log ("" if it is gone or not written
        yet). Never holds more than about twice that in memory, however long the log."""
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
        self._inst_id: int | None = None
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
                self._inst_id = resp.parsed_data.id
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
        return await self._run(fn, missing_ok=True)

    async def _run[T](
        self,
        fn: Callable[[GitHub[Any]], Awaitable[T]],
        *,
        missing_ok: bool = False,
        refine: Callable[[RequestFailed], GitHubError | None] | None = None,
    ) -> T | None:
        """Run one request as the installation. With ``missing_ok`` a 404 gives None. ``refine``
        may turn a refusal into a more specific error before the generic translation. A 401
        resets the credentials and retries once."""
        for attempt in (1, 2):
            try:
                return await fn(await self._installation())
            except RequestFailed as exc:
                status = exc.response.status_code
                if status == 404 and missing_ok:
                    return None
                if refine is not None and not isinstance(exc, RateLimitExceeded):
                    refined = refine(exc)
                    if refined is not None:
                        refined.status = status
                        raise refined from None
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

    # --- repositories (GIT-01, GIT-03) ---------------------------------------------------

    async def _must[T](
        self,
        fn: Callable[[GitHub[Any]], Awaitable[T]],
        refine: Callable[[RequestFailed], GitHubError | None] | None = None,
    ) -> T:
        result = await self._run(fn, refine=refine)
        assert result is not None  # noqa: S101 - _run returns None only with missing_ok
        return result

    async def get_repo(self, name: str) -> RepoRef | None:
        resp = await self._get(lambda gh: gh.rest.repos.async_get(self.org, name))
        return None if resp is None else _repo(resp.parsed_data, created=False)

    async def create_repo_from_template(
        self, name: str, *, template: str, description: str = "", private: bool = True
    ) -> RepoRef:
        taken = False

        def refine(exc: RequestFailed) -> GitHubError | None:
            nonlocal taken
            taken = _is_name_taken(exc)
            return RepoNameTakenError("that repository name is taken") if taken else None

        try:
            resp = await self._must(
                lambda gh: gh.rest.repos.async_create_using_template(
                    self.org,
                    template,
                    owner=self.org,
                    name=name,
                    description=description,
                    private=private,
                    include_all_branches=False,
                ),
                refine,
            )
        except RepoNameTakenError:
            existing = await self.get_repo(name)
            wanted = f"{self.org}/{template}".lower()
            if existing is None or (existing.template_full_name or "").lower() != wanted:
                raise RepoNameTakenError(
                    "a repository with that name exists and wasn't made from the template"
                ) from None
            return existing
        return _repo(resp.parsed_data, created=True)

    async def wait_until_populated(
        self, name: str, *, max_wait: float = 60.0, interval: float = 1.0
    ) -> str:
        deadline = time.monotonic() + max_wait

        def empty(exc: RequestFailed) -> GitHubError | None:
            return _StillEmptyError() if exc.response.status_code == 409 else None

        while True:
            try:
                resp = await self._must(
                    lambda gh: gh.rest.repos.async_list_commits(self.org, name, per_page=1),
                    empty,
                )
                commits = resp.parsed_data
                if commits:
                    return str(commits[0].sha)
            except _StillEmptyError:
                pass
            if time.monotonic() > deadline:
                raise GitHubUnavailableError(
                    f"the new repository was still empty after {max_wait:.0f} seconds"
                )
            await asyncio.sleep(interval)

    async def set_actions_secret(self, repo: str, name: str, value: str) -> None:
        key = (
            await self._must(lambda gh: gh.rest.actions.async_get_repo_public_key(self.org, repo))
        ).parsed_data
        sealed = SealedBox(PublicKey(base64.b64decode(key.key))).encrypt(value.encode())
        await self._must(
            lambda gh: gh.rest.actions.async_create_or_update_repo_secret(
                self.org,
                repo,
                name,
                encrypted_value=base64.b64encode(sealed).decode(),
                key_id=key.key_id,
            )
        )

    async def set_actions_variable(self, repo: str, name: str, value: str) -> None:
        updated = await self._run(
            lambda gh: gh.rest.actions.async_update_repo_variable(
                self.org, repo, name, value=value
            ),
            missing_ok=True,
        )
        if updated is not None:
            return

        def exists(exc: RequestFailed) -> GitHubError | None:
            # Created by someone else between our two calls: update it after all.
            return _AlreadyExistsError() if exc.response.status_code == 409 else None

        try:
            await self._must(
                lambda gh: gh.rest.actions.async_create_repo_variable(
                    self.org, repo, name=name, value=value
                ),
                exists,
            )
        except _AlreadyExistsError:
            await self._must(
                lambda gh: gh.rest.actions.async_update_repo_variable(
                    self.org, repo, name, value=value
                )
            )

    async def delete_actions_secret(self, repo: str, name: str) -> None:
        await self._run(
            lambda gh: gh.rest.actions.async_delete_repo_secret(self.org, repo, name),
            missing_ok=True,
        )

    async def delete_actions_variable(self, repo: str, name: str) -> None:
        await self._run(
            lambda gh: gh.rest.actions.async_delete_repo_variable(self.org, repo, name),
            missing_ok=True,
        )

    async def ensure_environment(self, repo: str, name: str, *, branch: str) -> None:
        await self._must(
            lambda gh: gh.rest.repos.async_create_or_update_environment(
                self.org,
                repo,
                name,
                deployment_branch_policy={
                    "protected_branches": False,
                    "custom_branch_policies": True,
                },
            ),
        )
        listed = await self._must(
            lambda gh: gh.rest.repos.async_list_deployment_branch_policies(
                self.org, repo, name, per_page=100
            ),
        )
        found = False
        for policy in listed.parsed_data.branch_policies:
            if policy.name == branch and policy.type != "tag" and not found:
                found = True
                continue
            if isinstance(policy.id, int):  # someone else's rule: only ``branch`` deploys
                await self._delete_branch_policy(repo, name, policy.id)
        if not found:
            await self._must(
                lambda gh: gh.rest.repos.async_create_deployment_branch_policy(
                    self.org, repo, name, name=branch, type="branch"
                ),
            )

    async def _delete_branch_policy(self, repo: str, environment: str, policy_id: int) -> None:
        await self._run(
            lambda gh: gh.rest.repos.async_delete_deployment_branch_policy(
                self.org, repo, environment, policy_id
            ),
            missing_ok=True,
        )

    async def set_environment_secret(
        self, repo: str, environment: str, name: str, value: str
    ) -> None:
        key = (
            await self._must(
                lambda gh: gh.rest.actions.async_get_environment_public_key(
                    self.org, repo, environment
                ),
            )
        ).parsed_data
        sealed = SealedBox(PublicKey(base64.b64decode(key.key))).encrypt(value.encode())
        await self._must(
            lambda gh: gh.rest.actions.async_create_or_update_environment_secret(
                self.org,
                repo,
                environment,
                name,
                encrypted_value=base64.b64encode(sealed).decode(),
                key_id=key.key_id,
            ),
        )

    async def list_collaborators(self, repo: str) -> list[GitHubUser]:
        async def collect(gh: GitHub[Any]) -> list[GitHubUser]:
            out: list[GitHubUser] = []
            async for person in gh.rest.paginate(
                gh.rest.repos.async_list_collaborators,
                owner=self.org,
                repo=repo,
                affiliation="direct",
                per_page=100,
            ):
                out.append(GitHubUser(login=person.login, id=person.id))
            return out

        return await self._must(collect)

    # --- collaborators (GIT-03 to GIT-06) ------------------------------------------------

    async def invite_collaborator(
        self, repo: str, username: str, *, permission: str = "push"
    ) -> InviteResult:
        if not is_valid_login(username):
            raise GitHubError("that isn't a GitHub username")

        def limit(exc: RequestFailed) -> GitHubError | None:
            text = _validation_text(exc).lower()
            # GitHub does not document this body: 422 with "limit" or "seat" is our reading
            # (ADR-004, confirm at go-live).
            if exc.response.status_code == 422 and ("limit" in text or "seat" in text):
                return CollaboratorLimitError("GitHub refused the invitation: " + text[:200])
            return None

        resp = await self._must(
            lambda gh: gh.rest.repos.async_add_collaborator(
                self.org, repo, username, permission=permission
            ),
            limit,
        )
        if resp.status_code == 204:
            return InviteResult("already_collaborator")
        return InviteResult("invited", resp.parsed_data.id)

    async def is_collaborator(self, repo: str, username: str) -> bool:
        if not is_valid_login(username):
            return False
        resp = await self._get(
            lambda gh: gh.rest.repos.async_check_collaborator(self.org, repo, username)
        )
        return resp is not None and resp.status_code == 204

    async def list_invitations(self, repo: str) -> list[RepoInvitation]:
        async def collect(gh: GitHub[Any]) -> list[RepoInvitation]:
            out: list[RepoInvitation] = []
            async for inv in gh.rest.paginate(
                gh.rest.repos.async_list_invitations, owner=self.org, repo=repo, per_page=100
            ):
                invitee = inv.invitee
                out.append(
                    RepoInvitation(
                        id=inv.id,
                        invitee_login=invitee.login if invitee else None,
                        invitee_id=invitee.id if invitee else None,
                        expired=bool(inv.expired),
                        created_at=inv.created_at,
                    )
                )
            return out

        return await self._must(collect)

    async def cancel_invitation(self, repo: str, invitation_id: int) -> None:
        await self._run(
            lambda gh: gh.rest.repos.async_delete_invitation(self.org, repo, invitation_id),
            missing_ok=True,
        )

    async def remove_collaborator(self, repo: str, username: str) -> None:
        if not is_valid_login(username):
            return
        await self._run(
            lambda gh: gh.rest.repos.async_remove_collaborator(self.org, repo, username),
            missing_ok=True,
        )

    async def repo_token(self, repo: str, permissions: dict[str, str]) -> ScopedToken:
        await self._installation()
        inst_id = self._inst_id
        assert inst_id is not None  # noqa: S101 - set by _installation
        app = self._app
        resp = await _call(
            lambda: app.rest.apps.async_create_installation_access_token(
                inst_id, repositories=[repo], permissions=cast(Any, permissions)
            )
        )
        data = resp.parsed_data
        expires = datetime.fromisoformat(str(data.expires_at).replace("Z", "+00:00"))
        return ScopedToken(token=data.token, expires_at=expires)

    # --- after the event (E13.S2, D-10) ----------------------------------------------------

    async def get_repo_by_id(self, repo_id: int) -> RepoRef | None:
        # ``GET /repositories/{id}`` follows renames and transfers; it isn't in GitHub's
        # OpenAPI description, so githubkit has no method for it.
        resp = await self._get(
            lambda gh: gh.arequest(
                "GET", f"/repositories/{int(repo_id)}", response_model=FullRepository
            )
        )
        return None if resp is None else _repo(resp.parsed_data, created=False)

    async def get_repo_at(self, owner: str, name: str) -> RepoRef | None:
        if not is_valid_login(owner):
            return None
        resp = await self._get(lambda gh: gh.rest.repos.async_get(owner, name))
        return None if resp is None else _repo(resp.parsed_data, created=False)

    async def set_archived(self, repo: str, archived: bool) -> RepoRef:
        resp = await self._must(
            lambda gh: gh.rest.repos.async_update(self.org, repo, archived=archived)
        )
        return _repo(resp.parsed_data, created=False)

    async def transfer_repo(self, repo: str, new_owner: str) -> RepoRef:
        if not is_valid_login(new_owner):
            raise GitHubError("that isn't a GitHub username")

        def refused(exc: RequestFailed) -> GitHubError | None:
            if exc.response.status_code == 422:
                return RepoTransferRefusedError(
                    "GitHub refused the transfer: " + _validation_text(exc)[:200]
                )
            return None

        resp = await self._must(
            lambda gh: gh.rest.repos.async_transfer(self.org, repo, new_owner=new_owner),
            refused,
        )
        return _repo(resp.parsed_data, created=False)

    # --- deploy runs (E10.S2) -------------------------------------------------------------

    async def list_run_jobs(self, repo: str, run_id: int, attempt: int) -> list[WorkflowJob]:
        resp = await self._get(
            lambda gh: gh.rest.actions.async_list_jobs_for_workflow_run_attempt(
                self.org, repo, int(run_id), int(attempt), per_page=30
            )
        )
        if resp is None:
            return []
        return [_job(j) for j in resp.parsed_data.jobs]

    async def job_log_tail(self, repo: str, job_id: int, max_bytes: int) -> str:
        async def tail(gh: GitHub[Any]) -> str:
            # GitHub answers with a redirect to a short-lived download link; githubkit follows
            # it. Streamed, keeping only the end.
            resp = await gh.arequest(
                "GET", f"/repos/{self.org}/{repo}/actions/jobs/{int(job_id)}/logs", stream=True
            )
            raw = resp.raw_response
            kept = bytearray()
            try:
                async for chunk in raw.aiter_bytes():
                    kept += chunk
                    if len(kept) > 2 * max_bytes:
                        del kept[: len(kept) - max_bytes]
            finally:
                await raw.aclose()
            return bytes(kept[-max_bytes:]).decode("utf-8", errors="replace")

        result = await self._get(tail)
        return result or ""


def _job(j: Any) -> WorkflowJob:
    steps = getattr(j, "steps", None) or []
    return WorkflowJob(
        id=int(j.id),
        name=str(j.name),
        status=str(j.status),
        conclusion=str(j.conclusion) if j.conclusion else None,
        failed_steps=tuple(str(s.name) for s in steps if s.conclusion == "failure"),
    )


class _StillEmptyError(GitHubError):
    """Internal: the repository has no commits yet (409)."""


class _AlreadyExistsError(GitHubError):
    """Internal: the Actions variable exists already (409)."""


def _repo(r: Any, *, created: bool) -> RepoRef:
    template = getattr(r, "template_repository", None)
    return RepoRef(
        owner=r.owner.login,
        name=r.name,
        id=r.id,
        private=bool(r.private),
        clone_url=r.clone_url,
        html_url=r.html_url,
        template_full_name=template.full_name if template else None,
        created=created,
        archived=getattr(r, "archived", False) is True,
        owner_id=getattr(r.owner, "id", None),
        created_at=getattr(r, "created_at", None),
        description=getattr(r, "description", None) or None,
    )


def _validation(exc: RequestFailed) -> tuple[str, list[dict[str, Any]]]:
    try:
        body = exc.response.raw_response.json()
    except ValueError:
        return exc.response.raw_response.reason_phrase, []
    if not isinstance(body, dict):
        return "", []
    errors = [e for e in body.get("errors") or [] if isinstance(e, dict)]
    return str(body.get("message", "")), errors


def _validation_text(exc: RequestFailed) -> str:
    """GitHub's message plus any validation messages; never the whole body."""
    message, errors = _validation(exc)
    parts = [message, *(str(e["message"]) for e in errors if e.get("message"))]
    return "; ".join(p for p in parts if p)


def _is_name_taken(exc: RequestFailed) -> bool:
    """422 from "generate" because the name exists. Matched on the structured error
    (``errors[].field == "name"``, as GitHub documents validation errors), with the text as a
    fallback (the exact text is unconfirmed: confirm at go-live)."""
    if exc.response.status_code != 422:
        return False
    _, errors = _validation(exc)
    if any(e.get("field") == "name" for e in errors):
        return True
    return "already exists" in _validation_text(exc).lower()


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
