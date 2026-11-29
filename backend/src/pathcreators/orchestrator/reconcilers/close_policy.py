"""The close policy's steps (E13.S2, D-10): repository, app and database after the event.

The engine that plans, runs, retries and audits them is ``framework/close.py``; these are the
actions, each idempotent (it may run again after any failure):

* ``repo_archive``: the repository becomes read-only (archived) in the org. Nothing to do
  without a repository, or once PathCreators moved it to the leader; a repository that left
  the org any other way fails as ``repo_missing``. If the event is reopened, ``reopen``
  un-archives what the close archived, and the next close archives it again.
* ``repo_transfer``: the leader asked (to their own verified GitHub account), every member was
  emailed, and nobody cancelled within ``team_close_transfer_notice_hours``. Un-archive, ask
  GitHub to move it (by account id: logins change), record GitHub's acceptance at once, then
  check until the repository has left the org. Any failure before GitHub accepted re-archives
  it; a transfer not finished within ``team_close_transfer_accept_hours`` (GitHub's requests
  expire after a day) is given up and the repository archived again.
* ``repo_offer_end``: the offer is over; a repository still in the org stays there, archived.
  Waits for a transfer under way (its notice included).
* ``database_dump``: ``pg_dump`` of the team database, checked with ``pg_restore --list``,
  encrypted and kept in the private dump store; run again once the app is gone, so the copy
  has the last data. A database still being set up or repaired is never skipped: the step
  retries, then fails visibly.
* ``app_remove``: the team's route and namespace go (everything in it: workloads, services,
  volumes, secrets), through the parts' own teardown. Nothing billable stays.
* ``database_drop``: only with a stored copy that opens and passes ``pg_restore --list``;
  then the database and its role go, and the copy with them. Without one, the database is
  kept and the step fails until a person fixes the copy.

GitHub calls use one client per worker process, as the repository part does.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import update

from pathcreators.db.session import Database
from pathcreators.integrations.github import (
    GitHubClient,
    GitHubError,
    GitHubSettings,
    GitHubUnavailableError,
    PermissionMissingError,
    RepoRef,
    RepoTransferRefusedError,
    build_github_client,
)
from pathcreators.integrations.teams_database import TeamsDatabaseAdmin, TeamsDatabaseSettings
from pathcreators.orchestrator.framework.close import (
    CloseContext,
    CloseOutcome,
    register_close_step,
)
from pathcreators.orchestrator.framework.reconciler import ReconcileError
from pathcreators.orchestrator.state.machine import PartState
from pathcreators.orchestrator.state.models import CloseStep, CloseStepState, TeamClose
from pathcreators.security.credentials.crypto import MasterKeyError
from pathcreators.settings import Settings, get_settings
from pathcreators.team_close.crypto import DumpCryptoError, DumpKeys
from pathcreators.team_close.pgdump import (
    DumpError,
    DumpTooLargeError,
    allow_admin_as,
    check_restorable,
    dump_database,
    measure,
)
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import (
    DumpStore,
    DumpStoreError,
    dump_store,
    open_to_file,
    seal_into,
    staging_file,
)
from pathcreators.team_repos.models import TeamRepository
from pathcreators.team_repos.queries import repository_of

log = structlog.get_logger(__name__)

ACTIVE = frozenset(
    {
        CloseStepState.PENDING,
        CloseStepState.IN_PROGRESS,
        CloseStepState.RETRYING,
        CloseStepState.WAITING,
    }
)
NOT_SET_UP = (
    "The GitHub App isn't set up on this server, so the repository can't be changed. A "
    "FaithTech admin needs to finish the GitHub go-live steps."
)
REPO_MISSING = "repo_missing"
MISSING_MESSAGE = (
    "The repository isn't in FaithTech's GitHub any more, and PathCreators didn't move it. "
    "An org owner needs to check what happened to it."
)

Dumper = Callable[..., Awaitable[Any]]
Verifier = Callable[[Path], Awaitable[None]]


def github_failure(action: str, exc: GitHubError) -> ReconcileError:
    if isinstance(exc, PermissionMissingError):
        return ReconcileError(
            f"The GitHub App isn't allowed to {action}: it needs the Administration (read and "
            "write) permission on the org's repositories.",
            retryable=False,
        )
    if isinstance(exc, GitHubUnavailableError):
        return ReconcileError(f"GitHub couldn't be reached to {action}. Trying again shortly.")
    return ReconcileError(f"GitHub refused to {action} ({exc}).")


def missing() -> ReconcileError:
    return ReconcileError(MISSING_MESSAGE, retryable=False, reason=REPO_MISSING)


class _GitHub:
    """The process's GitHub client and org, made on first use (tests pass their own)."""

    _shared: tuple[GitHubClient, str] | None = None

    def __init__(self, client: GitHubClient | None = None, org: str | None = None) -> None:
        self._client = client
        self._org = org

    def get(self) -> tuple[GitHubClient, str]:
        if self._client is not None:
            return self._client, self._org or str(getattr(self._client, "org", ""))
        if _GitHub._shared is None:
            settings = get_settings(GitHubSettings)
            client = build_github_client(settings, get_settings(Settings).environment)
            org = settings.github_org or str(getattr(client, "org", "faithtech-local"))
            _GitHub._shared = (client, org)
        return _GitHub._shared

    def configured(self) -> tuple[GitHubClient, str]:
        client, org = self.get()
        if client.mode == "unconfigured":
            raise ReconcileError(NOT_SET_UP, retryable=False)
        return client, org


