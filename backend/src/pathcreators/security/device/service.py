"""The device flow (RFC 8628) and builder tokens: start, approve or deny, exchange, revoke.

Nothing here commits: the router (or the outbox, for subscribers) commits the transaction, so
a change and its audit entry land together.

Who may approve: a builder (``memberships.is_builder``) on an **approved** team whose event's
AI window has not closed (E13.S1: no new sign-ins once AI access has ended; an extension opens
them again). Team membership and approval follow the ``builder`` role
(``domain/teams/roles.py``). It is checked again when Creator collects the token, so a team
rejected (or a window closed) between approval and collection gets nothing.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

import structlog
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.domain.users.models import User
from pathcreators.gateway.access import revocations
from pathcreators.gateway.access.models import AccessSuspension
from pathcreators.security.device.models import (
    DEVICE_NAME_MAX_LENGTH,
    AuthorizationStatus,
    BuilderToken,
    DeviceAuthorization,
    RevokedReason,
)
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.security.device.tokens import (
    device_code_digest,
    network_ref,
    new_builder_token,
    new_device_code,
    new_user_code,
    token_digest,
    user_code_digest,
)
from pathcreators.security.revocation import decided_before_reset, lock_user

log = structlog.get_logger(__name__)

CLIENT_ID = "creator"
"""The only client: Creator is a public client (RFC 8628 §5.6), so the id is not a secret."""
SLOW_DOWN_STEP_SECONDS = 5
MAX_INTERVAL_SECONDS = 60
POLL_TOLERANCE_SECONDS = 1
"""A poll this much early still counts as on time (network jitter)."""
KEEP_EXPIRED_FOR = timedelta(days=1)
SYSTEM_ACTOR = audit.Actor.system("creator-sign-in")


class DeviceError(StrEnum):
    """RFC 8628 §3.5 / RFC 6749 §5.2 error codes the token endpoint answers with."""

    AUTHORIZATION_PENDING = "authorization_pending"
    SLOW_DOWN = "slow_down"
    ACCESS_DENIED = "access_denied"
    EXPIRED_TOKEN = "expired_token"  # noqa: S105 - an RFC 8628 error code
    INVALID_GRANT = "invalid_grant"
    INVALID_CLIENT = "invalid_client"


BlockedReason = Literal["not_builder", "team_pending", "team_rejected", "event_over", "suspended"]


@dataclass(frozen=True)
class TeamChoice:
    """A team the person may sign a computer in for."""

    team_id: uuid.UUID
    team_name: str
    event_id: uuid.UUID
    event_name: str
    window_opens_at: datetime
    window_closes_at: datetime
    access_ends_at: datetime
    """Window close + grace, as the event stands now (a later change to the window counts)."""
    hard_expires_at: datetime
    """The latest a token issued now can ever work: event end (or window close, if later)
    + ``builder_token_hard_cap_seconds``."""


@dataclass(frozen=True)
class Blocked:
    """A team the person is on but can't sign in for, and why."""

    team_id: uuid.UUID
    team_name: str
    event_name: str
    reason: BlockedReason


@dataclass(frozen=True)
class Started:
    device_code: str
    user_code: str
    expires_in: int
    interval: int


@dataclass(frozen=True)
class Issued:
    token: str
    row: BuilderToken
    choice: TeamChoice


_CLIENT_NAME = re.compile(
    r"^Creator [0-9A-Za-z][0-9A-Za-z.+_-]{0,31} on (macOS|Windows|Linux|[a-z0-9]{1,16})"
    r" \((amd64|arm64|[a-z0-9]{1,16})\)$"
)
UNKNOWN_CLIENT = "Creator (unrecognised version)"
_DEVICE_NAME_CHARS = re.compile(r"[^A-Za-z0-9 ._'()-]")


def creator_client_name(value: str | None) -> str:
    """Creator's own ``Creator <version> on <OS> (<arch>)``, or a fixed label: anything else
    could be text crafted to mislead on the approval page."""
    value = (value or "").strip()
    return value if _CLIENT_NAME.match(value) else UNKNOWN_CLIENT


