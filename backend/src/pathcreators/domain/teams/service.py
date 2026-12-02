"""Register teams, invite and manage members (REG-01 … REG-06). Every change is audited.

Functions here never commit; the API commits once the change and its audit entry are both in
the session. They raise ``TeamError`` with a stable ``code`` and plain words.

**When things can change.** Registration is open until the event starts (``starts_at``):
registering, inviting, joining, the builder flag (REG-03: "until the event starts"), leaving,
removing and withdrawing (REG-06: "before the event") all stop then. Leadership can still be
handed over until the event ends, so a team is never stuck without a leader on the night.

**Locks.** Counting rows can't be a constraint, so the two limits are counted under a row lock:

* max teams per event: registering locks the event row (``SELECT … FOR UPDATE``);
* max team size: every change to a team's people or invites locks the team row first, then
  any invite row. Always in that order, so two requests never wait on each other in a circle.

The unique keys in ``models.py`` back up the rest (one team per person per event, one leader,
one live join link), so a race that slips past a check still can't store a broken state.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.teams.decisions import approved_count, auto_approve, emit_team_event
from pathcreators.domain.teams.models import (
    TEAM_NAME_MAX_LENGTH,
    InviteKind,
    MemberRole,
    Membership,
    Team,
    TeamInvite,
    TeamStatus,
)
from pathcreators.domain.users.identity import InvalidEmailError, normalise_email
from pathcreators.domain.users.models import User, UserIdentity
from pathcreators.security.auth.email_provider import mask_email

TOKEN_PURPOSE = b"pathcreators-team-invite\x00"
LIVE_STATUSES = (TeamStatus.PENDING.value, TeamStatus.APPROVED.value)
"""Teams registered and still in the running (not rejected or withdrawn). Only *approved* teams
count towards ``max_teams`` (E14.S6 R-13): pending registrations must not fill an event before
a manager has looked at them, and approval checks the limit again."""


class TeamError(Exception):
    """Something the person can act on. ``code`` is stable; ``message`` is plain words."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra


# --- tokens ------------------------------------------------------------------------------


def new_invite_token() -> str:
    """256 bits from the OS CSPRNG, URL-safe."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> bytes:
    """Tokens are 256-bit random values, so a plain SHA-256 is enough at rest (as for sessions).
    The purpose prefix keeps an invite hash from ever matching another kind of hash."""
    return hashlib.sha256(TOKEN_PURPOSE + token.encode()).digest()


# --- small rules ---------------------------------------------------------------------------


def registration_open(event: Event, now: datetime) -> bool:
    """Teams and their people can change until the event starts."""
    return now < event.starts_at


def clean_team_name(raw: str) -> str:
    """Control characters become spaces, then runs of spaces collapse."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in raw).split())


def check_team_name(raw: str) -> str:
    name = clean_team_name(raw)
    if not name:
        raise TeamError("invalid_team_name", "Add a name for your team, like “Lamplight”.")
    if len(name) > TEAM_NAME_MAX_LENGTH:
        raise TeamError(
            "invalid_team_name", f"Use {TEAM_NAME_MAX_LENGTH} characters or fewer for the name."
        )
    return name


def _closed(event: Event) -> TeamError:
    return TeamError(
        "registration_closed",
        f"{event.name} has started, so teams can't change any more. "
        "Ask your event manager if something needs fixing.",
    )


def _withdrawn() -> TeamError:
    return TeamError("team_withdrawn", "This team was withdrawn, so it can't change any more.")


def _team_full(event: Event) -> TeamError:
    return TeamError(
        "team_full",
        f"This team is full: teams at {event.name} can have up to {event.max_team_size} people. "
        "Ask the team leader to make room first.",
    )


def _rejected(*, leader: bool = False) -> TeamError:
    """``leader``: said to the team leader (inviting), who sees the reason on the team page,
    rather than to someone trying to join."""
    if leader:
        return TeamError(
            "team_rejected",
            "The event manager didn't approve this team, so you can't invite anyone new right "
            "now. Their reason is under Approval on your team page.",
        )
    return TeamError(
        "team_rejected",
        "The event manager didn't approve this team, so it can't take new members right now. "
        "Ask the team leader, who can see why on the team page.",
    )


