"""The close policy as people see it (E13.S2, D-10, CLS-02).

* ``overview``: the team page's "After the event" section: what becomes of the repository, app
  and database, and when. Members, the event's managers and admins (anyone else: not found).
* ``request_transfer``: the leader's "Move it to my GitHub account", to their own verified
  GitHub account only (``orchestrator/framework/close_requests.py`` records it). Every member
  is emailed (by the router, after the commit); the worker moves it once the notice period has
  passed. ``cancel_transfer``: any member or the event's managers, during the notice.
* ``create_download_link`` / ``open_download``: a member's download of the database copy,
  through a link that works once, only for them, while they are a member, for
  ``team_close_download_link_minutes``. Only the token's hash is stored; it is claimed
  atomically (a second use is refused); each download is audited. The copy is decrypted as it
  streams.
* ``report`` / ``report_csv``: the close report for the event's managers: every team's outcome
  and failures (CLS-02).
"""

from __future__ import annotations

import csv
import hashlib
import io
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.orchestrator.framework import close_requests
from pathcreators.orchestrator.framework.close import STEP_TITLES, close_of, steps_of
from pathcreators.orchestrator.framework.service import (
    EnvironmentRequestError,
    environment_of,
    event_closed,
    provisioning_lead,
    scheduled_for,
)
from pathcreators.orchestrator.state.machine import EnvState
from pathcreators.orchestrator.state.models import (
    CLOSE_STEP_DONE,
    CloseStep,
    CloseStepState,
    TeamClose,
    TeamCloseDownload,
    TeamCloseStep,
    TeamEnvironment,
)
from pathcreators.orchestrator.state.names import slug
from pathcreators.team_close.crypto import DumpKeys
from pathcreators.team_close.schemas import (
    AppCloseOut,
    AppState,
    CloseReportOut,
    CloseReportRow,
    CloseReportSummary,
    CloseStepOut,
    DatabaseCloseOut,
    DatabaseState,
    DownloadLinkOut,
    RepositoryCloseOut,
    RepoState,
    TeamCloseOut,
)
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import DumpStore, open_chunks
from pathcreators.team_repos.queries import member_accounts, repository_of
from pathcreators.team_repos.service import Access, Requester, TeamRepoError, access

ACTIVE = frozenset(
    {
        CloseStepState.PENDING,
        CloseStepState.IN_PROGRESS,
        CloseStepState.RETRYING,
        CloseStepState.WAITING,
    }
)
DOWNLOAD_PATH = "/api/team-close/downloads/"
PROBLEMS = {
    "not_accepted": "The move wasn't accepted on GitHub in time, so the repository stayed here.",
    "cancelled": "The move was cancelled, so the repository stayed here.",
}


class TeamCloseError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


async def _access(db: AsyncSession, team_id: uuid.UUID, user: Requester) -> Access:
    try:
        return await access(db, team_id, user)
    except TeamRepoError as exc:
        raise TeamCloseError(exc.code, exc.message, exc.status) from None


def _step_out(row: TeamCloseStep) -> CloseStepOut:
    return CloseStepOut(
        step=row.step,
        title=STEP_TITLES.get(row.step, row.step),
        state=CloseStepState(row.state),
        due_at=row.due_at,
        finished_at=row.finished_at,
        attempts=row.attempts,
        next_attempt_at=row.next_attempt_at,
        last_error=row.last_error,
        reason=(row.details or {}).get("reason"),
    )


@dataclass(frozen=True)
class Outcomes:
    repository: RepoState
    app: AppState
    database: DatabaseState
    errors: list[str]


def _state(rows: dict[str, TeamCloseStep], step: CloseStep) -> CloseStepState | None:
    row = rows.get(step.value)
    return CloseStepState(row.state) if row is not None else None


def _reason(rows: dict[str, TeamCloseStep], step: CloseStep) -> str | None:
    row = rows.get(step.value)
    return (row.details or {}).get("reason") if row is not None else None


