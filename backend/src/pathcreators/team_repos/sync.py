"""What the worker does on GitHub for a team repository (E07.S2, ADR-004 flow).

``RepositoryWorker`` holds the GitHub client and the Kubernetes client; the reconciler
(``orchestrator/reconcilers/repository.py``) and its periodic jobs call it. Every method is
idempotent and safe to run again after any failure, and none holds a database transaction open
while GitHub or Kubernetes is asked.

* ``create``: the repository part (GIT-01, GIT-03). Generate the repository from the template
  in the org, private; wait for GitHub's copy; write the deploy wiring (``PC_KUBECONFIG`` as an
  Actions secret, the image, app host, namespace and team as Actions variables); invite every
  member. A name GitHub already has for something else gets ``-2``, ``-3``...
* ``sync_members``: access follows membership (GIT-02 back-fill, GIT-04). Every member whose
  intake has a ``github_verified`` id and no invitation yet is invited as an outside
  collaborator with write access (D-14); an account that isn't a member's any more loses its
  access or its invitation. Ids are re-resolved *by id* before acting, so a renamed account is
  still the right person and a freed login is never invited. A member whose verified account
  becomes another one (E07.S6) is just that: the new id is invited and the old one removed,
  audited with ``reason: account_changed``. A rename of the same id changes nothing.
* ``poll``: the fallback for missed webhooks (GIT-05): one ``GET .../invitations`` per
  repository with open invitations, then a collaborator check for the ones that disappeared.
* ``rotate_deploy_credential`` (F-03): after someone left, was removed or changed account (or
  the team was withdrawn or rejected during its event), and once no removal is still in
  flight, recreate the namespace's ``deploy`` ServiceAccount (a bound token dies with the
  account it was minted for, so every copy of the old ``PC_KUBECONFIG`` stops working) and
  write a fresh one. A removal GitHub refused doesn't hold it up (it is warned and audited, and
  rotates again once it succeeds). The sync job runs it. It can't stop a workflow the person
  committed before leaving from reading each fresh copy: that is the residual of F-03.
* ``PC_KUBECONFIG`` is an **environment** secret of the repository's ``live`` environment,
  which only runs on ``main`` may use (F-03): a workflow pushed to another branch never gets it.
  The template's job takes its environment from the ``PC_DEPLOY_ENVIRONMENT`` variable, which
  is ``live`` here. That is ``PATHCREATORS_GITHUB_ENVIRONMENTS=required``; the default ``off``
  (ADR-004's GitHub Free org, where private repositories have no environments) keeps it
  repository-wide, deletes the variable (the job then names no environment), warns once per
  org and shows managers why (``deploy_secret_scope``).
* Adopting an existing repository (F-07): a copy of the template that GitHub already has under
  the name is used only if it is ours, i.e. its description carries the random nonce our own
  earlier attempt for that name sent. Anyone else's copy is refused
  with a message for the manager. On adoption, every direct collaborator and invitation that
  isn't one of the team's verified members is removed.
* ``renew_credentials``: re-issue ``PC_KUBECONFIG`` when less than
  ``team_repo_deploy_renew_before_hours`` remain, and rewrite the namespace's ``ghcr-pull``
  Secret before its hour is up, while the team is Ready or Active and until the event's end plus
  ``team_repo_credential_grace_hours``. A deploy token never outlives that either.
* ``remove_all``: the part's teardown (a team withdrawn or rejected before the event): every
  collaborator and invitation goes, and the wiring is forgotten (it belonged to the namespace,
  which goes too); the repository itself stays (the close policy decides). If the team is
  approved again, the next **Create repository** re-uses it and wires the new namespace.

Usernames are never logged (GitHub ids are).
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.integrations.github import (
    CollaboratorLimitError,
    GitHubClient,
    GitHubError,
    GitHubUnavailableError,
    PermissionMissingError,
    RepoNameTakenError,
    RepoRef,
)
from pathcreators.integrations.kubernetes import (
    KubernetesApi,
    KubernetesError,
    ObjectRef,
    get_kubernetes_api,
)
from pathcreators.integrations.kubernetes.team_namespace import (
    TeamNamespaceSettings,
    deploy_kubeconfig,
    render_team_namespace,
)
from pathcreators.orchestrator.framework import EnvironmentSpec, ReconcileError
from pathcreators.orchestrator.state.machine import EnvState
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.orchestrator.state.names import slug
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import (
    ENVIRONMENTS_UNAVAILABLE,
    SCOPE_ENVIRONMENT,
    SCOPE_REPOSITORY,
    CollaboratorStatus,
    TeamRepoCollaborator,
    TeamRepository,
)
from pathcreators.team_repos.names import with_suffix
from pathcreators.team_repos.queries import (
    MemberAccount,
    collaborators_of,
    member_accounts,
    repository_of,
)
from pathcreators.team_repos.registry import (
    PULL_SECRET_NAME,
    NoPullCredentials,
    PullCredentials,
    pull_credentials,
    pull_secret,
)
from pathcreators.team_repos.settings import TeamRepoSettings

log = structlog.get_logger(__name__)

ACTOR = audit.Actor.system("team-repos")
DEPLOY_SERVICE_ACCOUNT = "deploy"
SECRET_KUBECONFIG = "PC_KUBECONFIG"  # noqa: S105  (the secret's name, not a value)
DEPLOY_ENVIRONMENT = "live"
"""The repository's deployment environment holding ``PC_KUBECONFIG`` (F-03). The template's
workflow names it (checked by a test against the file)."""
DEPLOY_BRANCH = "main"
"""The only branch whose runs may use ``DEPLOY_ENVIRONMENT``: the workflow's trigger."""
ENVIRONMENT_VARIABLE = "PC_DEPLOY_ENVIRONMENT"
"""The Actions variable the template's job takes its ``environment`` from: ``live`` in
``required`` mode, absent in ``off`` mode, so a job on a plan without private-repository
environments names none (an unset variable reads as an empty string)."""
_ORGS_WARNED: set[str] = set()
"""Orgs already warned about a repository-wide deploy secret (once per org and process)."""
EnvironmentsMode = Literal["required", "off"]
VARIABLES = ("PC_IMAGE", "PC_IMAGE_PULL", "PC_TEAM", "PC_NAMESPACE", "PC_APP_HOST", "PC_API_URL")
"""The Actions variables the template's workflow reads (checked by a test against it)."""
MAX_NAME_TRIES = 9
REMOVAL_BACKOFF_BASE = timedelta(minutes=15)
REMOVAL_BACKOFF_MAX = timedelta(hours=24)
OPEN = (CollaboratorStatus.PENDING.value, CollaboratorStatus.EXPIRED.value)
LIVE_STATES = (EnvState.READY.value, EnvState.ACTIVE.value)
"""Environments whose repository gets invitations from the periodic jobs (removals run in any
state) and whose credentials are renewed."""

TeamLock = Callable[[uuid.UUID], AbstractAsyncContextManager[bool]]


def utcnow() -> datetime:
    return datetime.now(UTC)