def device_label(value: str | None) -> str | None:
    """The computer name Creator reported, reduced to plain letters, digits and a little
    punctuation. The page labels it as reported by the computer: it is not proof of anything."""
    cleaned = _DEVICE_NAME_CHARS.sub("", value or "").strip()
    return cleaned[:DEVICE_NAME_MAX_LENGTH] or None


# --- starting ------------------------------------------------------------------------------


async def start_authorization(
    db: AsyncSession,
    *,
    pepper: bytes,
    settings: DeviceAuthSettings,
    client_name: str | None,
    device_name: str | None,
    ip: str | None,
    now: datetime,
) -> Started:
    """A new pending request with fresh codes. Also clears requests that expired a day ago."""
    await db.execute(
        delete(DeviceAuthorization).where(DeviceAuthorization.expires_at < now - KEEP_EXPIRED_FOR)
    )
    for _ in range(5):
        user_code = new_user_code()
        taken = (
            await db.execute(
                select(DeviceAuthorization.id).where(
                    DeviceAuthorization.user_code_hash == user_code_digest(pepper, user_code)
                )
            )
        ).first()
        if taken is None:
            break
    else:  # pragma: no cover - 20^8 codes; five collisions in a row means a broken RNG
        raise RuntimeError("could not pick a free user code")
    device_code = new_device_code()
    db.add(
        DeviceAuthorization(
            device_code_hash=device_code_digest(pepper, device_code),
            user_code_hash=user_code_digest(pepper, user_code),
            client_id=CLIENT_ID,
            client_name=creator_client_name(client_name),
            device_name=device_label(device_name),
            network_ref=network_ref(pepper, ip) if ip else None,
            status=AuthorizationStatus.PENDING.value,
            created_at=now,
            expires_at=now + timedelta(seconds=settings.device_code_ttl_seconds),
            interval_seconds=settings.device_poll_interval_seconds,
        )
    )
    await db.flush()
    return Started(
        device_code=device_code,
        user_code=user_code,
        expires_in=settings.device_code_ttl_seconds,
        interval=settings.device_poll_interval_seconds,
    )


# --- who may approve -----------------------------------------------------------------------


async def _suspended_teams(
    db: AsyncSession, user_id: uuid.UUID, teams: list[tuple[Team, Event]]
) -> set[uuid.UUID]:
    """The teams in ``teams`` where ``user_id`` may not get a token now: the team is suspended,
    or this person is suspended for the team's event."""
    if not teams:
        return set()
    team_ids = [team.id for team, _ in teams]
    event_ids = [event.id for _, event in teams]
    rows = await db.execute(
        select(AccessSuspension.team_id, AccessSuspension.event_id, AccessSuspension.user_id).where(
            or_(
                and_(AccessSuspension.team_id.in_(team_ids), AccessSuspension.user_id.is_(None)),
                and_(AccessSuspension.event_id.in_(event_ids), AccessSuspension.user_id == user_id),
            )
        )
    )
    whole_teams, events = set(), set()
    for team_id, event_id, suspended_user in rows:
        if suspended_user is None:
            whole_teams.add(team_id)
        else:
            events.add(event_id)
    return {team.id for team, event in teams if team.id in whole_teams or event.id in events}