async def _repository(database: Database, ctx: CloseContext) -> TeamRepository | None:
    async with database.session() as s:
        return await repository_of(s, ctx.close.team_id)


def _repo_snapshot(ctx: CloseContext, row: TeamRepository | None) -> dict[str, object]:
    if ctx.close.repo_github_id is not None or row is None or row.github_id is None:
        return {}
    return {
        "repo_github_id": row.github_id,
        "repo_full_name": row.full_name,
        "repo_html_url": row.html_url,
    }


def _in_org(repo: RepoRef | None, org: str) -> bool:
    return repo is not None and repo.owner.lower() == org.lower()


async def _find(client: GitHubClient, repo_id: int) -> RepoRef | None:
    try:
        return await client.get_repo_by_id(repo_id)
    except GitHubError as exc:
        raise github_failure("find the repository", exc) from None


async def _archive(client: GitHubClient, repo: RepoRef) -> bool:
    """Archive ``repo`` unless it is already; True if this call archived it."""
    if repo.archived:
        return False
    try:
        await client.set_archived(repo.name, True)
    except GitHubError as exc:
        raise github_failure("make the repository read-only", exc) from None
    return True


class RepoArchive:
    step = CloseStep.REPO_ARCHIVE.value
    title = "Make the repository read-only"

    def __init__(self, github: _GitHub | None = None) -> None:
        self.github = github or _GitHub()

    async def run(self, ctx: CloseContext) -> CloseOutcome:
        repo_id = ctx.close.repo_github_id
        updates: dict[str, object] = {}
        if repo_id is None:
            row = await _repository(ctx.database, ctx)
            updates = _repo_snapshot(ctx, row)
            repo_id = row.github_id if row is not None else None
        if repo_id is None:
            return CloseOutcome("skipped", {"reason": "no_repository"}, updates)
        if ctx.close.transferred_at is not None:
            return CloseOutcome("skipped", {"reason": "transferred"}, updates)
        client, org = self.github.configured()
        repo = await _find(client, int(repo_id))
        if repo is None or not _in_org(repo, org):
            raise missing()
        archived = await _archive(client, repo)
        if archived:
            updates["repo_archived_by_close"] = True
        return CloseOutcome(
            "succeeded",
            {"repository": repo.full_name, "archived": True, "changed": archived},
            updates,
        )

    async def reopen(self, ctx: CloseContext) -> None:
        """The event was reopened: un-archive what the close archived."""
        if ctx.close.repo_github_id is None:
            return
        client, org = self.github.configured()
        repo = await _find(client, int(ctx.close.repo_github_id))
        if repo is None or not _in_org(repo, org) or not repo.archived:
            return
        try:
            await client.set_archived(repo.name, False)
        except GitHubError as exc:
            raise github_failure("give the repository back for the extension", exc) from None


async def _mark_asked(database: Database, close_id: Any, now: datetime) -> None:
    """GitHub accepted the transfer request: written at once, in its own transaction."""
    async with database.session() as s:
        await s.execute(
            update(TeamClose).where(TeamClose.id == close_id).values(transfer_asked_at=now)
        )
        await s.commit()