def _invite_invalid() -> TeamError:
    return TeamError(
        "invite_invalid",
        "This invite doesn't work any more. It may have expired, been used or been replaced. "
        "Ask your team leader for a new one.",
    )


# --- reading -------------------------------------------------------------------------------


GITHUB_AVATAR = "https://github.com/{}.png"


def initials_of(name: str) -> str:
    """One or two capital letters for an avatar: the first letters of the first and last words
    ("Lena Leader" → "LL", "maya" → "M"); "?" for a name with no letters."""
    words = [w for w in name.split() if any(ch.isalnum() for ch in w)]
    if not words:
        return "?"
    letters = [next(ch for ch in w if ch.isalnum()) for w in (words[0], words[-1])]
    return "".join(letters[:1] if len(words) == 1 else letters).upper()


def github_avatar_url(username: str | None) -> str | None:
    """GitHub's avatar address for a verified username; None otherwise (the page shows
    initials)."""
    return GITHUB_AVATAR.format(username) if username else None


@dataclass(frozen=True)
class MemberView:
    user_id: uuid.UUID
    display_name: str
    role: MemberRole
    is_builder: bool
    joined_at: datetime
    github_username: str | None = None
    """Only a username GitHub verified when the member saved it (``domain/intake``)."""


@dataclass(frozen=True)
class OpenEvent:
    event: Event
    teams: int
    """Teams registered (not withdrawn)."""
    my_team_id: uuid.UUID | None
    approved: int = 0
    """Approved teams: the event is full when these reach ``max_teams``."""


async def get_team(
    db: AsyncSession, team_id: uuid.UUID, *, for_update: bool = False
) -> Team | None:
    """One team. ``for_update`` locks its row until the transaction ends."""
    query = select(Team).where(Team.id == team_id)
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def event_of(db: AsyncSession, team: Team) -> Event:
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - the foreign key cascades
        raise TeamError("not_found", "We can't find that team.")
    return event


async def membership_of(
    db: AsyncSession, team_id: uuid.UUID, user_id: uuid.UUID
) -> Membership | None:
    return (
        await db.execute(
            select(Membership).where(Membership.team_id == team_id, Membership.user_id == user_id)
        )
    ).scalar_one_or_none()


async def membership_in_event(
    db: AsyncSession, event_id: uuid.UUID, user_id: uuid.UUID
) -> Membership | None:
    return (
        await db.execute(
            select(Membership).where(Membership.event_id == event_id, Membership.user_id == user_id)
        )
    ).scalar_one_or_none()


async def members_of(db: AsyncSession, team_id: uuid.UUID) -> list[MemberView]:
    """The leader first, then everyone else in the order they joined, each with their
    verified GitHub username (if any)."""
    verified = case((Intake.github_verified.is_(True), Intake.github_username), else_=None)
    rows = await db.execute(
        select(Membership, User.display_name, verified)
        .join(User, User.id == Membership.user_id)
        .outerjoin(Intake, Intake.membership_id == Membership.id)
        .where(Membership.team_id == team_id)
        .order_by((Membership.role == MemberRole.LEADER.value).desc(), Membership.joined_at)
    )
    return [
        MemberView(
            user_id=m.user_id,
            display_name=name,
            role=MemberRole(m.role),
            is_builder=m.is_builder,
            joined_at=m.joined_at,
            github_username=github,
        )
        for m, name, github in rows.all()
    ]


async def member_count(db: AsyncSession, team_id: uuid.UUID) -> int:
    count = await db.scalar(
        select(func.count()).select_from(Membership).where(Membership.team_id == team_id)
    )
    return int(count or 0)


async def teams_of_user(db: AsyncSession, user_id: uuid.UUID) -> list[tuple[Team, Event]]:
    """The teams someone is on, soonest event first."""
    rows = await db.execute(
        select(Team, Event)
        .join(Membership, Membership.team_id == Team.id)
        .join(Event, Event.id == Team.event_id)
        .where(Membership.user_id == user_id)
        .order_by(Event.starts_at, Team.name)
    )
    return [(team, event) for team, event in rows.all()]