def app_host(settings: TeamRepoSettings, *, event_name: str, team_name: str) -> str:
    """``<team>.<event>.<apps domain>`` (ADR-005 "URL and TLS"): only a fallback. The real
    hostname is the one the ``web_address`` part claimed (``team_environments.app_host``, with
    the event's unique slug and a numbered team label on a collision, E07.S4)."""
    team = slug(team_name, 30) or "team"
    event = slug(event_name, 30) or "event"
    return f"{team}.{event}.{settings.team_repo_apps_domain}"


def api_url(settings: TeamRepoSettings) -> str:
    """PathCreators' public address, where the workflow reports deploys (``PC_API_URL``)."""
    from pathcreators.security.auth.settings import AuthSettings

    url = settings.team_repo_api_url or get_settings(AuthSettings).auth_public_base_url
    return url.rstrip("/")


def deploy_variables(
    settings: TeamRepoSettings,
    *,
    org: str,
    repo: str,
    spec: EnvironmentSpec,
    host: str | None = None,
) -> dict[str, str]:
    """The non-secret deploy settings, as the template's workflow reads them. ``host``: the
    environment's claimed hostname (``app_host``), if it has one yet."""
    push = settings.team_repo_image_registry.format(org=org.lower()).rstrip("/")
    pull = (settings.team_repo_image_pull_registry or push).format(org=org.lower()).rstrip("/")
    return {
        "PC_IMAGE": f"{push}/{repo}",
        "PC_IMAGE_PULL": f"{pull}/{repo}",
        "PC_TEAM": slug(spec.team_name, 30) or "team",
        "PC_NAMESPACE": spec.namespace,
        "PC_APP_HOST": host
        or app_host(settings, event_name=spec.event_name, team_name=spec.team_name),
        "PC_API_URL": api_url(settings),
    }


def github_failure(action: str, exc: GitHubError) -> ReconcileError:
    """A GitHub failure in words for the console and the team page."""
    if isinstance(exc, PermissionMissingError):
        return ReconcileError(
            f"GitHub refused to {action}: the PathCreators GitHub App is missing a permission. "
            "A FaithTech admin needs to fix the App's settings (see the go-live notes).",
            retryable=False,
        )
    if isinstance(exc, GitHubUnavailableError):
        return ReconcileError(f"GitHub didn't answer while trying to {action}. Trying again.")
    return ReconcileError(f"GitHub refused to {action} ({exc}).")


@dataclass
class SyncReport:
    invited: int = 0
    pending: int = 0
    accepted: int = 0
    removed: int = 0
    failed: int = 0
    not_invited: int = 0
    """Members without a verified GitHub username (back-filled once they have one)."""
    errors: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {
            "invited": self.invited,
            "pending": self.pending,
            "accepted": self.accepted,
            "not_invited": self.not_invited,
        }


