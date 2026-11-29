"""A member's personal data, as one JSON document (NFR-11: export).

What it holds, section by section: the account, its sign-in identities, granted roles, open
sessions (never a token), team memberships, intake answers (support needs included: they are
the member's own words), the GitHub link (the intake's username and id, and repository
invitations), builder sign-ins (device names, never a token), intake reminders sent, email
invites sent to the member's addresses, audit entries about the member, and any section a
feature adds with ``personal_data_source(name, export=...)``.

Audit entries are those the member did, or that name them as the user target or under a person
key in their details. Every other user id in them (who acted, the target, ``*_user_id`` keys at
any depth) reads ``you`` or ``another member``, never another person's id.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.audit.models import AuditEvent
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake_summary.models import IntakeReminder
from pathcreators.domain.teams.models import InviteKind, Membership, Team, TeamInvite
from pathcreators.domain.users.models import RoleGrant, User, UserIdentity
from pathcreators.privacy.registry import load_personal_data, sources
from pathcreators.security.auth.models import AuthSession
from pathcreators.security.device.models import BuilderToken
from pathcreators.team_repos.models import TeamRepoCollaborator, TeamRepository

FORMAT = "pathcreators.personal-data/1"


class AccountNotFoundError(LookupError):
    pass


def jsonable(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return jsonable(value.value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [jsonable(v) for v in value]
    return str(value)


async def addresses_of(db: AsyncSession, user: User) -> list[str]:
    """Every address the person signs in or is written to with (normalised, lower case)."""
    rows = await db.scalars(select(UserIdentity.email).where(UserIdentity.user_id == user.id))
    return sorted({user.email.lower(), *(e.lower() for e in rows.all())})


async def _identities(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(UserIdentity)
        .where(UserIdentity.user_id == user_id)
        .order_by(UserIdentity.created_at)
    )
    return [
        {
            "issuer": i.issuer,
            "email": i.email,
            "email_verified": i.email_verified,
            "created_at": i.created_at,
            "last_used_at": i.last_used_at,
        }
        for i in rows.all()
    ]


async def _roles(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(RoleGrant).where(RoleGrant.user_id == user_id).order_by(RoleGrant.granted_at)
    )
    return [
        {"role": g.role, "event_id": g.event_id, "granted_at": g.granted_at} for g in rows.all()
    ]


async def _sessions(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(AuthSession).where(AuthSession.user_id == user_id).order_by(AuthSession.created_at)
    )
    return [
        {
            "signed_in_with": s.issuer,
            "created_at": s.created_at,
            "last_seen_at": s.last_seen_at,
            "expires_at": s.expires_at,
        }
        for s in rows.all()
    ]


async def _memberships_and_intake(
    db: AsyncSession, user_id: uuid.UUID
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    rows = await db.execute(
        select(Membership, Team, Event, Intake)
        .join(Team, Team.id == Membership.team_id)
        .join(Event, Event.id == Membership.event_id)
        .outerjoin(Intake, Intake.membership_id == Membership.id)
        .where(Membership.user_id == user_id)
        .order_by(Event.starts_at)
    )
    memberships, intakes, github = [], [], []
    for m, team, event, intake in rows.all():
        memberships.append(
            {
                "team_id": team.id,
                "team_name": team.name,
                "team_status": team.status,
                "event_id": event.id,
                "event_name": event.name,
                "role": m.role,
                "is_builder": m.is_builder,
                "joined_at": m.joined_at,
            }
        )
        if intake is None:
            continue
        intakes.append(
            {
                "team_id": team.id,
                "skill_level": intake.skill_level,
                "roles": list(intake.roles),
                "device_os": intake.device_os,
                "needs": intake.needs,
                "updated_at": intake.updated_at,
            }
        )
        if intake.github_username is not None:
            github.append(
                {
                    "source": "intake",
                    "team_id": team.id,
                    "github_username": intake.github_username,
                    "github_user_id": intake.github_user_id,
                    "verified": intake.github_verified,
                    "avatar_url": intake.github_avatar_url,
                    "checked_at": intake.github_checked_at,
                }
            )
    return memberships, intakes, github


async def _repository_access(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(TeamRepoCollaborator, TeamRepository)
        .join(TeamRepository, TeamRepository.id == TeamRepoCollaborator.repository_id)
        .where(TeamRepoCollaborator.user_id == user_id)
        .order_by(TeamRepoCollaborator.created_at)
    )
    return [
        {
            "source": "repository",
            "team_id": repo.team_id,
            "repository": repo.full_name or repo.name,
            "github_user_id": c.github_user_id,
            "github_login": c.github_login,
            "status": c.status,
            "invited_at": c.invited_at,
            "accepted_at": c.accepted_at,
            "accepted_login": c.accepted_login,
        }
        for c, repo in rows.all()
    ]


async def _builder_sign_ins(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(BuilderToken)
        .where(BuilderToken.user_id == user_id)
        .order_by(BuilderToken.created_at)
    )
    return [
        {
            "team_id": t.team_id,
            "event_id": t.event_id,
            "client": t.client_name,
            "device_name": t.device_name,
            "created_at": t.created_at,
            "expires_at": t.expires_at,
            "revoked_at": t.revoked_at,
            "revoked_reason": t.revoked_reason,
        }
        for t in rows.all()
    ]


async def _reminders(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(IntakeReminder)
        .where(IntakeReminder.user_id == user_id)
        .order_by(IntakeReminder.created_at)
    )
    return [
        {
            "event_id": r.event_id,
            "team_id": r.team_id,
            "days_before": r.days_before,
            "asked_for": list(r.missing),
            "status": r.status,
            "sent_at": r.sent_at,
        }
        for r in rows.all()
    ]


async def _invites(db: AsyncSession, addresses: list[str]) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(TeamInvite)
        .where(
            TeamInvite.kind == InviteKind.EMAIL.value,
            func.lower(TeamInvite.email).in_(addresses),
        )
        .order_by(TeamInvite.created_at)
    )
    return [
        {
            "team_id": i.team_id,
            "sent_to": i.email,
            "created_at": i.created_at,
            "expires_at": i.expires_at,
            "used_at": i.used_at,
            "revoked_at": i.revoked_at,
        }
        for i in rows.all()
    ]


PERSON_KEYS = ("user_id", "from_user_id", "to_user_id", "decided_by_user_id")
"""Audit ``details`` keys that hold one user id, as features write them today."""
PERSON_LIST_KEYS = ("member_user_ids", "builder_user_ids")
"""Audit ``details`` keys that hold a list of user ids."""
_PERSON_KEY = re.compile(r"(^|_)user_ids?$")
YOU, SOMEONE = "you", "another member"


def is_person_key(key: str) -> bool:
    """A key whose value names PathCreators users (``user_id``, ``*_user_id(s)``, ``actor``),
    not a GitHub account (``github_user_id``)."""
    return key == "actor" or (bool(_PERSON_KEY.search(key)) and not key.startswith("github"))


def mentions(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Audit entries by or about ``user_id``: as the user actor, the user target, or under a
    known person key in the details. Each is an index lookup (``actor_user_id``, the target
    index, and containment on the GIN index over ``details``), never a scan of the log."""
    me = str(user_id)
    in_details = [AuditEvent.details.contains({key: me}) for key in PERSON_KEYS]
    in_details += [AuditEvent.details.contains({key: [me]}) for key in PERSON_LIST_KEYS]
    return or_(
        AuditEvent.actor_user_id == user_id,
        and_(AuditEvent.target_type == "user", AuditEvent.target_id == me),
        *in_details,
    )