def outcomes(close: TeamClose | None, rows: dict[str, TeamCloseStep]) -> Outcomes:
    """Each part's outcome from its steps (see ``schemas`` for the words)."""
    if close is None:
        return Outcomes("open", "open", "open", [])
    st = CloseStepState
    failed = st.FAILED
    archive, transfer = _state(rows, CloseStep.REPO_ARCHIVE), _state(rows, CloseStep.REPO_TRANSFER)
    offer = _state(rows, CloseStep.REPO_OFFER_END)
    repo: RepoState
    missing = any(
        (r := rows.get(s.value)) is not None
        and r.state == st.FAILED.value
        and (r.details or {}).get("reason") == "repo_missing"
        for s in (CloseStep.REPO_ARCHIVE, CloseStep.REPO_TRANSFER, CloseStep.REPO_OFFER_END)
    )
    if close.transferred_at is not None:
        repo = "transferred"  # only set once GitHub accepted our request and it left the org
    elif missing:
        repo = "missing"
    elif failed in (archive, transfer, offer):
        repo = "failed"
    elif transfer in ACTIVE:
        repo = "transfer_requested"
    elif archive is st.SKIPPED and _reason(rows, CloseStep.REPO_ARCHIVE) == "no_repository":
        repo = "none"
    elif offer is st.SUCCEEDED:
        repo = "kept"
    elif archive in (st.SUCCEEDED, st.SKIPPED):
        repo = "archived"
    elif archive is None and offer is None:
        repo = "none" if close.repo_github_id is None else "archived"
    else:
        repo = "archiving"

    remove = _state(rows, CloseStep.APP_REMOVE)
    app: AppState
    if remove is None:
        app = "none"
    elif remove is st.SUCCEEDED:
        app = "removed"
    elif remove is st.SKIPPED:
        app = "none"
    elif remove is failed:
        app = "failed"
    else:
        app = "live"

    dump, drop = _state(rows, CloseStep.DATABASE_DUMP), _state(rows, CloseStep.DATABASE_DROP)
    database: DatabaseState
    if drop is st.SUCCEEDED:
        database = "deleted"
    elif failed in (dump, drop):
        database = "failed"
    elif (
        dump is None
        or drop is st.SKIPPED
        or (dump is st.SKIPPED and _reason(rows, CloseStep.DATABASE_DUMP) == "no_database")
    ):
        database = "none"
    elif close.dump_key is not None:
        database = "ready"
    else:
        database = "copying"

    errors = [
        f"{STEP_TITLES.get(r.step, r.step)}: {r.last_error}"
        for step in CloseStep
        if (r := rows.get(step.value)) is not None
        and r.state in (st.FAILED.value, st.RETRYING.value)
        and r.last_error
    ]
    return Outcomes(repo, app, database, errors)


def _due(rows: dict[str, TeamCloseStep], step: CloseStep) -> datetime | None:
    row = rows.get(step.value)
    return row.due_at if row is not None else None


def _done_at(rows: dict[str, TeamCloseStep], step: CloseStep) -> datetime | None:
    row = rows.get(step.value)
    return row.finished_at if row is not None and row.state == CloseStepState.SUCCEEDED else None


def _error(rows: dict[str, TeamCloseStep], *steps: CloseStep) -> str | None:
    for step in steps:
        row = rows.get(step.value)
        if row is not None and row.state == CloseStepState.FAILED.value and row.last_error:
            return row.last_error
    return None