async def builder_options(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    now: datetime,
    grace: timedelta,
    hard_cap: timedelta = timedelta(days=1),
) -> tuple[list[TeamChoice], list[Blocked]]:
    """The teams ``user_id`` may sign a computer in for, and the ones they can't (with why).
    Withdrawn teams have no members, so they never show up; a disabled account gets nothing."""
    result = await db.execute(
        select(Membership.is_builder, Team, Event)
        .join(Team, Team.id == Membership.team_id)
        .join(Event, Event.id == Team.event_id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.user_id == user_id, User.disabled_at.is_(None))
        .order_by(Event.window_opens_at, Team.name)
    )
    rows = result.all()
    suspended = await _suspended_teams(db, user_id, [(team, event) for _, team, event in rows])
    choices: list[TeamChoice] = []
    blocked: list[Blocked] = []
    for is_builder, team, event in rows:
        expires = event.window_closes_at + grace
        reason: BlockedReason | None = None
        if team.status == TeamStatus.REJECTED.value:
            reason = "team_rejected"
        elif team.status != TeamStatus.APPROVED.value:
            reason = "team_pending"
        elif not is_builder:
            reason = "not_builder"
        elif team.id in suspended:
            # An event manager suspended the team or this builder (E12): no new computer may
            # sign in until it is lifted, or the suspension would end at the next sign-in
            # (E14.S6 R-15).
            reason = "suspended"
        elif event.window_closes_at <= now:
            # Once AI access has closed, no new sign-ins (E13.S1). Tokens already issued keep
            # their grace (`creator whoami`, clock skew); an extension opens sign-in again.
            reason = "event_over"
        if reason is not None:
            blocked.append(Blocked(team.id, team.name, event.name, reason))
            continue
        choices.append(
            TeamChoice(
                team_id=team.id,
                team_name=team.name,
                event_id=event.id,
                event_name=event.name,
                window_opens_at=event.window_opens_at,
                window_closes_at=event.window_closes_at,
                access_ends_at=expires,
                hard_expires_at=max(event.ends_at, event.window_closes_at) + hard_cap,
            )
        )
    return choices, blocked


# --- the approval page ---------------------------------------------------------------------


class LookupError_(StrEnum):  # noqa: N801 - not an exception; the trailing _ avoids the builtin
    NOT_FOUND = "code_not_found"
    EXPIRED = "code_expired"
    USED = "code_used"


async def find_by_user_code(
    db: AsyncSession, pepper: bytes, user_code: str, *, now: datetime, for_update: bool = False
) -> DeviceAuthorization | LookupError_:
    query = select(DeviceAuthorization).where(
        DeviceAuthorization.user_code_hash == user_code_digest(pepper, user_code)
    )
    if for_update:
        query = query.with_for_update()
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        return LookupError_.NOT_FOUND
    if row.status != AuthorizationStatus.PENDING.value:
        return LookupError_.USED
    if now >= row.expires_at:
        return LookupError_.EXPIRED
    return row


def same_network(row: DeviceAuthorization, pepper: bytes, ip: str | None) -> bool | None:
    """Whether the browser is on the network `creator login` ran from (``None``: unknown)."""
    if row.network_ref is None or not ip:
        return None
    return row.network_ref == network_ref(pepper, ip)


async def approve(
    db: AsyncSession,
    row: DeviceAuthorization,
    *,
    user_id: uuid.UUID,
    choice: TeamChoice,
    now: datetime,
    session_created_at: datetime | None = None,
) -> None:
    row.status = AuthorizationStatus.APPROVED.value
    row.decided_by_user_id = user_id
    row.decided_at = now
    row.decided_session_created_at = session_created_at
    row.team_id = choice.team_id
    row.event_id = choice.event_id
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="creator_sign_in.approved",
        target_type="device_authorization",
        target_id=row.id,
        event_id=choice.event_id,
        team_id=choice.team_id,
        details={"client": row.client_name},
    )


async def deny(
    db: AsyncSession,
    row: DeviceAuthorization,
    *,
    user_id: uuid.UUID,
    now: datetime,
    session_created_at: datetime | None = None,
) -> None:
    row.status = AuthorizationStatus.DENIED.value
    row.decided_by_user_id = user_id
    row.decided_at = now
    row.decided_session_created_at = session_created_at
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="creator_sign_in.denied",
        target_type="device_authorization",
        target_id=row.id,
        details={"client": row.client_name},
    )


# --- Creator collects the token ------------------------------------------------------------