async def open_events(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> list[OpenEvent]:
    """Events still open for registration (not started), soonest first, with how many teams
    each has and the person's own team there, if any."""
    teams = (
        select(
            Team.event_id,
            func.count().label("teams"),
            func.count().filter(Team.status == TeamStatus.APPROVED.value).label("approved"),
        )
        .where(Team.status.in_(LIVE_STATUSES))
        .group_by(Team.event_id)
        .subquery()
    )
    mine = (
        select(Membership.event_id, Membership.team_id)
        .where(Membership.user_id == user_id)
        .subquery()
    )
    rows = await db.execute(
        select(
            Event,
            func.coalesce(teams.c.teams, 0),
            mine.c.team_id,
            func.coalesce(teams.c.approved, 0),
        )
        .outerjoin(teams, teams.c.event_id == Event.id)
        .outerjoin(mine, mine.c.event_id == Event.id)
        .where(Event.starts_at > now)
        .order_by(Event.starts_at, Event.name)
    )
    return [
        OpenEvent(event=event, teams=int(count), my_team_id=team_id, approved=int(approved))
        for event, count, team_id, approved in rows.all()
    ]


async def live_team_count(db: AsyncSession, event_id: uuid.UUID) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(Team)
        .where(Team.event_id == event_id, Team.status.in_(LIVE_STATUSES))
    )
    return int(count or 0)


def _audit_team(team: Team) -> dict[str, Any]:
    return {"event_id": team.event_id, "team_id": team.id}


async def _flush_membership(db: AsyncSession, event: Event, user_id: uuid.UUID) -> None:
    """Flush; if the one-team-per-event key fires (a race with another join), say so."""
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise TeamError(
            "already_on_team",
            f"You're already on a team for {event.name}. Leave that team first if you want "
            "to join this one.",
        ) from None


async def _already_on_team(db: AsyncSession, event: Event, user_id: uuid.UUID) -> None:
    existing = await membership_in_event(db, event.id, user_id)
    if existing is not None:
        team = await db.get(Team, existing.team_id)
        raise TeamError(
            "already_on_team",
            f"You're already on a team for {event.name}: {team.name if team else 'another team'}."
            " You can only be on one team per event. Leave that team first if you want to "
            "change.",
            team_id=str(existing.team_id),
        )


# --- registering (REG-01, REG-04) ----------------------------------------------------------