class RepositoryWorker:
    def __init__(
        self,
        github: GitHubClient,
        kubernetes: KubernetesApi | None,
        settings: TeamRepoSettings,
        *,
        org: str,
        template: str,
        clock: Callable[[], datetime] = utcnow,
        pull: PullCredentials | None = None,
        namespace_settings: TeamNamespaceSettings | None = None,
        environments: EnvironmentsMode = "off",
    ) -> None:
        self.github = github
        self._kubernetes = kubernetes
        self.settings = settings
        self.org = org
        self.template = template
        self.clock = clock
        self.pull = pull or pull_credentials(settings, github)
        self._namespace_settings = namespace_settings
        self.environments = environments
        """``PATHCREATORS_GITHUB_ENVIRONMENTS``: where ``PC_KUBECONFIG`` goes (F-03)."""

    @property
    def kubernetes(self) -> KubernetesApi:
        """The cluster client, built on first use (only the worker holds its credentials)."""
        if self._kubernetes is None:
            self._kubernetes = get_kubernetes_api()
        return self._kubernetes

    # --- the repository part -------------------------------------------------------------

    async def create(
        self, database: Database, spec: EnvironmentSpec, *, reprovision: bool = False
    ) -> dict[str, Any]:
        async with database.session() as s:
            repo = await repository_of(s, spec.team_id)
            if repo is None:
                raise ReconcileError(
                    "Nobody asked for a repository for this team yet.", retryable=False
                )
            repo_id, wired = repo.id, repo.wired_at is not None
        ref = await self._ensure_created(database, spec, repo_id)
        try:
            await self.github.wait_until_populated(
                ref.name, max_wait=self.settings.team_repo_populate_timeout_seconds
            )
        except GitHubError as exc:
            raise github_failure("copy the starter files into the repository", exc) from None
        if not wired or reprovision:
            await self._wire(database, spec, repo_id, ref.name, variables=True)
        report = await self.sync_members(
            database, spec.team_id, retry_failed=reprovision, invites=True
        )
        return {
            "repository": ref.full_name,
            "url": ref.html_url,
            "wired": True,
            **report.counts(),
        }

    async def _ensure_created(
        self, database: Database, spec: EnvironmentSpec, repo_id: uuid.UUID
    ) -> RepoRef:
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            assert repo is not None  # noqa: S101 - just read
            base, known_id = repo.name, repo.github_id
            attempted, attempted_nonce = repo.last_attempted_name, repo.last_attempt_nonce
        if known_id is not None:
            try:
                ref = await self.github.get_repo(base)
            except GitHubError as exc:
                raise github_failure("find the team's repository", exc) from None
            if ref is not None and ref.id == known_id:
                await self._record_env(database, spec, repo_id, ref)  # a new environment
                return ref
            raise ReconcileError(
                f"The team's repository {base} is no longer on GitHub under that name (deleted "
                "or renamed). A FaithTech admin needs to look at it.",
                retryable=False,
            )
        if attempted is not None and attempted != base:
            await self._note_orphan(database, repo_id, attempted)
        name = base
        for n in range(1, MAX_NAME_TRIES + 1):
            candidate = base if n == 1 else with_suffix(base, n)
            if candidate != name:
                if not await self._rename(database, repo_id, candidate):
                    continue  # another team has that name here
                name = candidate
            # The nonce an earlier attempt for this very name sent (None: never asked).
            earlier = attempted_nonce if attempted == name else None
            nonce = await self._mark_attempt(database, repo_id, name)
            try:
                ref = await self.github.create_repo_from_template(
                    name,
                    template=self.template,
                    description=(
                        f"{spec.team_name} at {spec.event_name}, made with PathCreators "
                        f"(ref {nonce})"
                    ),
                    private=True,
                )
            except RepoNameTakenError:
                log.info("team_repos.name_taken_on_github", team_id=str(spec.team_id), n=n)
                continue
            except GitHubError as exc:
                if exc.status == 404:
                    raise ReconcileError(
                        f"The starter template {self.org}/{self.template} isn't on GitHub. A "
                        "FaithTech admin needs to create it (see the go-live notes).",
                        retryable=False,
                    ) from None
                raise github_failure("create the repository", exc) from None
            if not ref.created and not ref.private:
                raise ReconcileError(
                    f"GitHub already has a public repository {ref.full_name} made from the "
                    "template. PathCreators won't use a public repository for a team: a "
                    "FaithTech admin needs to make it private or delete it.",
                    retryable=False,
                )
            if not ref.created:
                await self._adopt(database, spec, repo_id, ref, nonce=earlier)
            if await self._record_created(database, spec, repo_id, ref):
                return ref
        raise ReconcileError(
            f"GitHub already has repositories named {base} and {with_suffix(base, 2)} to "
            f"{with_suffix(base, MAX_NAME_TRIES)}. A FaithTech admin needs to pick a name.",
            retryable=False,
        )

    async def _rename(self, database: Database, repo_id: uuid.UUID, name: str) -> bool:
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            assert repo is not None  # noqa: S101
            repo.name = name
            try:
                await s.commit()
            except IntegrityError:
                return False
        return True

    async def _mark_attempt(self, database: Database, repo_id: uuid.UUID, name: str) -> str:
        """Record that we are about to ask GitHub for ``name``, with a random nonce that goes
        into the new repository's description (F-07). A retry for the same name keeps the
        nonce, so the repository a lost reply made carries it. Returns the nonce."""
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            assert repo is not None  # noqa: S101
            if repo.last_attempted_name != name or repo.last_attempt_nonce is None:
                repo.last_attempt_nonce = secrets.token_hex(8)
            repo.last_attempted_name = name
            nonce = repo.last_attempt_nonce
            await s.commit()
        return nonce

    async def _adopt(
        self,
        database: Database,
        spec: EnvironmentSpec,
        repo_id: uuid.UUID,
        ref: RepoRef,
        *,
        nonce: str | None,
    ) -> None:
        """GitHub already has a private copy of the template under the name (F-07). Use it
        only if it is the one our own earlier attempt made (that attempt's reply was lost):
        its description carries that attempt's random ``nonce``, which nobody else could know
        before GitHub had the repository. Then remove every direct collaborator and invitation
        that isn't one of the team's verified members. Otherwise refuse: someone else made it,
        and their people would keep its access."""
        ours = nonce is not None and f"(ref {nonce})" in (ref.description or "")
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id)
            assert repo is not None  # noqa: S101
            team = await s.get(Team, spec.team_id)
            approved = team is not None and team.status == TeamStatus.APPROVED.value
            members = await member_accounts(s, spec.team_id) if approved else []
            if not ours:
                await audit.record(
                    s,
                    actor=ACTOR,
                    action="team_repository.adoption_refused",
                    target_type="team_repository",
                    target_id=repo.id,
                    event_id=repo.event_id,
                    team_id=repo.team_id,
                    details={"repository": ref.full_name, "github_id": ref.id},
                )
                await s.commit()
        if not ours:
            log.warning("team_repos.adoption_refused", github_id=ref.id)
            raise ReconcileError(
                f"GitHub already has a repository {ref.full_name} made from the starter "
                "template, but PathCreators didn't create it for this team, so it won't use "
                "it: whoever is on it would keep their access to the team's code and deploy "
                "settings. A FaithTech admin needs to delete or rename it on GitHub, or the "
                "leader can choose another name.",
                retryable=False,
            )
        wanted = {m.github_user_id for m in members if m.invitable and m.github_user_id}
        removed: list[int] = []
        try:
            for person in await self.github.list_collaborators(ref.name):
                if person.id not in wanted:
                    await self.github.remove_collaborator(ref.name, person.login)
                    removed.append(person.id)
            for inv in await self.github.list_invitations(ref.name):
                if inv.invitee_id not in wanted:
                    await self.github.cancel_invitation(ref.name, inv.id)
                    if inv.invitee_id is not None:
                        removed.append(inv.invitee_id)
        except GitHubError as exc:
            raise github_failure("remove people who aren't on the team", exc) from None
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id)
            assert repo is not None  # noqa: S101
            await audit.record(
                s,
                actor=ACTOR,
                action="team_repository.adopted",
                target_type="team_repository",
                target_id=repo.id,
                event_id=repo.event_id,
                team_id=repo.team_id,
                details={"repository": ref.full_name, "github_id": ref.id, "removed": removed},
            )
            await s.commit()
        log.info("team_repos.adopted", github_id=ref.id, removed=len(removed))

    async def _note_orphan(self, database: Database, repo_id: uuid.UUID, name: str) -> None:
        """An earlier attempt asked GitHub for ``name`` and the leader has since renamed: if
        that attempt made a repository nobody here owns, record it for a manager to tidy up."""
        try:
            ref = await self.github.get_repo(name)
        except GitHubError:
            return  # best effort; the next attempt looks again
        wanted = f"{self.org}/{self.template}".lower()
        if ref is None or (ref.template_full_name or "").lower() != wanted:
            return
        async with database.session() as s:
            owned = await s.scalar(
                select(TeamRepository.id).where(TeamRepository.github_id == ref.id)
            )
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            if owned is not None or repo is None:
                return
            repo.orphaned_full_name = ref.full_name
            await audit.record(
                s,
                actor=ACTOR,
                action="team_repository.orphan_found",
                target_type="team_repository",
                target_id=repo.id,
                event_id=repo.event_id,
                team_id=repo.team_id,
                details={"repository": ref.full_name, "github_id": ref.id},
            )
            await s.commit()
        log.warning("team_repos.orphan_found", github_id=ref.id)

    async def _record_env(
        self, database: Database, spec: EnvironmentSpec, repo_id: uuid.UUID, ref: RepoRef
    ) -> None:
        """Put the repository's address on the team environment (again, after a re-approval)."""
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id)
            env = (
                await s.scalars(
                    select(TeamEnvironment).where(TeamEnvironment.team_id == spec.team_id)
                )
            ).one_or_none()
            if env is None or repo is None or env.repo_url == ref.html_url:
                return
            env.repo_url = ref.html_url
            env.repo_created_by_user_id = repo.requested_by_user_id
            env.repo_created_at = repo.created_on_github_at or self.clock()
            await s.commit()

    async def _record_created(
        self, database: Database, spec: EnvironmentSpec, repo_id: uuid.UUID, ref: RepoRef
    ) -> bool:
        """Store GitHub's id and address. False if that repository already belongs to another
        team here (a copy of the template with this name that isn't ours)."""
        now = self.clock()
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            assert repo is not None  # noqa: S101
            repo.github_id = ref.id
            repo.full_name = ref.full_name
            repo.html_url = ref.html_url
            repo.created_on_github_at = repo.created_on_github_at or now
            env = (
                await s.scalars(
                    select(TeamEnvironment).where(TeamEnvironment.team_id == spec.team_id)
                )
            ).one_or_none()
            if env is not None:
                env.repo_url = ref.html_url
                env.repo_created_by_user_id = repo.requested_by_user_id
                env.repo_created_at = env.repo_created_at or now
            await audit.record(
                s,
                actor=ACTOR,
                action="team_repository.created",
                target_type="team_repository",
                target_id=repo.id,
                event_id=repo.event_id,
                team_id=repo.team_id,
                details={
                    "repository": ref.full_name,
                    "github_id": ref.id,
                    "new": ref.created,
                    "private": ref.private,
                },
            )
            try:
                await s.commit()
            except IntegrityError:
                return False
        log.info("team_repos.created", team_id=str(spec.team_id), github_id=ref.id)
        return True

    def _deploy_token_seconds(self, event_end: datetime) -> int:
        """At most ``team_repo_deploy_token_hours``, never past the event's end plus the grace
        period, and at least an hour (the API server's minimum is 10 minutes)."""
        now = self.clock()
        limit = event_end + timedelta(hours=self.settings.team_repo_credential_grace_hours)
        until = min(now + timedelta(hours=self.settings.team_repo_deploy_token_hours), limit)
        return max(int((until - now).total_seconds()), 3600)

    def _template_account(self, spec: EnvironmentSpec, name: str) -> dict[str, Any]:
        """The namespace's ServiceAccount ``name`` as the namespace template renders it."""
        settings = self._namespace_settings or get_settings(TeamNamespaceSettings)
        objects = render_team_namespace(
            settings,
            namespace=spec.namespace,
            team_id=spec.team_id,
            event_id=spec.event_id,
            database_name=spec.database_name,
        )
        return next(
            o for o in objects if o["kind"] == "ServiceAccount" and o["metadata"]["name"] == name
        )

    def _default_service_account(self, spec: EnvironmentSpec) -> dict[str, Any]:
        """The namespace's ``default`` ServiceAccount as the namespace template renders it,
        plus ``imagePullSecrets: [ghcr-pull]``, so any pod there can pull the team's image. The
        namespace reconciler applies the same object without that field; the renewal job puts
        it back within ``team_repo_credential_check_interval_seconds`` (the template's own
        Deployment names the Secret itself, so it never depends on this)."""
        account = self._template_account(spec, "default")
        return {**account, "imagePullSecrets": [{"name": PULL_SECRET_NAME}]}

    async def _wire(
        self,
        database: Database,
        spec: EnvironmentSpec,
        repo_id: uuid.UUID,
        repo_name: str,
        *,
        variables: bool,
        deploy: bool = True,
        pull: bool = True,
        action: str | None = None,
    ) -> None:
        """Write ``PC_KUBECONFIG`` (the namespace's deploy identity, ADR-005) as a secret of
        the main-only ``live`` environment (F-03, removing any repository-wide copy), the
        Actions variables, and the namespace's ``ghcr-pull`` Secret. Only what is asked for.
        ``action``: the audit action (default: wired, or renewed without variables)."""
        async with database.session() as s:
            event = await s.get(Event, spec.event_id)
            assert event is not None  # noqa: S101 - foreign key
            event_end = event.ends_at
            host = await s.scalar(
                select(TeamEnvironment.app_host).where(TeamEnvironment.id == spec.environment_id)
            )
        now = self.clock()
        deploy_expires: datetime | None = None
        pull_expires: datetime | None = None
        scope: str | None = None
        written: list[str] = []
        names: dict[str, str] = {}
        try:
            if deploy:
                seconds = self._deploy_token_seconds(event_end)
                token = await self.kubernetes.create_token(
                    spec.namespace, DEPLOY_SERVICE_ACCOUNT, seconds=seconds, audiences=None
                )
                server, ca = await self.kubernetes.server()
                kubeconfig = deploy_kubeconfig(
                    server=self.settings.team_repo_kubernetes_api_url or server,
                    ca_b64=ca,
                    namespace=spec.namespace,
                    token=token,
                )
                scope = await self._store_kubeconfig(repo_name, kubeconfig)
                del kubeconfig, token
                deploy_expires = now + timedelta(seconds=seconds)
                written.append(SECRET_KUBECONFIG)
            if variables:
                names = deploy_variables(
                    self.settings, org=self.org, repo=repo_name, spec=spec, host=host
                )
                for name, value in names.items():
                    await self.github.set_actions_variable(repo_name, name, value)
            if pull:
                credential = await self.pull.for_repo(repo_name)
                if credential is not None:
                    await self.kubernetes.apply(pull_secret(spec.namespace, credential))
                    await self.kubernetes.apply(self._default_service_account(spec))
                    pull_expires = credential.expires_at
                    written.append(PULL_SECRET_NAME)
        except KubernetesError as exc:
            raise ReconcileError(
                f"The cluster refused the team's deploy credentials in {spec.namespace} "
                f"({exc.status} {exc.reason}).",
                retryable=exc.retryable,
            ) from None
        except GitHubError as exc:
            raise github_failure("store the deploy settings", exc) from None
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            assert repo is not None  # noqa: S101
            if variables:
                repo.wired_at = now
            if deploy_expires is not None:
                repo.deploy_token_expires_at = deploy_expires
            if scope is not None:
                repo.deploy_secret_scope = scope
            if pull_expires is not None:
                repo.pull_secret_expires_at = pull_expires
            await audit.record(
                s,
                actor=ACTOR,
                action=action
                or ("team_repository.wired" if variables else "team_repository.renewed"),
                target_type="team_repository",
                target_id=repo.id,
                event_id=repo.event_id,
                team_id=repo.team_id,
                details={
                    "written": written,
                    "variables": sorted(names),
                    "namespace": spec.namespace,
                    "deploy_secret_scope": scope,
                    "deploy_expires_at": deploy_expires,
                    "pull_expires_at": pull_expires,
                },
            )
            await s.commit()

    async def _store_kubeconfig(self, repo_name: str, kubeconfig: str) -> str:
        """Write ``PC_KUBECONFIG`` where ``PATHCREATORS_GITHUB_ENVIRONMENTS`` says (F-03). The
        mode is a setting, never guessed from GitHub's answers. Returns where it went
        (``deploy_secret_scope``).

        * ``required``: a secret of the main-only ``live`` environment, deleting any
          repository-wide copy. If GitHub refuses (no environments on the org's plan, or the
          App lacks Environments), the part fails with a setup error a manager sees; nothing
          falls back.
        * ``off`` (ADR-004's GitHub Free org): a repository-wide secret, replaced whenever
          someone leaves. Warned once per org; managers see it on the repository section. The
          ``PC_DEPLOY_ENVIRONMENT`` variable is deleted, so the template's job names no
          environment at all and GitHub has nothing to refuse on that plan.

        The variable is written after the environment's secret and before the repository-wide
        copy is deleted, so a run between two steps still finds ``PC_KUBECONFIG``."""
        if self.environments == "off":
            if self.org.lower() not in _ORGS_WARNED:
                _ORGS_WARNED.add(self.org.lower())
                log.warning(
                    "team_repos.deploy_secret_repository_wide",
                    org=self.org,
                    detail=ENVIRONMENTS_UNAVAILABLE,
                )
            await self.github.set_actions_secret(repo_name, SECRET_KUBECONFIG, kubeconfig)
            await self.github.delete_actions_variable(repo_name, ENVIRONMENT_VARIABLE)
            return SCOPE_REPOSITORY
        try:
            await self.github.ensure_environment(
                repo_name, DEPLOY_ENVIRONMENT, branch=DEPLOY_BRANCH
            )
            await self.github.set_environment_secret(
                repo_name, DEPLOY_ENVIRONMENT, SECRET_KUBECONFIG, kubeconfig
            )
        except (GitHubUnavailableError, PermissionMissingError):
            raise  # retried, or reported as the App's missing permission
        except GitHubError as exc:
            raise ReconcileError(
                f"GitHub refused the repository's main-only deploy environment ({exc.status}). "
                "PathCreators is set to require one (PATHCREATORS_GITHUB_ENVIRONMENTS=required): "
                "the GitHub org needs GitHub Team or Enterprise for environments on private "
                "repositories, and the App needs the Environments (write) permission. A "
                "FaithTech admin needs to fix that, or set the mode to off (see the go-live "
                "notes).",
                retryable=False,
            ) from None
        await self.github.set_actions_variable(repo_name, ENVIRONMENT_VARIABLE, DEPLOY_ENVIRONMENT)
        # A repository-wide copy (written before F-03, or in ``off`` mode) reaches every branch.
        await self.github.delete_actions_secret(repo_name, SECRET_KUBECONFIG)
        return SCOPE_ENVIRONMENT

    async def renew_credentials(self, database: Database, team_id: uuid.UUID) -> bool:
        """Renew whatever is close to expiring (see the module docstring). True if it did."""
        now = self.clock()
        async with database.session() as s:
            repo = await repository_of(s, team_id)
            env = (
                await s.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team_id))
            ).one_or_none()
            if repo is None or env is None or repo.github_id is None or repo.wired_at is None:
                return False
            if env.state not in LIVE_STATES:
                return False
            team = await s.get(Team, team_id)
            event = await s.get(Event, env.event_id)
            assert team is not None  # noqa: S101
            assert event is not None  # noqa: S101
            deploy, pull = self.renewal_due(repo, event.ends_at, now)
            if not (deploy or pull):
                return False
            spec = EnvironmentSpec(
                environment_id=env.id,
                team_id=team_id,
                event_id=env.event_id,
                team_name=team.name,
                event_name=event.name,
                namespace=env.namespace,
                database_name=env.database_name,
            )
            repo_id, name = repo.id, repo.name
        await self._wire(database, spec, repo_id, name, variables=False, deploy=deploy, pull=pull)
        log.info("team_repos.credentials_renewed", team_id=str(team_id), deploy=deploy, pull=pull)
        return True

    async def rotate_deploy_credential(self, database: Database, team_id: uuid.UUID) -> bool:
        """F-03: someone left, was removed or changed account, or the team was withdrawn or
        rejected after its event started (its namespace stays for the close policy). Once no
        removal is still in flight (``removing``: they could read the new secret), recreate the
        namespace's ``deploy`` ServiceAccount, which invalidates every token minted for it (old
        ``PC_KUBECONFIG`` copies, wherever they went), and write a fresh ``PC_KUBECONFIG``. True
        if it rotated. E10.S2's log reader mints its own tokens for the new account (a cached
        one gets a 401 once and is replaced).

        A removal GitHub refused (``removal_failed``, retried with backoff) doesn't hold the
        rotation up: everyone else's copies die now, the warning and audit say who still has
        access, and that removal, once it succeeds, asks for another rotation.

        A team withdrawn or rejected before its event loses its namespace, and the deploy
        identity with it, to the environment's removal: nothing to rotate (likewise after the
        close, which is the close policy's)."""
        started = self.clock()
        async with database.session() as s:
            repo = await repository_of(s, team_id)
            if repo is None or repo.deploy_rotation_requested_at is None:
                return False
            env = (
                await s.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team_id))
            ).one_or_none()
            if repo.github_id is None or repo.wired_at is None or env is None:
                # Nothing was handed out (or it died with the namespace): the next wiring
                # mints a fresh credential anyway.
                repo.deploy_rotation_requested_at = None
                await s.commit()
                return False
            team = await s.get(Team, team_id)
            event = await s.get(Event, env.event_id)
            assert team is not None  # noqa: S101
            assert event is not None  # noqa: S101
            if team.status != TeamStatus.APPROVED.value and env.state != EnvState.ACTIVE.value:
                # Withdrawn or rejected before the event (the namespace goes with the
                # environment), or after the close (the close policy's job).
                repo.deploy_rotation_requested_at = None
                await s.commit()
                return False
            rows = await collaborators_of(s, repo.id)
            if any(r.status == CollaboratorStatus.REMOVING.value for r in rows):
                return False  # the next sync, once their access is gone
            still_in = sorted(
                r.github_user_id
                for r in rows
                if r.status == CollaboratorStatus.REMOVAL_FAILED.value
            )
            spec = EnvironmentSpec(
                environment_id=env.id,
                team_id=team_id,
                event_id=env.event_id,
                team_name=team.name,
                event_name=event.name,
                namespace=env.namespace,
                database_name=env.database_name,
            )
            repo_id, name = repo.id, repo.name
        await self._recreate_deploy_account(spec)
        await self._wire(
            database,
            spec,
            repo_id,
            name,
            variables=False,
            deploy=True,
            pull=False,
            action="team_repository.deploy_credential_rotated",
        )
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            requested = repo.deploy_rotation_requested_at if repo else None
            if repo is not None and requested is not None and requested <= started:
                repo.deploy_rotation_requested_at = None  # a later request waits for the next run
            if repo is not None and still_in:
                await audit.record(
                    s,
                    actor=ACTOR,
                    action="team_repository.rotated_with_access_left",
                    target_type="team_repository",
                    target_id=repo.id,
                    event_id=repo.event_id,
                    team_id=repo.team_id,
                    details={"removal_failed_github_ids": still_in},
                )
            await s.commit()
        if still_in:
            # They can still reach the repository, so possibly the new secret: an admin needs
            # to remove them by hand if GitHub keeps refusing (the team page shows them).
            log.warning(
                "team_repos.deploy_credential_rotated_with_access_left",
                team_id=str(team_id),
                github_user_ids=still_in,
            )
        log.info("team_repos.deploy_credential_rotated", team_id=str(team_id))
        return True

    async def _recreate_deploy_account(self, spec: EnvironmentSpec) -> None:
        """Delete and re-create ServiceAccount ``deploy`` (same name, new UID). Its RoleBinding
        names it, so the new account has the same rights; tokens of the old one are refused."""
        ref = ObjectRef("v1", "ServiceAccount", DEPLOY_SERVICE_ACCOUNT, spec.namespace)
        try:
            before = await self.kubernetes.get(ref)
            await self.kubernetes.delete(ref)
            after = await self.kubernetes.apply(
                self._template_account(spec, DEPLOY_SERVICE_ACCOUNT)
            )
        except KubernetesError as exc:
            raise ReconcileError(
                f"The cluster refused to replace the team's deploy identity in {spec.namespace} "
                f"({exc.status} {exc.reason}).",
                retryable=exc.retryable,
            ) from None
        old_uid = (before or {}).get("metadata", {}).get("uid")
        if old_uid is not None and after.get("metadata", {}).get("uid") == old_uid:
            raise ReconcileError(
                f"The team's deploy identity in {spec.namespace} wasn't replaced yet. Trying again."
            )

    def renewal_due(
        self, repo: TeamRepository, event_end: datetime, now: datetime
    ) -> tuple[bool, bool]:
        """(deploy token due, pull Secret due), or neither once the grace period is over. A
        deploy token that already reaches the end of the grace period isn't re-issued."""
        limit = event_end + timedelta(hours=self.settings.team_repo_credential_grace_hours)
        if now >= limit:
            return False, False
        deploy_before = timedelta(hours=self.settings.team_repo_deploy_renew_before_hours)
        pull_before = timedelta(minutes=self.settings.team_repo_pull_renew_before_minutes)
        expires = repo.deploy_token_expires_at
        deploy = expires is None or (
            expires - now < deploy_before and expires < limit - timedelta(minutes=5)
        )
        pull = not isinstance(self.pull, NoPullCredentials) and (
            repo.pull_secret_expires_at is None or repo.pull_secret_expires_at - now < pull_before
        )
        return deploy, pull

    # --- membership (GIT-02 back-fill, GIT-04) -------------------------------------------

    async def sync_members(
        self,
        database: Database,
        team_id: uuid.UUID,
        *,
        retry_failed: bool = False,
        invites: bool | None = None,
    ) -> SyncReport:
        """Bring the repository's collaborators in line with the team. Raises
        ``ReconcileError`` if GitHub couldn't be asked (the caller retries later); a refusal
        for one person is recorded on their row and the others carry on.

        Removals run whatever the environment's state (a team stuck in ``creating_repo`` or
        ``failed`` still loses a leaver's access). Invitations go out only while the
        environment is Ready or Active (``invites=None``), or when the creation asks
        (``invites=True``): until then the repository isn't wired and its creation invites."""
        started = self.clock()
        report = SyncReport()
        async with database.session() as s:
            repo = await repository_of(s, team_id)
            if repo is None or repo.github_id is None:
                return report
            if invites is None:
                state = await s.scalar(
                    select(TeamEnvironment.state).where(TeamEnvironment.team_id == team_id)
                )
                invites = state in LIVE_STATES
            team = await s.get(Team, team_id)
            approved = team is not None and team.status == TeamStatus.APPROVED.value
            members = await member_accounts(s, team_id) if approved else []
            rows = {r.github_user_id: r for r in await collaborators_of(s, repo.id)}
            repo_id, name = repo.id, repo.name
        wanted = {m.github_user_id: m for m in members if m.invitable and m.github_user_id}
        members_by_user = {m.user_id: m for m in members}
        report.not_invited = sum(1 for m in members if not m.invitable)
        try:
            for gid, member in wanted.items() if invites else ():
                row = rows.get(gid)
                if not self._should_invite(row, retry_failed=retry_failed):
                    continue
                await self._invite(database, repo_id, name, member.user_id, gid, row, report)
            now = self.clock()
            for gid, row in rows.items():
                if gid in wanted or _waiting_to_retry(row, now):
                    continue
                reason = removal_reason(row, members_by_user, approved=approved)
                if await self._take_away(database, repo_id, name, row, reason=reason):
                    report.removed += 1
        except GitHubUnavailableError as exc:
            await self._note_sync(database, repo_id, started, str(exc))
            raise github_failure("update who can use the repository", exc) from None
        except PermissionMissingError as exc:
            await self._note_sync(database, repo_id, started, str(exc))
            raise github_failure("update who can use the repository", exc) from None
        await self._note_sync(database, repo_id, started, None)
        async with database.session() as s:
            for row in await collaborators_of(s, repo_id):
                if row.status == CollaboratorStatus.PENDING.value:
                    report.pending += 1
                elif row.status == CollaboratorStatus.ACCEPTED.value:
                    report.accepted += 1
        return report

    async def sync_and_rotate(self, database: Database, team_id: uuid.UUID) -> None:
        """The sync job's work for one team: access first, then the deploy credential (F-03)."""
        await self.sync_members(database, team_id)
        await self.rotate_deploy_credential(database, team_id)

    @staticmethod
    def _should_invite(row: TeamRepoCollaborator | None, *, retry_failed: bool) -> bool:
        if row is None or row.status == CollaboratorStatus.REMOVING.value:
            return True  # never invited, or came back while being removed
        return row.status == CollaboratorStatus.FAILED.value and row.auto_invite and retry_failed

    async def _current_login(self, github_user_id: int) -> str | None:
        """The account's login now, looked up by id (follows renames; None if it's gone)."""
        user = await self.github.get_user_by_id(github_user_id)
        return user.login if user else None

    async def _invite(
        self,
        database: Database,
        repo_id: uuid.UUID,
        repo_name: str,
        user_id: uuid.UUID,
        github_user_id: int,
        row: TeamRepoCollaborator | None,
        report: SyncReport,
    ) -> None:
        login = await self._current_login(github_user_id)
        now = self.clock()
        status, error, invitation_id = CollaboratorStatus.PENDING, None, None
        try:
            if login is None:
                # Terminal: the account no longer exists. Nothing more is asked of GitHub until
                # the member gives another username (a new id), and the leader sees why.
                log.info("team_repos.account_gone", github_user_id=github_user_id)
                status = CollaboratorStatus.ACCOUNT_GONE
                error = (
                    "That GitHub account no longer exists. They need to add their current "
                    "GitHub username in their intake."
                )
            else:
                result = await self.github.invite_collaborator(repo_name, login, permission="push")
                invitation_id = result.invitation_id
                if result.status == "already_collaborator":
                    status = CollaboratorStatus.ACCEPTED
        except CollaboratorLimitError:
            status = CollaboratorStatus.FAILED
            error = (
                "GitHub limits how many people can be invited to one repository in a day. "
                "Try Resend tomorrow, or ask your event manager."
            )
        except (GitHubUnavailableError, PermissionMissingError):
            raise
        except GitHubError as exc:
            status, error = CollaboratorStatus.FAILED, f"GitHub refused the invitation ({exc})."
        async with database.session() as s:
            current = (
                await s.scalars(
                    select(TeamRepoCollaborator).where(
                        TeamRepoCollaborator.repository_id == repo_id,
                        TeamRepoCollaborator.github_user_id == github_user_id,
                    )
                )
            ).one_or_none()
            if current is None:
                current = TeamRepoCollaborator(
                    repository_id=repo_id,
                    github_user_id=github_user_id,
                    auto_invite=True,
                    resend_count=0,
                )
                s.add(current)
            current.user_id = user_id
            current.github_login = login or current.github_login or "unknown"
            current.status = status.value
            current.invitation_id = invitation_id
            current.invited_at = now
            current.last_error = error
            if status is CollaboratorStatus.ACCEPTED:
                current.accepted_at = current.accepted_at or now
                current.accepted_login = current.accepted_login or login
            repo = await s.get(TeamRepository, repo_id)
            assert repo is not None  # noqa: S101
            await audit.record(
                s,
                actor=ACTOR,
                action={
                    CollaboratorStatus.FAILED: "team_repository.invite_failed",
                    CollaboratorStatus.ACCOUNT_GONE: "team_repository.account_gone",
                }.get(status, "team_repository.member_invited"),
                target_type="user",
                target_id=user_id,
                event_id=repo.event_id,
                team_id=repo.team_id,
                details={"github_user_id": github_user_id, "status": status.value},
            )
            await s.commit()
        if status is CollaboratorStatus.ACCOUNT_GONE:
            report.not_invited += 1
        elif status is CollaboratorStatus.FAILED:
            report.failed += 1
        else:
            report.invited += 1

    async def _take_away(
        self,
        database: Database,
        repo_id: uuid.UUID,
        repo_name: str,
        row: TeamRepoCollaborator,
        *,
        reason: str,
    ) -> bool:
        """Remove the access (or the open invitation) of an account that is no longer a
        member's, then forget it. ``reason`` goes into the audit (``removal_reason``). True
        when done. If GitHub refuses (403, 422...), the row
        becomes ``removal_failed`` and is tried again later with backoff; if GitHub can't be
        reached, ``GitHubUnavailableError`` goes up for the whole sync to retry."""
        async with database.session() as s:
            current = await s.get(TeamRepoCollaborator, row.id, populate_existing=True)
            if current is not None and current.status != CollaboratorStatus.REMOVING.value:
                current.status = CollaboratorStatus.REMOVING.value  # the webhook knows it's us
                await s.commit()
        try:
            if row.status != CollaboratorStatus.ACCOUNT_GONE.value:
                await self._remove_on_github(repo_name, row)
        except GitHubUnavailableError:
            raise
        except GitHubError as exc:
            await self._removal_failed(database, row, exc)
            return False
        async with database.session() as s:
            current = await s.get(TeamRepoCollaborator, row.id)
            repo = await s.get(TeamRepository, repo_id)
            if current is not None:
                await s.delete(current)
            if repo is not None and repo.wired_at is not None:
                # They could have read PC_KUBECONFIG: replace it (F-03). For a team withdrawn
                # or rejected before its event, the rotation finds the namespace going away
                # with the environment and only clears the request.
                repo.deploy_rotation_requested_at = self.clock()
            if repo is not None:
                await audit.record(
                    s,
                    actor=ACTOR,
                    action="team_repository.member_removed",
                    target_type="user",
                    target_id=row.user_id,
                    event_id=repo.event_id,
                    team_id=repo.team_id,
                    details={
                        "github_user_id": row.github_user_id,
                        "was": row.status,
                        "reason": reason,
                    },
                )
            await s.commit()
        log.info("team_repos.access_removed", github_user_id=row.github_user_id, reason=reason)
        return True

    async def _remove_on_github(self, repo_name: str, row: TeamRepoCollaborator) -> None:
        if row.invitation_id is not None:
            await self.github.cancel_invitation(repo_name, row.invitation_id)
        login = await self._current_login(row.github_user_id)
        if login is not None:
            await self.github.remove_collaborator(repo_name, login)
            # An invitation we never recorded (sent by hand): withdraw that too.
            for inv in await self.github.list_invitations(repo_name):
                if inv.invitee_id == row.github_user_id:
                    await self.github.cancel_invitation(repo_name, inv.id)

    async def _removal_failed(
        self, database: Database, row: TeamRepoCollaborator, exc: GitHubError
    ) -> None:
        now = self.clock()
        async with database.session() as s:
            current = await s.get(TeamRepoCollaborator, row.id, populate_existing=True)
            if current is None:
                return
            current.attempts += 1
            delay = min(REMOVAL_BACKOFF_MAX, REMOVAL_BACKOFF_BASE * 2 ** (current.attempts - 1))
            current.status = CollaboratorStatus.REMOVAL_FAILED.value
            current.retry_at = now + delay
            current.last_error = f"GitHub refused to remove their access ({exc}). Trying again."
            repo = await s.get(TeamRepository, current.repository_id)
            if repo is not None:
                await audit.record(
                    s,
                    actor=ACTOR,
                    action="team_repository.removal_failed",
                    target_type="user",
                    target_id=current.user_id,
                    event_id=repo.event_id,
                    team_id=repo.team_id,
                    details={
                        "github_user_id": current.github_user_id,
                        "status": exc.status,
                        "attempts": current.attempts,
                    },
                )
            await s.commit()
        log.warning(
            "team_repos.removal_failed", github_user_id=row.github_user_id, status=exc.status
        )

    async def _note_sync(
        self, database: Database, repo_id: uuid.UUID, started: datetime, error: str | None
    ) -> None:
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            if repo is None:
                return
            repo.last_error = error
            if error is None:
                repo.synced_at = self.clock()
                # A request made while this ran is kept for the next run.
                if repo.sync_requested_at is not None and repo.sync_requested_at <= started:
                    repo.sync_requested_at = None
            await s.commit()

    # --- invitation status fallback (GIT-05) ---------------------------------------------

    async def poll(self, database: Database, team_id: uuid.UUID) -> None:
        async with database.session() as s:
            repo = await repository_of(s, team_id)
            if repo is None or repo.github_id is None:
                return
            rows = [r for r in await collaborators_of(s, repo.id) if r.status in OPEN]
            repo_id, name = repo.id, repo.name
        if not rows:
            return
        invitations = {i.invitee_id: i for i in await self.github.list_invitations(name)}
        now = self.clock()
        updates: dict[uuid.UUID, dict[str, Any]] = {}
        for row in rows:
            inv = invitations.get(row.github_user_id)
            if inv is not None:
                status = CollaboratorStatus.EXPIRED if inv.expired else CollaboratorStatus.PENDING
                updates[row.id] = {"status": status.value, "invitation_id": inv.id}
                continue
            login = await self._current_login(row.github_user_id)
            if login is not None and await self.github.is_collaborator(name, login):
                updates[row.id] = {
                    "status": CollaboratorStatus.ACCEPTED.value,
                    "accepted_at": now,
                    "accepted_login": login,
                    "github_login": login,
                    "invitation_id": None,
                    "last_error": None,
                }
            else:
                updates[row.id] = {
                    "status": CollaboratorStatus.FAILED.value,
                    "invitation_id": None,
                    "auto_invite": False,
                    "last_error": "The invitation was declined or withdrawn on GitHub.",
                }
        async with database.session() as s:
            for row_id, values in updates.items():
                current = await s.get(TeamRepoCollaborator, row_id, populate_existing=True)
                if current is None or current.status not in OPEN:
                    continue  # a webhook or a resend got there first
                for key, value in values.items():
                    setattr(current, key, value)
            repo = await s.get(TeamRepository, repo_id)
            if repo is not None:
                repo.polled_at = now
            await s.commit()

    # --- teardown ------------------------------------------------------------------------

    async def remove_all(self, database: Database, team_id: uuid.UUID) -> None:
        async with database.session() as s:
            repo = await repository_of(s, team_id)
            if repo is None:
                return
            rows = await collaborators_of(s, repo.id) if repo.github_id is not None else []
            repo_id, name = repo.id, repo.name
        try:
            for row in rows:
                if not await self._take_away(database, repo_id, name, row, reason=REASON_TEAM_GONE):
                    raise ReconcileError(
                        "GitHub refused to remove someone's access to the team's repository. "
                        "Trying again."
                    )
        except GitHubError as exc:
            raise github_failure("remove the team's access to the repository", exc) from None
        async with database.session() as s:
            repo = await s.get(TeamRepository, repo_id, populate_existing=True)
            if repo is not None:
                # The namespace and its deploy identity go with the environment: forget the
                # wiring, so a re-approved team's next creation wires its new namespace.
                repo.wired_at = None
                repo.deploy_token_expires_at = None
                repo.pull_secret_expires_at = None
                repo.deploy_rotation_requested_at = None
                await s.commit()