class RepoTransfer:
    step = CloseStep.REPO_TRANSFER.value
    title = "Move the repository to the leader"

    def __init__(
        self, github: _GitHub | None = None, settings: TeamCloseSettings | None = None
    ) -> None:
        self.github = github or _GitHub()
        self._settings = settings

    @property
    def settings(self) -> TeamCloseSettings:
        return self._settings or get_settings(TeamCloseSettings)

    def _moved(self, ctx: CloseContext, login: str) -> CloseOutcome:
        url = None
        base = ctx.close.repo_html_url
        name = (ctx.close.repo_full_name or "").split("/", 1)[-1]
        if base and name:
            url = f"{base.rsplit('/', 2)[0]}/{login}/{name}"
        return CloseOutcome(
            "succeeded",
            {"to": login, "url": url},
            {
                "transferred_at": ctx.now,
                "transferred_url": url,
                "transfer_to_login": login,
                "repo_archived_by_close": False,
            },
        )

    async def run(self, ctx: CloseContext) -> CloseOutcome:
        if ctx.close.transferred_at is not None:
            return CloseOutcome("succeeded", {"reason": "already_moved"})
        if ctx.steps.get(CloseStep.REPO_ARCHIVE.value) in ACTIVE:
            return CloseOutcome("waiting", {"waiting_for": "repo_archive"}, recheck_after=30)
        repo_id, account = ctx.close.repo_github_id, ctx.close.transfer_to_github_id
        if repo_id is None or account is None:
            return CloseOutcome("skipped", {"reason": "no_repository"})
        client, org = self.github.configured()
        try:
            person = await client.get_user_by_id(int(account))
        except GitHubError as exc:
            raise github_failure("check the leader's account", exc) from None
        repo = await _find(client, int(repo_id))
        asked = ctx.close.transfer_asked_at
        if person is None:
            if repo is not None and _in_org(repo, org):
                await _archive(client, repo)
            raise ReconcileError(
                "The leader's GitHub account doesn't exist any more. They can give another "
                "username in the team's intake, then ask again.",
                retryable=False,
            )
        login = person.login
        if repo is None or repo.owner.lower() == login.lower():
            if asked is not None:
                # GitHub accepted our request for this account, and the repository has left
                # the org (the App only sees the org's repositories): that is the transfer.
                return self._moved(ctx, login)
            raise missing()
        if not _in_org(repo, org):
            raise missing()
        if asked is not None:
            limit = timedelta(hours=self.settings.team_close_transfer_accept_hours)
            if ctx.now - asked < limit:
                return CloseOutcome(
                    "waiting", recheck_after=self.settings.team_close_transfer_check_seconds
                )
            await _archive(client, repo)
            return CloseOutcome(
                "skipped", {"reason": "not_accepted", "to": login}, {"transfer_asked_at": None}
            )
        try:
            if repo.archived:
                await client.set_archived(repo.name, False)
            await client.transfer_repo(repo.name, login)
        except BaseException as exc:
            # Anything short of GitHub accepting leaves the repository read-only again.
            await self._rearchive(client, repo.name)
            if isinstance(exc, RepoTransferRefusedError):
                raise ReconcileError(
                    f"GitHub wouldn't move the repository to {login} ({exc}). If that account "
                    "already has a repository with this name, rename or delete it, then ask "
                    "again.",
                    retryable=False,
                ) from None
            if isinstance(exc, GitHubError):
                raise github_failure("move the repository", exc) from None
            raise
        await _mark_asked(ctx.database, ctx.close.close_id, ctx.now)
        try:
            after = await client.get_repo_by_id(int(repo_id))
        except GitHubError:
            after = repo  # look again on the next check
        if after is None or after.owner.lower() == login.lower():
            return self._moved(ctx, login)
        return CloseOutcome(
            "waiting",
            {"to": login},
            {"transfer_to_login": login, "transfer_asked_at": ctx.now},
            recheck_after=self.settings.team_close_transfer_check_seconds,
        )

    async def on_give_up(self, ctx: CloseContext) -> None:
        """The step stopped trying (retries ran out) while a transfer may be outstanding:
        the repository mustn't stay writable."""
        if ctx.close.transferred_at is not None or ctx.close.repo_github_id is None:
            return
        client, org = self.github.configured()
        repo = await _find(client, int(ctx.close.repo_github_id))
        if repo is not None and _in_org(repo, org):
            await _archive(client, repo)

    async def _rearchive(self, client: GitHubClient, name: str) -> None:
        try:
            await client.set_archived(name, True)
        except GitHubError as exc:
            # The step fails and is retried; each attempt archives it again first.
            log.warning("team_close.rearchive_failed", error=type(exc).__name__)