async def _require_confirmed_email(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Only someone who has proved they own an email address, or whom an organiser let in
    with an invite link (X-8, ``email_vouched_via``), registers a team (E14.S6 R-13). Every
    email sign-in proves it; an account an admin created ahead of the first sign-in hasn't
    yet."""
    confirmed = await db.scalar(
        select(func.count())
        .select_from(UserIdentity)
        .where(
            UserIdentity.user_id == user_id,
            or_(UserIdentity.email_verified.is_(True), UserIdentity.email_vouched_via.is_not(None)),
        )
    )
    if not confirmed:
        raise TeamError(
            "email_unconfirmed",
            "Confirm your email address first: sign in with the link or code we email you, "
            "then register your team.",
        )


async def register_team(
    db: AsyncSession,
    *,
    event_id: uuid.UUID,
    name: str,
    user_id: uuid.UUID,
    is_builder: bool,
    now: datetime,
) -> Team:
    """Create a *pending* team with ``user_id`` as its leader, approved straight away if the
    event approves teams automatically and has room (``decisions.auto_approve``). Does not
    commit."""
    clean = check_team_name(name)
    event = (
        await db.execute(
            select(Event)
            .where(Event.id == event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if event is None:
        raise TeamError("not_found", "We can't find that event.")
    if not registration_open(event, now):
        raise TeamError(
            "registration_closed",
            f"Registration for {event.name} has closed because the event has started.",
        )
    await _require_confirmed_email(db, user_id)
    await _already_on_team(db, event, user_id)
    if await approved_count(db, event.id) >= event.max_teams:
        raise TeamError(
            "event_full",
            f"{event.name} already has as many teams as it can take ({event.max_teams}). "
            "Ask a team that's already registered if you can join them.",
        )
    team = Team(
        id=uuid.uuid4(),
        event_id=event.id,
        name=clean,
        leader_user_id=user_id,
        status=TeamStatus.PENDING.value,
    )
    db.add(team)
    await db.flush()
    db.add(
        Membership(
            team_id=team.id,
            event_id=event.id,
            user_id=user_id,
            role=MemberRole.LEADER.value,
            is_builder=is_builder,
        )
    )
    await _flush_membership(db, event, user_id)
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="team.registered",
        target_type="team",
        target_id=team.id,
        **_audit_team(team),
        details={"name": clean, "status": team.status, "leader_is_builder": is_builder},
    )
    await auto_approve(db, team, event, now=now)  # the event row is still locked
    await db.refresh(team)
    return team


# --- invites (REG-02) ----------------------------------------------------------------------


async def lock_live_team(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None = None,
    leader_only: bool = False,
) -> tuple[Team, Event]:
    """Lock the team row, then check in this order, so nobody learns more than they may:

    1. with ``actor_id``: they are on the team or were its last leader, else ``not_found``
       (strangers get the same answer whether or not the team exists or was withdrawn);
    2. with ``leader_only``: they are the leader, checked under the lock so a handover can't
       slip in between;
    3. the team isn't withdrawn.
    """
    team = await get_team(db, team_id, for_update=True)
    if team is None:
        raise TeamError("not_found", "We can't find that team.")
    if (
        actor_id is not None
        and team.leader_user_id != actor_id
        and await membership_of(db, team.id, actor_id) is None
    ):
        raise TeamError("not_found", "We can't find that team.")
    if leader_only and team.leader_user_id != actor_id:
        raise _leader_only()
    if team.status == TeamStatus.WITHDRAWN.value:
        raise _withdrawn()
    event = await event_of(db, team)
    return team, event


MAX_OPEN_EMAIL_INVITES = 30
"""Unused, unexpired email invites a team can have at once."""
MAX_EMAIL_INVITES_PER_DAY = 50
"""Email invites a team can send in 24 hours, so PathCreators can't be used to spam."""


async def _check_invite_limits(db: AsyncSession, team_id: uuid.UUID, now: datetime) -> None:
    base = (
        select(func.count())
        .select_from(TeamInvite)
        .where(TeamInvite.team_id == team_id, TeamInvite.kind == InviteKind.EMAIL.value)
    )
    open_now = await db.scalar(
        base.where(
            TeamInvite.used_at.is_(None),
            TeamInvite.revoked_at.is_(None),
            TeamInvite.expires_at > now,
        )
    )
    today = await db.scalar(base.where(TeamInvite.created_at > now - timedelta(days=1)))
    if int(open_now or 0) >= MAX_OPEN_EMAIL_INVITES or int(today or 0) >= MAX_EMAIL_INVITES_PER_DAY:
        raise TeamError(
            "too_many_invites",
            "Your team has sent a lot of invites. Cancel the ones nobody will use, or wait a "
            "day, then try again.",
        )


def _expiry(event: Event, now: datetime, hours: int) -> datetime:
    return min(now + timedelta(hours=hours), event.starts_at)


async def create_email_invite(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    email: str,
    actor_id: uuid.UUID,
    now: datetime,
    ttl_hours: int,
) -> tuple[TeamInvite, str, Event]:
    """A single-use invite for ``email``. Returns it with its token (to email, never store) and
    the event. An earlier open invite to the same address is revoked. Does not commit."""
    try:
        address = normalise_email(email)
    except InvalidEmailError:
        raise TeamError(
            "invalid_email", "That doesn't look like an email address. Check it and try again."
        ) from None
    team, event = await lock_live_team(db, team_id, actor_id=actor_id, leader_only=True)
    if not registration_open(event, now):
        raise _closed(event)
    if team.status == TeamStatus.REJECTED.value:
        raise _rejected(leader=True)
    await _check_invite_limits(db, team.id, now)
    already = await db.scalar(
        select(func.count())
        .select_from(Membership)
        .join(User, User.id == Membership.user_id)
        .where(Membership.team_id == team.id, User.email == address)
    )
    if already:
        raise TeamError("already_member", "Someone with that address is already on your team.")
    if await member_count(db, team.id) >= event.max_team_size:
        raise _team_full(event)
    replaced = (
        (
            await db.execute(
                update(TeamInvite)
                .where(
                    TeamInvite.team_id == team.id,
                    TeamInvite.kind == InviteKind.EMAIL.value,
                    TeamInvite.email == address,
                    TeamInvite.used_at.is_(None),
                    TeamInvite.revoked_at.is_(None),
                )
                .values(revoked_at=now)
                .returning(TeamInvite.id)
            )
        )
        .scalars()
        .all()
    )
    token = new_invite_token()
    invite = TeamInvite(
        id=uuid.uuid4(),
        team_id=team.id,
        kind=InviteKind.EMAIL.value,
        token_hash=token_hash(token),
        email=address,
        created_by_user_id=actor_id,
        created_at=now,
        expires_at=_expiry(event, now, ttl_hours),
    )
    db.add(invite)
    await db.flush()
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.invite_sent",
        target_type="team_invite",
        target_id=invite.id,
        **_audit_team(team),
        details={
            "kind": InviteKind.EMAIL.value,
            "expires_at": invite.expires_at,
            "replaced_invite_ids": list(replaced),
        },
    )
    return invite, token, event