REASON_LEFT = "left_team"
"""The person isn't on the team any more (left or removed)."""
REASON_ACCOUNT_CHANGED = "account_changed"
"""Still a member, but their verified GitHub account is now another one (or none)."""
REASON_TEAM_GONE = "team_not_approved"
"""The team was withdrawn or rejected."""


def removal_reason(
    row: TeamRepoCollaborator, members: dict[uuid.UUID, MemberAccount], *, approved: bool
) -> str:
    """Why an account loses its access, for the audit log.

    * the team isn't approved: ``team_not_approved``;
    * the person isn't on the team: ``left_team``;
    * the person left and joined again before the job ran (the account was invited for their
      earlier membership; the new one starts with an empty intake): ``left_team``;
    * the person is on the team, in the membership the account was invited for, with another
      verified account or none: ``account_changed``.

    (Someone who came back and verified the same account again is wanted, so never removed.)"""
    if not approved:
        return REASON_TEAM_GONE
    member = members.get(row.user_id) if row.user_id is not None else None
    if member is None:
        return REASON_LEFT
    invited = row.invited_at or row.created_at
    if member.joined_at is not None and invited is not None and member.joined_at > invited:
        return REASON_LEFT
    return REASON_ACCOUNT_CHANGED


# --- the periodic jobs' choice of teams ----------------------------------------------------