async def _transfer_blocker(
    db: AsyncSession,
    who: Access,
    close: TeamClose | None,
    rows: dict[str, TeamCloseStep],
    now: datetime,
) -> str | None:
    """Why the leader can't ask for the transfer now, or None if they can."""
    if close is None:
        return "This becomes possible once the event has closed."
    offer = rows.get(CloseStep.REPO_OFFER_END.value)
    if close.transferred_at is not None:
        return "The repository is yours already."
    if offer is None or offer.state in CLOSE_STEP_DONE or offer.due_at <= now:
        return "The offer has ended. The repository stays in FaithTech's GitHub, read-only."
    if _state(rows, CloseStep.REPO_TRANSFER) in ACTIVE:
        return "The move is under way."
    repo = await repository_of(db, who.team.id)
    if repo is None or repo.github_id is None:
        return "Your team never created a repository."
    leader = next((m for m in await member_accounts(db, who.team.id) if m.is_leader), None)
    if leader is None or not leader.invitable:
        return (
            "Add your GitHub username in your team's intake first, so we know which account "
            "to move it to."
        )
    return None


async def overview(
    db: AsyncSession,
    team_id: uuid.UUID,
    user: Requester,
    *,
    policy: ClosePolicySettings,
    now: datetime | None = None,
) -> TeamCloseOut:
    now = now or datetime.now(UTC)
    who = await _access(db, team_id, user)
    close = await close_of(db, team_id)
    rows = await steps_of(db, close.id) if close is not None else {}
    env = await environment_of(db, team_id)
    found = outcomes(close, rows)
    blocker = await _transfer_blocker(db, who, close, rows, now) if who.leader else None
    transfer = rows.get(CloseStep.REPO_TRANSFER.value)
    problem = None
    if transfer is not None:
        if transfer.state == CloseStepState.FAILED.value:
            problem = transfer.last_error
        elif (transfer.details or {}).get("reason") in PROBLEMS:
            problem = PROBLEMS[transfer.details["reason"]]
    repo_row = await repository_of(db, team_id)
    has_db_member = who.membership is not None
    notice = _notice_until(close, rows, now)
    return TeamCloseOut(
        team_id=team_id,
        environment_state=EnvState(env.state) if env is not None else None,
        scheduled_for=scheduled_for(env, who.event, provisioning_lead(), now)
        if env is not None
        else None,
        closed=close is not None,
        policy_enabled=policy.close_policy_enabled,
        closes_at=close.closes_at if close else None,
        finished_at=close.finished_at if close else None,
        repository=RepositoryCloseOut(
            state=found.repository,
            full_name=(close.repo_full_name if close else None)
            or (repo_row.full_name if repo_row else None),
            url=(close.repo_html_url if close else None)
            or (repo_row.html_url if repo_row else None),
            transferred_url=close.transferred_url if close else None,
            transfer_to_login=close.transfer_to_login if close else None,
            offer_until=_due(rows, CloseStep.REPO_OFFER_END),
            transfer_notice_until=notice,
            can_cancel_transfer=notice is not None,
            can_request_transfer=who.leader and blocker is None,
            transfer_blocker=blocker,
            last_transfer_problem=problem,
            error=_error(rows, CloseStep.REPO_ARCHIVE, CloseStep.REPO_OFFER_END),
        ),
        app=AppCloseOut(
            state=found.app,
            url=(close.app_url if close else None) or (env.app_url if env else None),
            remove_at=_due(rows, CloseStep.APP_REMOVE),
            removed_at=_done_at(rows, CloseStep.APP_REMOVE),
            error=_error(rows, CloseStep.APP_REMOVE),
        ),
        database=DatabaseCloseOut(
            state=found.database,
            copied_at=close.dumped_at if close and close.dump_key else None,
            bytes=close.dump_bytes if close and close.dump_key else None,
            delete_at=_due(rows, CloseStep.DATABASE_DROP),
            deleted_at=_done_at(rows, CloseStep.DATABASE_DROP),
            can_download=bool(close and close.dump_key) and has_db_member,
            error=_error(rows, CloseStep.DATABASE_DUMP, CloseStep.DATABASE_DROP),
        ),
        steps=[_step_out(rows[s.value]) for s in CloseStep if s.value in rows],
    )