class RepoOfferEnd:
    step = CloseStep.REPO_OFFER_END.value
    title = "End the transfer offer"

    def __init__(self, github: _GitHub | None = None) -> None:
        self.github = github or _GitHub()

    async def run(self, ctx: CloseContext) -> CloseOutcome:
        if ctx.close.transferred_at is not None:
            return CloseOutcome("skipped", {"reason": "transferred"})
        if ctx.steps.get(CloseStep.REPO_TRANSFER.value) in ACTIVE:
            return CloseOutcome("waiting", {"waiting_for": "repo_transfer"}, recheck_after=600)
        if ctx.close.repo_github_id is None:
            return CloseOutcome("skipped", {"reason": "no_repository"})
        client, org = self.github.configured()
        repo = await _find(client, int(ctx.close.repo_github_id))
        if repo is None or not _in_org(repo, org):
            moved = await _moved_to_leader(client, ctx)
            if moved is None:
                raise missing()
            return moved
        await _archive(client, repo)
        return CloseOutcome("succeeded", {"kept": "archived_in_org"})


async def _moved_to_leader(client: GitHubClient, ctx: CloseContext) -> CloseOutcome | None:
    """The repository left the org after GitHub accepted our transfer request for the leader's
    account (the transfer step gave up before it saw the move): find it there and report the
    transfer. None if we never asked GitHub."""
    login = ctx.close.transfer_to_login
    name = (ctx.close.repo_full_name or "").split("/", 1)[-1]
    if ctx.close.transfer_asked_at is None or not login or not name:
        return None
    try:
        found = await client.get_repo_at(login, name)
    except GitHubError:
        found = None  # a private repository isn't visible to the App: GitHub's 202 stands
    url = found.html_url if found is not None and found.id == ctx.close.repo_github_id else None
    if url is None and ctx.close.repo_html_url:
        url = f"{ctx.close.repo_html_url.rsplit('/', 2)[0]}/{login}/{name}"
    return CloseOutcome(
        "skipped",
        {"reason": "transferred", "confirmed": found is not None},
        {
            "transferred_at": ctx.now,
            "transferred_url": url,
            "repo_archived_by_close": False,
        },
    )


def _keys(keys: DumpKeys | None) -> DumpKeys:
    if keys is not None:
        return keys
    try:
        return DumpKeys.from_settings()
    except MasterKeyError as exc:
        raise ReconcileError(str(exc), retryable=False) from None


def _store(store: DumpStore | None, settings: TeamCloseSettings) -> DumpStore:
    if store is not None:
        return store
    try:
        return dump_store(settings)
    except DumpStoreError as exc:
        raise ReconcileError(str(exc), retryable=False) from None