def neutralise(value: Any, me: str, *, person: bool = False) -> Any:
    """Details as the member may see them: ids of users under person keys become ``you`` or
    ``another member`` (at any depth); everything else is kept."""
    if isinstance(value, dict):
        return {k: neutralise(v, me, person=is_person_key(str(k))) for k, v in value.items()}
    if isinstance(value, list):
        return [neutralise(v, me, person=person) for v in value]
    if person and isinstance(value, str):
        return YOU if value == me else SOMEONE
    return value


async def _audit(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(select(AuditEvent).where(mentions(user_id)).order_by(AuditEvent.seq))
    me = str(user_id)

    def actor(e: AuditEvent) -> str:
        if e.actor_type == "system":
            return f"system: {e.actor_name}"
        return YOU if e.actor_user_id == user_id else SOMEONE

    def target(e: AuditEvent) -> str | None:
        if e.target_type != "user" or e.target_id is None:
            return e.target_id
        return YOU if e.target_id == me else SOMEONE

    return [
        {
            "at": e.at,
            "action": e.action,
            "by": actor(e),
            "target_type": e.target_type,
            "target_id": target(e),
            "event_id": e.event_id,
            "team_id": e.team_id,
            "details": neutralise(e.details, me),
        }
        for e in rows.all()
    ]


async def build_export(db: AsyncSession, user_id: uuid.UUID, *, now: datetime) -> dict[str, Any]:
    """Everything PathCreators holds about the person, JSON-ready. Read-only."""
    user = await db.get(User, user_id)
    if user is None:
        raise AccountNotFoundError(str(user_id))
    addresses = await addresses_of(db, user)
    memberships, intakes, github = await _memberships_and_intake(db, user_id)
    load_personal_data()
    other: dict[str, Any] = {}
    for source in sources.all():
        if source.export is not None:
            other[source.name] = await source.export(db, user_id)
    document = {
        "format": FORMAT,
        "exported_at": now,
        "account": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "created_at": user.created_at,
            "last_sign_in_at": user.last_sign_in_at,
            "disabled_at": user.disabled_at,
        },
        "sign_in_identities": await _identities(db, user_id),
        "granted_roles": await _roles(db, user_id),
        "sessions": await _sessions(db, user_id),
        "memberships": memberships,
        "intake": intakes,
        "github": github + await _repository_access(db, user_id),
        "builder_sign_ins": await _builder_sign_ins(db, user_id),
        "intake_reminders": await _reminders(db, user_id),
        "email_invites": await _invites(db, addresses),
        "audit_entries": await _audit(db, user_id),
        "other": other,
    }
    result: dict[str, Any] = jsonable(document)
    return result