def _notice_until(
    close: TeamClose | None, rows: dict[str, TeamCloseStep], now: datetime
) -> datetime | None:
    """When a requested move starts, while it can still be cancelled; else None."""
    row = rows.get(CloseStep.REPO_TRANSFER.value)
    if (
        close is None
        or row is None
        or row.state != CloseStepState.PENDING.value
        or close.transfer_asked_at is not None
        or close.transfer_notice_until is None
        or close.transfer_notice_until <= now
    ):
        return None
    return close.transfer_notice_until


@dataclass(frozen=True)
class TransferNotice:
    """Who to tell about a requested move, and what (sent by the router after the commit)."""

    team_name: str
    event_name: str
    leader_name: str
    github_login: str
    notice_until: datetime
    timezone: str
    to: list[str]


async def member_addresses(db: AsyncSession, team_id: uuid.UUID) -> list[str]:
    rows = await db.scalars(
        select(User.email)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.team_id == team_id, User.disabled_at.is_(None))
        .order_by(User.email)
    )
    return list(rows.all())


async def request_transfer(
    db: AsyncSession,
    team_id: uuid.UUID,
    user: Requester,
    *,
    settings: TeamCloseSettings,
    now: datetime | None = None,
) -> TransferNotice:
    now = now or datetime.now(UTC)
    who = await _access(db, team_id, user)
    if not who.leader:
        raise TeamCloseError(
            "not_leader", "Only the team leader can move the repository to their account.", 403
        )
    close = await close_of(db, team_id)
    rows = await steps_of(db, close.id) if close is not None else {}
    blocker = await _transfer_blocker(db, who, close, rows, now)
    if blocker is not None:
        raise TeamCloseError("transfer_unavailable", blocker)
    repo = await repository_of(db, team_id)
    leader = next((m for m in await member_accounts(db, team_id) if m.is_leader), None)
    if repo is None or repo.github_id is None or leader is None or leader.github_user_id is None:
        raise TeamCloseError("transfer_unavailable", "This isn't possible right now.")
    if leader.user_id != user.user_id:  # pragma: no cover - who.leader checked it
        raise TeamCloseError("not_leader", "Only the team leader can do this.", 403)
    try:
        close = await close_requests.request_transfer(
            db,
            team_id,
            actor=audit.Actor.user(user.user_id),
            github_user_id=leader.github_user_id,  # the requesting leader's own verified id
            github_login=leader.github_login or "",
            repo=(repo.github_id, repo.full_name, repo.html_url),
            notice=timedelta(hours=settings.team_close_transfer_notice_hours),
            now=now,
        )
    except EnvironmentRequestError as exc:
        raise TeamCloseError(exc.code, exc.message, exc.status) from None
    assert close.transfer_notice_until is not None  # noqa: S101 - just set
    return TransferNotice(
        team_name=who.team.name,
        event_name=who.event.name,
        leader_name=leader.display_name,
        github_login=leader.github_login or "",
        notice_until=close.transfer_notice_until,
        timezone=who.event.timezone,
        to=await member_addresses(db, team_id),
    )


async def cancel_transfer(
    db: AsyncSession, team_id: uuid.UUID, user: Requester, *, now: datetime | None = None
) -> None:
    """Any member, or the event's managers, during the notice period."""
    await _access(db, team_id, user)  # members, managers, admins; anyone else: not found
    try:
        await close_requests.cancel_transfer(
            db, team_id, actor=audit.Actor.user(user.user_id), now=now
        )
    except EnvironmentRequestError as exc:
        raise TeamCloseError(exc.code, exc.message, exc.status) from None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def download_filename(team_name: str) -> str:
    return f"{slug(team_name, 40) or 'team'}-database.dump"