async def open_invites(db: AsyncSession, team_id: uuid.UUID, now: datetime) -> list[TeamInvite]:
    """Email invites not yet used, revoked or expired, newest first, and the live join link
    (even if expired, so the leader can see it needs replacing)."""
    rows = await db.execute(
        select(TeamInvite)
        .where(
            TeamInvite.team_id == team_id,
            TeamInvite.revoked_at.is_(None),
            TeamInvite.used_at.is_(None),
        )
        .order_by(TeamInvite.created_at.desc())
    )
    return [
        i for i in rows.scalars().all() if i.kind == InviteKind.LINK.value or i.expires_at > now
    ]


async def revoke_invite(
    db: AsyncSession,
    team_id: uuid.UUID,
    invite_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    now: datetime,
    reason: str = "cancelled",
) -> None:
    """Stop an invite or join link from working. ``reason`` goes in the audit entry
    (``cancelled`` by the leader, ``email_not_sent`` when the invite email failed). Does not
    commit."""
    team, _ = await lock_live_team(db, team_id, actor_id=actor_id, leader_only=True)
    invite = (
        await db.execute(
            select(TeamInvite)
            .where(TeamInvite.id == invite_id, TeamInvite.team_id == team.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if invite is None or invite.revoked_at is not None or invite.used_at is not None:
        raise TeamError("not_found", "That invite has already been used or cancelled.")
    invite.revoked_at = now
    action = (
        "team.join_link_revoked"
        if invite.kind == InviteKind.LINK.value
        else ("team.invite_revoked")
    )
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action=action,
        target_type="team_invite",
        target_id=invite.id,
        **_audit_team(team),
        details={"kind": invite.kind, "reason": reason},
    )
    await db.flush()


async def _new_join_link(
    db: AsyncSession,
    team: Team,
    event: Event,
    *,
    actor_id: uuid.UUID,
    now: datetime,
    ttl_hours: int,
) -> tuple[TeamInvite, str, list[uuid.UUID]]:
    """Revoke the live join link (if any) and add a new one. The team row must be locked."""
    replaced = (
        (
            await db.execute(
                update(TeamInvite)
                .where(
                    TeamInvite.team_id == team.id,
                    TeamInvite.kind == InviteKind.LINK.value,
                    TeamInvite.revoked_at.is_(None),
                )
                .values(revoked_at=now)
                .returning(TeamInvite.id)
            )
        )
        .scalars()
        .all()
    )
    token = new_invite_token()
    link = TeamInvite(
        id=uuid.uuid4(),
        team_id=team.id,
        kind=InviteKind.LINK.value,
        token_hash=token_hash(token),
        created_by_user_id=actor_id,
        created_at=now,
        expires_at=_expiry(event, now, ttl_hours),
    )
    db.add(link)
    await db.flush()
    return link, token, list(replaced)


async def create_join_link(
    db: AsyncSession, team_id: uuid.UUID, *, actor_id: uuid.UUID, now: datetime, ttl_hours: int
) -> tuple[TeamInvite, str]:
    """A new join link for the team; the old one (if any) stops working. Does not commit."""
    team, event = await lock_live_team(db, team_id, actor_id=actor_id, leader_only=True)
    if not registration_open(event, now):
        raise _closed(event)
    if team.status == TeamStatus.REJECTED.value:
        raise _rejected(leader=True)
    link, token, replaced = await _new_join_link(
        db, team, event, actor_id=actor_id, now=now, ttl_hours=ttl_hours
    )
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.join_link_created",
        target_type="team_invite",
        target_id=link.id,
        **_audit_team(team),
        details={"expires_at": link.expires_at, "replaced_invite_ids": replaced},
    )
    return link, token


@dataclass(frozen=True)
class InvitePreview:
    invite: TeamInvite
    team: Team
    event: Event
    leader_name: str
    members: int
    member_initials: tuple[tuple[str, bool], ...] = ()
    """``(initials, is_leader)`` per member, leader first: no names before sign-in."""


async def _usable_invite(
    db: AsyncSession, token: str, now: datetime, *, for_update: bool = False
) -> TeamInvite:
    query = select(TeamInvite).where(TeamInvite.token_hash == token_hash(token))
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    invite = (await db.execute(query)).scalar_one_or_none()
    if (
        invite is None
        or invite.revoked_at is not None
        or invite.used_at is not None
        or invite.expires_at <= now
    ):
        raise _invite_invalid()
    return invite


async def preview_invite(db: AsyncSession, token: str, now: datetime) -> InvitePreview:
    """What an invite is for, so the page can say so before anyone signs in."""
    invite = await _usable_invite(db, token, now)
    team = await db.get(Team, invite.team_id)
    if team is None or team.status == TeamStatus.WITHDRAWN.value:
        raise _invite_invalid()
    event = await event_of(db, team)
    if not registration_open(event, now):
        raise _closed(event)
    if team.status == TeamStatus.REJECTED.value:
        raise _rejected()
    leader = await db.get(User, team.leader_user_id)
    people = await members_of(db, team.id)
    return InvitePreview(
        invite=invite,
        team=team,
        event=event,
        leader_name=leader.display_name if leader else "",
        members=len(people),
        member_initials=tuple(
            (initials_of(p.display_name), p.role is MemberRole.LEADER) for p in people
        ),
    )


def _normalised(email: str) -> str:
    try:
        return normalise_email(email)
    except InvalidEmailError:  # an account's address is always valid; never match on junk
        return ""


async def _close_open_invites(
    db: AsyncSession, team_id: uuid.UUID, address: str, now: datetime
) -> list[uuid.UUID]:
    """Revoke open email invites to ``address`` for the team. Returns their ids."""
    if not address:
        return []
    ids = (
        (
            await db.execute(
                update(TeamInvite)
                .where(
                    TeamInvite.team_id == team_id,
                    TeamInvite.kind == InviteKind.EMAIL.value,
                    TeamInvite.email == address,
                    TeamInvite.used_at.is_(None),
                    TeamInvite.revoked_at.is_(None),
                )
                .values(revoked_at=now)
                .returning(TeamInvite.id)
            )
        )
        .scalars()
        .all()
    )
    return list(ids)


async def accept_invite(
    db: AsyncSession, token: str, *, user_id: uuid.UUID, user_email: str, now: datetime
) -> tuple[Team, bool]:
    """Join the invite's team. Returns the team and whether this request added the person
    (``False`` if they were already on it). Does not commit.

    The team row is locked before the size is counted, so two people accepting the last place
    at the same moment can't both get it.
    """
    found = await _usable_invite(db, token, now)
    team, event = await lock_live_team(db, found.team_id)
    invite = await _usable_invite(db, token, now, for_update=True)  # re-check under the lock
    address = _normalised(user_email)
    if invite.kind == InviteKind.EMAIL.value and invite.email != address:
        raise TeamError(
            "invite_wrong_account",
            f"This invite was sent to {mask_email(invite.email or '')}. Sign in with that "
            "address to accept it, or ask your team leader to invite the address you use.",
        )
    if not registration_open(event, now):
        raise _closed(event)
    if await membership_of(db, team.id, user_id) is not None:
        stale = await _close_open_invites(db, team.id, address, now)
        if stale:
            await audit.record(
                db,
                actor=audit.Actor.user(user_id),
                action="team.invite_revoked",
                target_type="team",
                target_id=team.id,
                **_audit_team(team),
                details={"reason": "already_member", "invite_ids": stale},
            )
        return team, False
    await _already_on_team(db, event, user_id)
    if team.status == TeamStatus.REJECTED.value:
        raise _rejected()
    if await member_count(db, team.id) >= event.max_team_size:
        raise _team_full(event)
    db.add(
        Membership(
            team_id=team.id,
            event_id=event.id,
            user_id=user_id,
            role=MemberRole.MEMBER.value,
            is_builder=False,
        )
    )
    if invite.kind == InviteKind.EMAIL.value:
        invite.used_at = now
        invite.used_by_user_id = user_id
    await _flush_membership(db, event, user_id)
    # Any other open email invite to this person for this team has done its job.
    stale = await _close_open_invites(db, team.id, address, now)
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="team.member_joined",
        target_type="user",
        target_id=user_id,
        **_audit_team(team),
        details={"via": invite.kind, "invite_id": invite.id, "revoked_invite_ids": stale},
    )
    return team, True