async def exchange(
    db: AsyncSession,
    *,
    pepper: bytes,
    settings: DeviceAuthSettings,
    device_code: str,
    client_id: str,
    now: datetime,
) -> Issued | DeviceError:
    """One poll of the token endpoint (RFC 8628 §3.4/3.5). The row is locked, so two polls at
    once can't both collect a token. The caller commits whatever the answer is: the poll time
    and a ``slow_down`` interval are part of the state."""
    if client_id != CLIENT_ID:
        return DeviceError.INVALID_CLIENT
    digest = device_code_digest(pepper, device_code)
    # Lock order (pathcreators.security.revocation): the approving account's row first, then
    # this authorization, then tokens. The approver is read before any lock, the account is
    # locked, then the authorization is locked and read again: if it was decided by someone
    # else in between, this poll issues nothing and Creator simply polls again.
    approver = (
        await db.execute(
            select(DeviceAuthorization.decided_by_user_id).where(
                DeviceAuthorization.device_code_hash == digest
            )
        )
    ).scalar_one_or_none()
    reset_at = await lock_user(db, approver) if approver is not None else None
    row = (
        await db.execute(
            select(DeviceAuthorization)
            .where(DeviceAuthorization.device_code_hash == digest)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None or row.status == AuthorizationStatus.ISSUED.value:
        return DeviceError.INVALID_GRANT
    if now >= row.expires_at:
        return DeviceError.EXPIRED_TOKEN

    last = row.last_polled_at
    row.last_polled_at = now
    early = timedelta(seconds=row.interval_seconds - POLL_TOLERANCE_SECONDS)
    if last is not None and now - last < early:
        row.interval_seconds = min(
            row.interval_seconds + SLOW_DOWN_STEP_SECONDS, MAX_INTERVAL_SECONDS
        )
        return DeviceError.SLOW_DOWN
    if row.status == AuthorizationStatus.PENDING.value:
        return DeviceError.AUTHORIZATION_PENDING
    if row.status == AuthorizationStatus.DENIED.value:
        return DeviceError.ACCESS_DENIED

    # Approved: check again that this person may still sign in for that team.
    if row.decided_by_user_id is None or row.team_id is None:  # pragma: no cover - a CHECK
        return DeviceError.ACCESS_DENIED
    if row.decided_by_user_id != approver:
        # Approved after this poll read it, so that account isn't locked yet: try next poll.
        return DeviceError.AUTHORIZATION_PENDING
    if decided_before_reset(reset_at, row.decided_session_created_at):
        # Approved before the account's password was reset or its owner reclaimed it, or from
        # a session that started before then (X-8).
        row.status = AuthorizationStatus.DENIED.value
        return DeviceError.ACCESS_DENIED
    choices, _ = await builder_options(
        db, row.decided_by_user_id, now=now, grace=settings.grace(), hard_cap=settings.hard_cap()
    )
    choice = next((c for c in choices if c.team_id == row.team_id), None)
    if choice is None:
        row.status = AuthorizationStatus.DENIED.value
        return DeviceError.ACCESS_DENIED

    token, token_row = await issue_token(
        db,
        pepper=pepper,
        settings=settings,
        user_id=row.decided_by_user_id,
        choice=choice,
        client_name=row.client_name,
        device_name=row.device_name,
        now=now,
    )
    row.status = AuthorizationStatus.ISSUED.value
    row.token_id = token_row.id
    return Issued(token=token, row=token_row, choice=choice)


async def issue_token(
    db: AsyncSession,
    *,
    pepper: bytes,
    settings: DeviceAuthSettings,
    user_id: uuid.UUID,
    choice: TeamChoice,
    client_name: str,
    device_name: str | None,
    now: datetime,
) -> tuple[str, BuilderToken]:
    """A new token for ``user_id`` on ``choice``'s team. Returns the token itself (shown once,
    to Creator) and its row. Retires the oldest live tokens beyond the per-builder limit.

    The builder's membership row is locked first, so two sign-ins finishing at once for the
    same builder and team are counted one after the other and the limit holds."""
    await db.execute(
        select(Membership.id)
        .where(Membership.user_id == user_id, Membership.team_id == choice.team_id)
        .with_for_update()
    )
    token = new_builder_token()
    row = BuilderToken(
        id=uuid.uuid4(),
        token_hash=token_digest(pepper, token),
        user_id=user_id,
        team_id=choice.team_id,
        event_id=choice.event_id,
        client_name=client_name,
        device_name=device_name,
        created_at=now,
        expires_at=choice.hard_expires_at,
    )
    db.add(row)
    await db.flush()
    live = (
        await db.execute(
            select(BuilderToken.id)
            .where(
                BuilderToken.user_id == user_id,
                BuilderToken.team_id == choice.team_id,
                BuilderToken.revoked_at.is_(None),
                BuilderToken.expires_at > now,
            )
            .order_by(BuilderToken.created_at.desc(), BuilderToken.id)
        )
    ).scalars()
    retired = [
        token_id for i, token_id in enumerate(live) if i >= settings.builder_tokens_per_builder
    ]
    if retired:
        await db.execute(
            update(BuilderToken)
            .where(BuilderToken.id.in_(retired))
            .values(revoked_at=now, revoked_reason=RevokedReason.REPLACED.value)
        )
        revocations.note(db, retired)
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="builder_token.issued",
        target_type="builder_token",
        target_id=row.id,
        event_id=choice.event_id,
        team_id=choice.team_id,
        details={
            "client": client_name,
            "expires_at": choice.hard_expires_at,
            "access_ends_at": choice.access_ends_at,
            "retired": len(retired),
        },
    )
    log.info(
        "device.token_issued",
        token_id=str(row.id),
        team_id=str(choice.team_id),
        event_id=str(choice.event_id),
        retired=len(retired),
    )
    return token, row


# --- revoking ------------------------------------------------------------------------------


async def revoke_tokens(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    reason: RevokedReason,
    now: datetime,
    user_id: uuid.UUID | None = None,
    actor: audit.Actor = SYSTEM_ACTOR,
) -> int:
    """Revoke every live token for ``team_id`` (only ``user_id``'s, if given). Idempotent:
    revoking again changes nothing and returns 0."""
    query = update(BuilderToken).where(
        BuilderToken.team_id == team_id, BuilderToken.revoked_at.is_(None)
    )
    if user_id is not None:
        query = query.where(BuilderToken.user_id == user_id)
    result = await db.execute(
        query.values(revoked_at=now, revoked_reason=reason.value).returning(
            BuilderToken.id, BuilderToken.event_id
        )
    )
    rows = result.all()
    revocations.note(db, (r.id for r in rows))
    if rows:
        await audit.record(
            db,
            actor=actor,
            action="builder_token.revoked",
            target_type="team" if user_id is None else "user",
            target_id=team_id if user_id is None else user_id,
            event_id=rows[0].event_id,
            team_id=team_id,
            details={"reason": reason.value, "count": len(rows)},
        )
        log.info(
            "device.tokens_revoked", team_id=str(team_id), reason=reason.value, count=len(rows)
        )
    return len(rows)


async def revoke_token(
    db: AsyncSession,
    row: BuilderToken,
    *,
    reason: RevokedReason,
    now: datetime,
    actor: audit.Actor,
    via: str | None = None,
) -> None:
    """Revoke one token (idempotent). ``via`` says where it was signed out from (``web``: the
    account page), recorded in the audit entry."""
    if row.revoked_at is not None:
        return
    row.revoked_at = now
    row.revoked_reason = reason.value
    revocations.note(db, [row.id])
    await audit.record(
        db,
        actor=actor,
        action="builder_token.revoked",
        target_type="builder_token",
        target_id=row.id,
        event_id=row.event_id,
        team_id=row.team_id,
        details={"reason": reason.value, "count": 1, **({"via": via} if via else {})},
    )