async def create_download_link(
    db: AsyncSession,
    team_id: uuid.UUID,
    user: Requester,
    *,
    settings: TeamCloseSettings,
    now: datetime | None = None,
) -> DownloadLinkOut:
    now = now or datetime.now(UTC)
    who = await _access(db, team_id, user)
    if who.membership is None:
        raise TeamCloseError(
            "members_only", "Only the team's members can download its database.", 403
        )
    close = await close_of(db, team_id)
    if close is None or close.dump_key is None:
        raise TeamCloseError("no_copy", "There is no copy of the database to download.", 404)
    token = secrets.token_urlsafe(32)
    expires = now + timedelta(minutes=settings.team_close_download_link_minutes)
    db.add(
        TeamCloseDownload(
            close_id=close.id, user_id=user.user_id, token_sha256=_hash(token), expires_at=expires
        )
    )
    await db.commit()
    return DownloadLinkOut(
        url=f"{DOWNLOAD_PATH}{token}",
        expires_at=expires,
        filename=download_filename(who.team.name),
    )


@dataclass(frozen=True)
class Download:
    filename: str
    size: int | None
    chunks: AsyncIterator[bytes]


async def open_download(
    db: AsyncSession,
    token: str,
    user: Requester,
    *,
    store: DumpStore,
    keys: DumpKeys,
    now: datetime | None = None,
) -> Download:
    """The copy behind a link: once, for the person it was made for, while they are a member
    and the link is fresh. The link is claimed atomically, so a second use (or two at once) is
    refused. Anything else gets the same "not found"."""
    now = now or datetime.now(UTC)
    gone = TeamCloseError("not_found", "This download link doesn't work any more.", 404)
    if not token or len(token) > 100:
        raise gone
    link = (
        await db.scalars(
            select(TeamCloseDownload).where(
                TeamCloseDownload.token_sha256 == _hash(token),
                TeamCloseDownload.user_id == user.user_id,
                TeamCloseDownload.downloaded_at.is_(None),
                TeamCloseDownload.expires_at > now,
            )
        )
    ).one_or_none()
    if link is None:
        raise gone
    close = await db.get(TeamClose, link.close_id)
    if close is None or close.dump_key is None or close.team_id is None:
        raise gone
    if await membership_of(db, close.team_id, user.user_id) is None:
        raise gone
    team = await db.get(Team, close.team_id)
    if not await store.exists(close.dump_key):
        raise gone
    claimed = await db.scalar(
        update(TeamCloseDownload)
        .where(TeamCloseDownload.id == link.id, TeamCloseDownload.downloaded_at.is_(None))
        .values(downloaded_at=now)
        .returning(TeamCloseDownload.id)
    )
    if claimed is None:  # used a moment ago, by another request
        await db.rollback()
        raise gone
    await audit.record(
        db,
        actor=audit.Actor.user(user.user_id),
        action="team_close.database_downloaded",
        target_type="team_close",
        target_id=close.id,
        event_id=close.event_id,
        team_id=close.team_id,
        details={"bytes": close.dump_bytes},
    )
    await db.commit()
    return Download(
        filename=download_filename(team.name if team else "team"),
        size=close.dump_bytes,
        chunks=open_chunks(store, keys, close.dump_key),
    )


async def retry_step(
    db: AsyncSession, event_id: uuid.UUID, team_id: uuid.UUID, step: str, user: Requester
) -> None:
    team = await db.get(Team, team_id)
    if team is None or team.event_id != event_id:
        raise TeamCloseError("not_found", "We can't find that team.", 404)
    if not await user.has_event_role(db, event_id, Role.EVENT_MANAGER):
        raise TeamCloseError("not_found", "We can't find that team.", 404)
    try:
        await close_requests.retry_step(db, team_id, step, actor=audit.Actor.user(user.user_id))
    except EnvironmentRequestError as exc:
        raise TeamCloseError(exc.code, exc.message, exc.status) from None


# --- the close report (CLS-02) ----------------------------------------------------------------