# --- members (REG-03, REG-05) ---------------------------------------------------------------


async def _member_or_404(db: AsyncSession, team: Team, user_id: uuid.UUID) -> Membership:
    membership = await membership_of(db, team.id, user_id)
    if membership is None:
        raise TeamError("not_found", "That person isn't on this team.")
    return membership


def _leader_only() -> TeamError:
    return TeamError("forbidden", "Only the team leader can do this.")


async def set_builder(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    target_user_id: uuid.UUID,
    is_builder: bool,
    actor_id: uuid.UUID,
    now: datetime,
) -> bool:
    """Mark someone as a builder or a participant. Members change their own flag; the leader
    changes anyone's. Returns whether anything changed. Does not commit."""
    team, event = await lock_live_team(db, team_id, actor_id=actor_id)
    actor = await membership_of(db, team.id, actor_id)
    if actor is None:
        raise TeamError("not_found", "We can't find that team.")
    if actor_id != target_user_id and actor.role != MemberRole.LEADER.value:
        raise TeamError(
            "forbidden",
            "You can change your own builder setting. The team leader can change anyone's.",
        )
    if not registration_open(event, now):
        raise _closed(event)
    target = await _member_or_404(db, team, target_user_id)
    if target.is_builder == is_builder:
        return False
    target.is_builder = is_builder
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.member_updated",
        target_type="user",
        target_id=target_user_id,
        **_audit_team(team),
        details={"is_builder": {"from": not is_builder, "to": is_builder}},
    )
    await emit_team_event(
        db, "team.builder_changed", team, {"user_id": target_user_id, "is_builder": is_builder}
    )
    await db.flush()
    return True