class DatabaseDump:
    step = CloseStep.DATABASE_DUMP.value
    title = "Copy the database"

    def __init__(
        self,
        store: DumpStore | None = None,
        settings: TeamCloseSettings | None = None,
        database_settings: TeamsDatabaseSettings | None = None,
        *,
        keys: DumpKeys | None = None,
        dumper: Dumper | None = None,
        verifier: Verifier | None = None,
    ) -> None:
        self._store = store
        self._settings = settings
        self._database_settings = database_settings
        self._keys = keys
        self._dumper = dumper
        self._verifier = verifier

    @property
    def settings(self) -> TeamCloseSettings:
        return self._settings or get_settings(TeamCloseSettings)

    def _too_large(self) -> ReconcileError:
        limit = self.settings.team_close_dump_max_mb
        return ReconcileError(
            f"The database copy is over the {limit} MB limit (team_close_dump_max_mb), so "
            "copying was stopped. The database is kept until the limit is raised or the data "
            "cleaned up.",
            retryable=False,
            reason="too_large",
        )

    async def _dump(self, name: str, target: Path) -> None:
        if self._dumper is not None:
            await self._dumper(name=name, target=target)
            return
        db_settings = self._database_settings or get_settings(TeamsDatabaseSettings)
        url = db_settings.teams_database_admin_url
        if url is None:
            raise ReconcileError(
                "The teams database admin connection is not set up"
                " (secret teams_database_admin_url).",
                retryable=False,
            )
        try:
            await allow_admin_as(TeamsDatabaseAdmin(url.get_secret_value()), name)
            await dump_database(
                admin_url=url.get_secret_value(),
                database=name,
                role=name,
                target=target,
                pg_dump=self.settings.team_close_pg_dump_path,
                limit_seconds=self.settings.team_close_dump_timeout_seconds,
                max_bytes=self.settings.team_close_dump_max_mb * 1024 * 1024,
            )
        except DumpTooLargeError:
            raise self._too_large() from None
        except DumpError as exc:
            raise ReconcileError(str(exc)) from None
        except (OSError, TimeoutError) as exc:
            raise ReconcileError(
                f"Could not reach the teams database server to copy it ({type(exc).__name__})."
            ) from None
        except Exception as exc:  # asyncpg errors carry server text: name only
            raise ReconcileError(
                f"The teams database server refused the copy ({type(exc).__name__})."
            ) from None

    async def run(self, ctx: CloseContext) -> CloseOutcome:
        if ctx.spec is None:
            return CloseOutcome("skipped", {"reason": "no_environment"})
        part = ctx.parts.get("database")
        if part is None:
            return CloseOutcome("skipped", {"reason": "no_database"})
        if part is not PartState.SUCCEEDED:
            # Being set up or repaired (a re-provision, a retry): never skip a database that
            # exists. Retried, then failed visibly; the drop waits for a copy either way.
            raise ReconcileError(
                "The team's database is still being set up or repaired, so it can't be copied "
                "yet. Trying again shortly."
            )
        settings = self.settings
        store = _store(self._store, settings)
        keys = _keys(self._keys)
        verify = self._verifier or (
            lambda path: check_restorable(path, pg_restore=settings.team_close_pg_restore_path)
        )
        await asyncio.to_thread(store.clean_staging)  # plaintext a dead worker left behind
        plain = staging_file(store)
        try:
            await self._dump(ctx.spec.database_name, plain)
            size = plain.stat().st_size
            if size > settings.team_close_dump_max_mb * 1024 * 1024:
                raise self._too_large()
            try:
                await verify(plain)
            except DumpError as exc:
                raise ReconcileError(str(exc)) from None
            sha = (await asyncio.to_thread(measure, plain)).sha256
            key = (
                f"{ctx.close.event_id}/{ctx.close.team_id}/"
                f"{ctx.now.strftime('%Y%m%dT%H%M%S%fZ')}.dump"
            )
            await seal_into(store, keys, key, plain)
        finally:
            plain.unlink(missing_ok=True)
        previous = ctx.close.dump_key
        if previous and previous != key:
            await store.delete(previous)
        return CloseOutcome(
            "succeeded",
            {"bytes": size, "refreshed": previous is not None, "verified": True},
            {
                "dump_key": key,
                "dump_bytes": size,
                "dump_sha256": sha,
                "dumped_at": ctx.now,
                "dump_verified_at": ctx.now,
            },
        )


class AppRemove:
    step = CloseStep.APP_REMOVE.value
    title = "Remove the app"

    async def run(self, ctx: CloseContext) -> CloseOutcome:
        if ctx.spec is None or ctx.teardown is None:
            return CloseOutcome("skipped", {"reason": "no_environment"})
        removed = [part for part in ("web_address", "namespace") if await ctx.teardown(part)]
        if not removed:
            return CloseOutcome("skipped", {"reason": "nothing_to_remove"})
        again = (CloseStep.DATABASE_DUMP.value,) if "database" in ctx.parts else ()
        return CloseOutcome(
            "succeeded", {"removed": removed, "namespace": ctx.spec.namespace}, requeue=again
        )