async def report(
    db: AsyncSession, event_id: uuid.UUID, user: Requester, *, policy: ClosePolicySettings
) -> CloseReportOut:
    event = await db.get(Event, event_id)
    if event is None or not await user.has_event_role(db, event_id, Role.EVENT_MANAGER):
        raise TeamCloseError("not_found", "We can't find that event.", 404)
    closes = {
        c.team_id: c
        for c in (await db.scalars(select(TeamClose).where(TeamClose.event_id == event_id))).all()
    }
    steps: dict[uuid.UUID, dict[str, TeamCloseStep]] = {c.id: {} for c in closes.values()}
    if closes:
        for row in (
            await db.scalars(
                select(TeamCloseStep).where(
                    TeamCloseStep.close_id.in_([c.id for c in closes.values()])
                )
            )
        ).all():
            steps[row.close_id][row.step] = row
    envs = {
        e.team_id: e
        for e in (
            await db.scalars(select(TeamEnvironment).where(TeamEnvironment.event_id == event_id))
        ).all()
    }
    teams = (
        await db.scalars(
            select(Team)
            .where(Team.event_id == event_id)
            .where(Team.id.in_(set(closes) | set(envs)))
            .order_by(Team.name)
        )
    ).all()
    rows: list[CloseReportRow] = []
    for team in teams:
        close = closes.get(team.id)
        mine = steps[close.id] if close is not None else {}
        found = outcomes(close, mine)
        env = envs.get(team.id)
        rows.append(
            CloseReportRow(
                team_id=team.id,
                team_name=team.name,
                environment_state=EnvState(env.state) if env else None,
                repository=found.repository,
                transferred_to=close.transfer_to_login
                if close is not None and found.repository == "transferred"
                else None,
                transfer_notice_until=_notice_until(close, mine, datetime.now(UTC)),
                app=found.app,
                database=found.database,
                finished=close is not None and close.finished_at is not None,
                errors=found.errors,
                steps=[_step_out(mine[s.value]) for s in CloseStep if s.value in mine],
            )
        )
    first = min((c.closes_at for c in closes.values()), default=None)
    summary = CloseReportSummary(
        teams=len(rows),
        finished=sum(r.finished for r in rows),
        in_progress=sum(not r.finished and not r.errors for r in rows),
        failed=sum(bool(r.errors) for r in rows),
        repositories_transferred=sum(r.repository == "transferred" for r in rows),
        repositories_kept=sum(r.repository in ("archived", "kept") for r in rows),
        apps_removed=sum(r.app == "removed" for r in rows),
        databases_copied=sum(
            1
            for c in closes.values()
            if (s := steps[c.id].get(CloseStep.DATABASE_DUMP.value)) is not None
            and s.state == CloseStepState.SUCCEEDED.value
        ),
        databases_deleted=sum(r.database == "deleted" for r in rows),
    )
    return CloseReportOut(
        event_id=event.id,
        event_name=event.name,
        closed=await event_closed(db, event.id),
        closes_at=first,
        policy_enabled=policy.close_policy_enabled,
        clean=summary.failed == 0,
        summary=summary,
        teams=rows,
        periods={
            "repo_transfer_days": policy.close_policy_repo_transfer_days,
            "app_keep_days": policy.close_policy_app_keep_days,
            "database_keep_days": policy.close_policy_database_keep_days,
        },
    )


CSV_COLUMNS = (
    "team",
    "environment",
    "repository",
    "transferred_to",
    "app",
    "database",
    "finished",
    "errors",
)


def _cell(value: str) -> str:
    """No spreadsheet formulas from team names or error text (CSV injection)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def report_csv(out: CloseReportOut) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for row in out.teams:
        writer.writerow(
            [
                _cell(row.team_name),
                row.environment_state.value if row.environment_state else "",
                row.repository,
                _cell(row.transferred_to or ""),
                row.app,
                row.database,
                "yes" if row.finished else "no",
                _cell(" | ".join(row.errors)),
            ]
        )
    return buffer.getvalue()


__all__ = [
    "TeamCloseError",
    "create_download_link",
    "open_download",
    "outcomes",
    "overview",
    "report",
    "report_csv",
    "request_transfer",
    "retry_step",
]