async def transfer_leadership(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    new_leader_id: uuid.UUID,
    actor_id: uuid.UUID,
    now: datetime,
) -> None:
    """Hand the team to another member (REG-05). Does not commit."""
    team, event = await lock_live_team(db, team_id, actor_id=actor_id)
    if team.leader_user_id != actor_id:
        raise _leader_only()
    if now >= event.ends_at:
        raise TeamError("event_ended", f"{event.name} has ended, so the team can't change.")
    if new_leader_id == actor_id:
        raise TeamError("already_leader", "You're already the team leader.")
    old = await _member_or_404(db, team, actor_id)
    new = await _member_or_404(db, team, new_leader_id)
    old.role = MemberRole.MEMBER.value
    await db.flush()  # one leader per team is a unique index: step down first
    new.role = MemberRole.LEADER.value
    team.leader_user_id = new_leader_id
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.leader_transferred",
        target_type="team",
        target_id=team.id,
        **_audit_team(team),
        details={"from_user_id": actor_id, "to_user_id": new_leader_id},
    )
    await db.flush()


async def remove_member(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    target_user_id: uuid.UUID,
    actor_id: uuid.UUID,
    now: datetime,
    ttl_hours: int,
) -> tuple[TeamInvite, str] | None:
    """Leave the team (``target`` is yourself) or, as the leader, remove someone. The leader
    can't leave: they hand over leadership or withdraw the team. Does not commit.

    Removing someone replaces the team's live join link, so they can't use it to come back.
    Returns the new link and its token (shown to the leader once), or ``None``.
    """
    team, event = await lock_live_team(db, team_id, actor_id=actor_id)
    actor = await membership_of(db, team.id, actor_id)
    if actor is None:
        raise TeamError("not_found", "We can't find that team.")
    leaving = actor_id == target_user_id
    if not leaving and actor.role != MemberRole.LEADER.value:
        raise _leader_only()
    if not registration_open(event, now):
        raise _closed(event)
    target = await _member_or_404(db, team, target_user_id)
    if target.role == MemberRole.LEADER.value:
        raise TeamError(
            "leader_cannot_leave",
            "The team leader can't leave. Make someone else the leader first, or withdraw "
            "the team.",
        )
    await db.delete(target)
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.member_left" if leaving else "team.member_removed",
        target_type="user",
        target_id=target_user_id,
        **_audit_team(team),
        details={"was_builder": target.is_builder},
    )
    await emit_team_event(
        db,
        "team.member_left" if leaving else "team.member_removed",
        team,
        {"user_id": target_user_id, "was_builder": target.is_builder},
    )
    await db.flush()
    if leaving:
        return None
    live = await db.scalar(
        select(TeamInvite.id).where(
            TeamInvite.team_id == team.id,
            TeamInvite.kind == InviteKind.LINK.value,
            TeamInvite.revoked_at.is_(None),
        )
    )
    if live is None:
        return None
    link, token, replaced = await _new_join_link(
        db, team, event, actor_id=actor_id, now=now, ttl_hours=ttl_hours
    )
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.join_link_created",
        target_type="team_invite",
        target_id=link.id,
        **_audit_team(team),
        details={
            "expires_at": link.expires_at,
            "replaced_invite_ids": replaced,
            "reason": "member_removed",
        },
    )
    return link, token


