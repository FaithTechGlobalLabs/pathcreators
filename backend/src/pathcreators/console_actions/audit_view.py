"""The audit log as the console shows it (OPS-03, NFR-12): scoped, filtered, with names.

**Who sees what.** FaithTech admins see every entry. Event managers see the entries of the
events they manage: a manager of every event sees every entry that belongs to an event (not
platform-wide ones such as credential changes), a manager of some events sees only theirs.
Anyone else gets nothing (the API answers 403). Asking for an event outside your scope is 403.

**Filters**: event, team, actor (``user:<id>`` or ``system:<name>``), action, and a time range
(``since`` inclusive, ``until`` exclusive). Newest first; pages continue ``before`` a ``seq``,
exactly like the audit service's own read API (``domain/audit``), which this complements with
the actor and time filters and the manager scope across events.

**What is shown** is what the audit log stores, plus display names looked up now: the actor's
and a user target's display name (never an email), the team's and the event's name. A deleted
account, whether its row is gone or it is the "Deleted account" placeholder its entries were
pseudonymised to (``privacy/erasure.py``), reads "Deleted account". Details come as stored: the
audit service already removed secrets and email addresses when it wrote them.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.console_actions.errors import ConsoleActionError
from pathcreators.domain.audit.models import AuditEvent
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.privacy.erasure import DELETED_EMAIL, DELETED_NAME
from pathcreators.security.auth.roles import Principal

DELETED_ACCOUNT = DELETED_NAME
_PERSON_KEY = re.compile(r"(^|_)user_ids?$")
"""Detail keys that hold user ids, as the privacy pseudonymisation reads them (never github_*)."""
FACET_LIMIT = 500
_SYSTEM_NAME = re.compile(r"^[a-z][a-z0-9_\-:]{0,63}$")


# --- scope -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class AuditScope:
    """``admin``: everything. Otherwise ``events``: the events managed (``None``: every event)."""

    admin: bool
    events: frozenset[uuid.UUID] | None

    def allows_event(self, event_id: uuid.UUID) -> bool:
        return self.admin or self.events is None or event_id in self.events

    def condition(self) -> ColumnElement[bool]:
        if self.admin:
            return true()
        if self.events is None:
            return AuditEvent.event_id.is_not(None)
        return AuditEvent.event_id.in_(list(self.events))


def scope_of(principal: Principal) -> AuditScope:
    """What ``principal`` may read. Raises ``forbidden`` (403) for someone who manages nothing."""
    if Role.ADMIN in principal.roles:
        return AuditScope(admin=True, events=None)
    if Role.EVENT_MANAGER in principal.roles:
        return AuditScope(admin=False, events=None)
    managed = frozenset(
        g.event_id
        for g in principal.grants
        if g.role is Role.EVENT_MANAGER and g.event_id is not None
    )
    if not managed:
        raise ConsoleActionError(
            "forbidden",
            "Only event managers and FaithTech admins can read the audit log.",
            403,
        )
    return AuditScope(admin=False, events=managed)


# --- filters ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ActorFilter:
    type: Literal["user", "system"]
    user_id: uuid.UUID | None = None
    name: str | None = None


def parse_actor(raw: str) -> ActorFilter:
    """``user:<uuid>`` or ``system:<name>`` (the ``key`` of an actor in the facets)."""
    kind, _, value = raw.partition(":")
    if kind == "user":
        try:
            return ActorFilter(type="user", user_id=uuid.UUID(value))
        except ValueError:
            pass
    elif kind == "system" and _SYSTEM_NAME.match(value):
        return ActorFilter(type="system", name=value)
    message = "Pick someone from the list."
    raise ConsoleActionError("invalid_filter", message, 422, {"actor": message})


@dataclass(frozen=True)
class AuditFilters:
    event_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    actor: ActorFilter | None = None
    action: str | None = None
    since: datetime | None = None
    until: datetime | None = None


def _conditions(scope: AuditScope, f: AuditFilters) -> list[ColumnElement[bool]]:
    """The scope and the filters as WHERE conditions; checks the filters first."""
    if f.event_id is not None and not scope.allows_event(f.event_id):
        raise ConsoleActionError(
            "forbidden", "You can only read the audit log of events you manage.", 403
        )
    if f.since is not None and f.until is not None and f.until <= f.since:
        message = "The end must be after the start."
        raise ConsoleActionError("invalid_filter", message, 422, {"until": message})
    where = [scope.condition()]
    if f.event_id is not None:
        where.append(AuditEvent.event_id == f.event_id)
    if f.team_id is not None:
        where.append(AuditEvent.team_id == f.team_id)
    if f.actor is not None:
        where.append(AuditEvent.actor_type == f.actor.type)
        if f.actor.type == "user":
            where.append(AuditEvent.actor_user_id == f.actor.user_id)
        else:
            where.append(AuditEvent.actor_name == f.actor.name)
    if f.action is not None:
        where.append(AuditEvent.action == f.action)
    if f.since is not None:
        where.append(AuditEvent.at >= f.since)
    if f.until is not None:
        where.append(AuditEvent.at < f.until)
    return where


# --- what the API answers --------------------------------------------------------------------


class ConsoleAuditActorOut(BaseModel):
    key: str = Field(description="Pass as `actor` to filter by this actor")
    type: Literal["user", "system"]
    user_id: uuid.UUID | None
    name: str = Field(description="Display name, the part of the system, or 'Deleted account'")
    deleted: bool = Field(description="The account was deleted (its entries are pseudonymised)")


class ConsoleAuditPersonOut(BaseModel):
    name: str = Field(description="Display name, or 'Deleted account'")
    deleted: bool


class ConsoleAuditEntryOut(BaseModel):
    seq: int
    at: datetime
    actor: ConsoleAuditActorOut
    action: str = Field(examples=["quota.changed"])
    target_type: str
    target_id: str | None
    target_name: str | None = Field(description="A user target's display name, or a team's name")
    target_deleted: bool = Field(description="The user target's account was deleted")
    event_id: uuid.UUID | None
    event_name: str | None
    team_id: uuid.UUID | None
    team_name: str | None
    details: dict[str, Any] = Field(description="As stored: no secrets, no email addresses")
    people: dict[str, ConsoleAuditPersonOut] = Field(
        description="Display names for the user ids under person keys in `details` "
        "(`user_id`, `*_user_id`, `*_user_ids`), for display"
    )


class ConsoleAuditPageOut(BaseModel):
    entries: list[ConsoleAuditEntryOut]
    next_before: int | None = Field(
        description="Pass as `before` to get the next (older) page; null when there is none"
    )


class AuditFacetsOut(BaseModel):
    """Who acted and which actions happened, in your scope (for the filter lists)."""

    scope: Literal["everything", "every_event", "some_events"] = Field(
        description="everything: admins (every entry, platform-wide ones too); every_event: "
        "managers of every event (each event's entries); some_events: the events you manage"
    )
    actors: list[ConsoleAuditActorOut]
    actions: list[str]


@dataclass(frozen=True)
class _Person:
    name: str
    deleted: bool


async def _people(db: AsyncSession, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, _Person]:
    """Display names, and whether each account is deleted. The email is read only to recognise
    the placeholder; it never leaves this function."""
    if not ids:
        return {}
    rows = await db.execute(
        select(User.id, User.display_name, User.email).where(User.id.in_(list(ids)))
    )
    found = {}
    for row in rows:
        placeholder = row.email == DELETED_EMAIL and row.display_name == DELETED_NAME
        found[row.id] = _Person(DELETED_ACCOUNT if placeholder else row.display_name, placeholder)
    return found


def _actor_out(
    actor_type: str,
    user_id: uuid.UUID | None,
    actor_name: str | None,
    people: dict[uuid.UUID, _Person],
) -> ConsoleAuditActorOut:
    if actor_type == "user" and user_id is not None:
        person = people.get(user_id) or _Person(DELETED_ACCOUNT, True)
        return ConsoleAuditActorOut(
            key=f"user:{user_id}",
            type="user",
            user_id=user_id,
            name=person.name,
            deleted=person.deleted,
        )
    name = actor_name or "system"
    return ConsoleAuditActorOut(
        key=f"system:{name}", type="system", user_id=None, name=name, deleted=False
    )


def _uuid(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


async def _names(
    db: AsyncSession, model: type[Team] | type[Event], ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(select(model.id, model.name).where(model.id.in_(list(ids))))
    return {row.id: row.name for row in rows}


def _person_ids(value: Any, key: str = "") -> set[uuid.UUID]:
    """User ids under person keys anywhere in ``value`` (a details object)."""
    found: set[uuid.UUID] = set()
    person = bool(_PERSON_KEY.search(key)) and not key.startswith("github")
    if isinstance(value, dict):
        for k, v in value.items():
            found |= _person_ids(v, str(k))
    elif isinstance(value, list):
        for item in value:
            found |= _person_ids(item, key)
    elif person and isinstance(value, str) and (parsed := _uuid(value)) is not None:
        found.add(parsed)
    return found


async def entries_out(
    db: AsyncSession, entries: Sequence[AuditEvent]
) -> list[ConsoleAuditEntryOut]:
    user_targets = {
        target
        for e in entries
        if e.target_type == "user" and (target := _uuid(e.target_id)) is not None
    }
    team_targets = {
        target
        for e in entries
        if e.target_type == "team" and (target := _uuid(e.target_id)) is not None
    }
    actors = {e.actor_user_id for e in entries if e.actor_user_id is not None}
    in_details = {e.seq: _person_ids(e.details) for e in entries}
    mentioned = set().union(*in_details.values()) if in_details else set()
    people = await _people(db, actors | user_targets | mentioned)

    def person(user_id: uuid.UUID) -> _Person:
        return people.get(user_id) or _Person(DELETED_ACCOUNT, True)

    teams = await _names(db, Team, {e.team_id for e in entries if e.team_id} | team_targets)
    events = await _names(db, Event, {e.event_id for e in entries if e.event_id})

    def target_name(entry: AuditEvent) -> str | None:
        target = _uuid(entry.target_id)
        if target is None:
            return None
        if entry.target_type == "user":
            return person(target).name
        if entry.target_type == "team":
            return teams.get(target)
        return None

    return [
        ConsoleAuditEntryOut(
            seq=e.seq,
            at=e.at,
            actor=_actor_out(e.actor_type, e.actor_user_id, e.actor_name, people),
            action=e.action,
            target_type=e.target_type,
            target_id=e.target_id,
            target_name=target_name(e),
            target_deleted=(
                e.target_type == "user"
                and (target := _uuid(e.target_id)) is not None
                and person(target).deleted
            ),
            event_id=e.event_id,
            event_name=events.get(e.event_id) if e.event_id else None,
            team_id=e.team_id,
            team_name=teams.get(e.team_id) if e.team_id else None,
            details=e.details,
            people={
                str(uid): ConsoleAuditPersonOut(name=person(uid).name, deleted=person(uid).deleted)
                for uid in sorted(in_details[e.seq], key=str)
            },
        )
        for e in entries
    ]


async def read_page(
    db: AsyncSession,
    scope: AuditScope,
    filters: AuditFilters,
    *,
    before: int | None = None,
    limit: int = 50,
) -> ConsoleAuditPageOut:
    query = select(AuditEvent).where(*_conditions(scope, filters))
    if before is not None:
        query = query.where(AuditEvent.seq < before)
    query = query.order_by(AuditEvent.seq.desc()).limit(limit)
    entries = list((await db.execute(query)).scalars().all())
    return ConsoleAuditPageOut(
        entries=await entries_out(db, entries),
        next_before=entries[-1].seq if entries and len(entries) == limit else None,
    )


async def read_facets(
    db: AsyncSession, scope: AuditScope, *, event_id: uuid.UUID | None = None
) -> AuditFacetsOut:
    where = _conditions(scope, AuditFilters(event_id=event_id))
    actor_rows = (
        await db.execute(
            select(AuditEvent.actor_type, AuditEvent.actor_user_id, AuditEvent.actor_name)
            .where(*where)
            .distinct()
            .limit(FACET_LIMIT)
        )
    ).all()
    actions = (
        await db.scalars(
            select(AuditEvent.action)
            .where(*where)
            .distinct()
            .order_by(AuditEvent.action)
            .limit(FACET_LIMIT)
        )
    ).all()
    people = await _people(db, {r.actor_user_id for r in actor_rows if r.actor_user_id})
    actors = {
        actor.key: actor
        for actor in (
            _actor_out(r.actor_type, r.actor_user_id, r.actor_name, people) for r in actor_rows
        )
    }
    ordered = sorted(
        actors.values(), key=lambda a: (a.type != "user", a.deleted, a.name.lower(), a.key)
    )
    label = (
        "everything" if scope.admin else "every_event" if scope.events is None else "some_events"
    )
    return AuditFacetsOut(scope=label, actors=ordered, actions=list(actions))