class DatabaseDrop:
    step = CloseStep.DATABASE_DROP.value
    title = "Delete the database"

    def __init__(
        self,
        store: DumpStore | None = None,
        *,
        keys: DumpKeys | None = None,
        verifier: Verifier | None = None,
        settings: TeamCloseSettings | None = None,
    ) -> None:
        self._store = store
        self._keys = keys
        self._verifier = verifier
        self._settings = settings

    async def _check_copy(self, store: DumpStore, key: str) -> None:
        """The stored copy opens (its key, its integrity) and ``pg_restore --list`` reads it."""
        settings = self._settings or get_settings(TeamCloseSettings)
        keys = _keys(self._keys)
        verify = self._verifier or (
            lambda path: check_restorable(path, pg_restore=settings.team_close_pg_restore_path)
        )
        plain = staging_file(store)
        try:
            await open_to_file(store, keys, key, plain)
            await verify(plain)
        except (DumpCryptoError, DumpError, OSError) as exc:
            raise ReconcileError(
                f"The stored database copy doesn't read back ({exc}), so the database is kept. "
                "Retry 'Copy the database' from the close report, then this step.",
                retryable=False,
                reason="copy_unverified",
            ) from None
        finally:
            plain.unlink(missing_ok=True)

    async def clean_staging(self) -> int:
        """Plaintext a copy left behind (a worker that died mid-copy): the runner's sweep."""
        settings = self._settings or get_settings(TeamCloseSettings)
        return await asyncio.to_thread(_store(self._store, settings).clean_staging)

    async def delete_copy(self, key: str) -> None:
        """Delete a stored copy whose team is gone (the runner's clean-up of orphans)."""
        settings = self._settings or get_settings(TeamCloseSettings)
        await _store(self._store, settings).delete(key)

    def _refuse_stale(self, ctx: CloseContext) -> None:
        """The copy that authorises the drop must be the latest one, verified, and taken after
        the app stopped writing (removed), or the drop would lose what the app wrote since."""
        dump = ctx.steps.get(CloseStep.DATABASE_DUMP.value)
        if dump is CloseStepState.FAILED:
            raise ReconcileError(
                "The latest copy of the database failed, so the database is kept (an older "
                "copy doesn't have what was written since). Fix it and retry 'Copy the "
                "database' from the close report, then this step.",
                retryable=False,
                reason="latest_copy_failed",
            )
        app = ctx.steps.get(CloseStep.APP_REMOVE.value)
        if app is None or app is CloseStepState.SKIPPED:
            return  # no app ever wrote to it after the close
        removed_at = ctx.finished.get(CloseStep.APP_REMOVE.value)
        if app is not CloseStepState.SUCCEEDED or removed_at is None:
            raise ReconcileError(
                "The app hasn't been removed yet, so it may still be writing to the database: "
                "it is kept until the app is gone and a last copy is taken.",
                retryable=False,
                reason="app_not_removed",
            )
        copied = ctx.close.dumped_at
        if copied is None or copied < removed_at:
            raise ReconcileError(
                "The only copy of the database is from before the app was removed, so it is "
                "kept. Retry 'Copy the database' from the close report, then this step.",
                retryable=False,
                reason="copy_before_app_removed",
            )

    async def run(self, ctx: CloseContext) -> CloseOutcome:
        dump = ctx.steps.get(CloseStep.DATABASE_DUMP.value)
        if dump in ACTIVE:
            return CloseOutcome("waiting", {"waiting_for": "database_dump"}, recheck_after=300)
        if ctx.steps.get(CloseStep.APP_REMOVE.value) in ACTIVE:
            return CloseOutcome("waiting", {"waiting_for": "app_remove"}, recheck_after=300)
        key = ctx.close.dump_key
        settings = self._settings or get_settings(TeamCloseSettings)
        if "database" in ctx.parts:
            self._refuse_stale(ctx)
            if not key or ctx.close.dump_verified_at is None:
                raise ReconcileError(
                    "There is no verified copy of the database, so it is kept. Retry 'Copy "
                    "the database' from the close report, then this step.",
                    retryable=False,
                    reason="no_copy",
                )
            store = _store(self._store, settings)
            await self._check_copy(store, key)
            dropped = bool(ctx.teardown is not None and await ctx.teardown("database"))
        else:
            dropped = False
        if key:
            await _store(self._store, settings).delete(key)
        if not dropped and not key:
            return CloseOutcome("skipped", {"reason": "no_database"})
        return CloseOutcome(
            "succeeded",
            {"dropped": dropped, "copy_deleted": bool(key)},
            {"dump_key": None, "dump_deleted_at": ctx.now if key else None},
        )


register_close_step(RepoArchive)
register_close_step(RepoTransfer)
register_close_step(RepoOfferEnd)
register_close_step(DatabaseDump)
register_close_step(AppRemove)
register_close_step(DatabaseDrop)