@dataclass(frozen=True)
class Withdrawal:
    team: Team
    event: Event
    notify: Sequence[str]
    """Addresses of the members to tell (everyone but the leader who withdrew)."""


async def withdraw_team(
    db: AsyncSession, team_id: uuid.UUID, *, actor_id: uuid.UUID, now: datetime
) -> Withdrawal:
    """Withdraw the team before the event (REG-06). Everyone leaves it, every invite stops
    working and the team keeps its row as *withdrawn*. Does not commit.

    Emits ``team.withdrawn``: provisioned resources (E06, E07) follow the team's status per
    the close policy.
    """
    team, event = await lock_live_team(db, team_id, actor_id=actor_id)
    if team.leader_user_id != actor_id:
        raise _leader_only()
    if not registration_open(event, now):
        raise TeamError(
            "registration_closed",
            f"{event.name} has started, so the team can't be withdrawn any more. "
            "Ask your event manager for help.",
        )
    rows = await db.execute(
        select(Membership, User.email)
        .join(User, User.id == Membership.user_id)
        .where(Membership.team_id == team.id)
    )
    members = rows.all()
    notify = [email for m, email in members if m.user_id != actor_id]
    revoked = (
        (
            await db.execute(
                update(TeamInvite)
                .where(
                    TeamInvite.team_id == team.id,
                    TeamInvite.revoked_at.is_(None),
                    TeamInvite.used_at.is_(None),
                )
                .values(revoked_at=now)
                .returning(TeamInvite.id)
            )
        )
        .scalars()
        .all()
    )
    for membership, _ in members:
        await db.delete(membership)
    previous = team.status
    team.status = TeamStatus.WITHDRAWN.value
    team.withdrawn_at = now
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.withdrawn",
        target_type="team",
        target_id=team.id,
        **_audit_team(team),
        details={
            "previous_status": previous,
            "member_user_ids": [m.user_id for m, _ in members],
            "revoked_invite_ids": list(revoked),
            "members_notified": len(notify),
        },
    )
    # Anything an approval set in motion (builder tokens, namespace...) reacts to this.
    await emit_team_event(
        db,
        "team.withdrawn",
        team,
        {
            "previous_status": previous,
            "member_user_ids": [m.user_id for m, _ in members],
            "builder_user_ids": [m.user_id for m, _ in members if m.is_builder],
        },
    )
    await db.flush()
    return Withdrawal(team=team, event=event, notify=notify)