async def teams_to_sync(database: Database) -> list[uuid.UUID]:
    """Teams whose repository access may not match the team: a sync was asked for (someone
    left, joined or changed), or an account isn't a member's any more (unless its failed
    removal is waiting for its next try), or, while the environment is Ready or Active, a
    verified member has no invitation yet (a username verified later, GIT-02). Removals are
    looked for in every repository GitHub has, whatever its environment's state."""
    now = utcnow()
    async with database.session() as s:
        rows = (
            await s.execute(
                select(TeamRepository, TeamEnvironment.state, Team.status)
                .join(Team, Team.id == TeamRepository.team_id)
                .outerjoin(TeamEnvironment, TeamEnvironment.team_id == TeamRepository.team_id)
                .where(TeamRepository.github_id.is_not(None))
            )
        ).all()
        due: list[uuid.UUID] = []
        for repo, state, team_status in rows:
            live = state in LIVE_STATES
            collaborators = await collaborators_of(s, repo.id)
            if repo.sync_requested_at is not None and (live or collaborators):
                due.append(repo.team_id)
                continue
            if repo.deploy_rotation_requested_at is not None and repo.wired_at is not None:
                # F-03: the deploy credential is to be replaced (a failed removal doesn't hold
                # it up; see ``rotate_deploy_credential``).
                due.append(repo.team_id)
                continue
            if team_status == TeamStatus.APPROVED.value:
                members = await member_accounts(s, repo.team_id)
                wanted = {m.github_user_id for m in members if m.invitable}
            else:
                wanted = set()
            have = {r.github_user_id for r in collaborators}
            waiting = {r.github_user_id for r in collaborators if _waiting_to_retry(r, now)}
            removing = any(r.status == CollaboratorStatus.REMOVING.value for r in collaborators)
            if (live and wanted - have) or have - wanted - waiting or removing:
                due.append(repo.team_id)
    return due


async def teams_to_renew(database: Database, worker: RepositoryWorker) -> list[uuid.UUID]:
    """Teams whose deploy token or pull Secret is due for renewal (``renewal_due``)."""
    now = worker.clock()
    async with database.session() as s:
        rows = (
            await s.execute(
                select(TeamRepository, Event.ends_at)
                .join(TeamEnvironment, TeamEnvironment.team_id == TeamRepository.team_id)
                .join(Event, Event.id == TeamEnvironment.event_id)
                .where(TeamRepository.github_id.is_not(None))
                .where(TeamRepository.wired_at.is_not(None))
                .where(TeamEnvironment.state.in_(LIVE_STATES))
            )
        ).all()
    return [repo.team_id for repo, ends_at in rows if any(worker.renewal_due(repo, ends_at, now))]


def _waiting_to_retry(row: TeamRepoCollaborator, now: datetime) -> bool:
    return (
        row.status == CollaboratorStatus.REMOVAL_FAILED.value
        and row.retry_at is not None
        and row.retry_at > now
    )


async def teams_to_poll(database: Database) -> list[uuid.UUID]:
    """Teams with a live repository and open invitations."""
    async with database.session() as s:
        return list(
            (
                await s.scalars(
                    select(TeamRepository.team_id)
                    .join(TeamEnvironment, TeamEnvironment.team_id == TeamRepository.team_id)
                    .join(
                        TeamRepoCollaborator,
                        TeamRepoCollaborator.repository_id == TeamRepository.id,
                    )
                    .where(TeamEnvironment.state.in_(LIVE_STATES))
                    .where(TeamRepoCollaborator.status.in_(OPEN))
                    .distinct()
                )
            ).all()
        )


async def for_each_team(
    teams: Sequence[uuid.UUID],
    lock: TeamLock,
    work: Callable[[uuid.UUID], Awaitable[Any]],
    *,
    job: str,
) -> list[uuid.UUID]:
    """Run ``work`` for each team under its lock; a busy or failing team never stops the
    others (PROV-04). Returns the teams done."""
    done = []
    for team_id in teams:
        try:
            async with lock(team_id) as got:
                if not got:
                    continue
                await work(team_id)
                done.append(team_id)
        except Exception as exc:  # one team never takes the job down
            log.warning(f"{job}.team_failed", team_id=str(team_id), error=type(exc).__name__)
    return done


__all__ = [
    "DEPLOY_BRANCH",
    "DEPLOY_ENVIRONMENT",
    "DEPLOY_SERVICE_ACCOUNT",
    "ENVIRONMENT_VARIABLE",
    "SECRET_KUBECONFIG",
    "VARIABLES",
    "RepositoryWorker",
    "SyncReport",
    "app_host",
    "deploy_variables",
    "for_each_team",
    "teams_to_poll",
    "teams_to_renew",
    "teams_to_sync",
]
