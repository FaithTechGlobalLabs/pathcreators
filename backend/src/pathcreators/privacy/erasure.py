"""Delete a member's account (NFR-11: delete). See ``README.md`` for what remains and why.

``delete_account`` does it in the caller's transaction (it never commits):

1. **Guards** (``deletion_blockers``). Someone with a granted role (admin, event manager) or
   who leads a team that still has other members before its event ends must hand over first;
   the only member of a team that hasn't started must withdraw it. The checks run again under
   the team row locks, so a handover can't slip in between.
2. **Leave every team** through the teams feature's leave path (``remove_member``), which
   audits, emits ``team.member_left`` and so revokes builder tokens and takes repository access
   away (outbox subscribers). Once the event has started that path refuses, so the same
   effects are written directly: the membership goes, the same audit action and the same
   domain event. The intake goes with the membership (foreign key).
3. **Remove what isn't keyed on the user id:** email invites and sign-in emails sent to the
   person's addresses, handled domain events whose payload names them, and anything a feature
   erases through ``personal_data_source(erase=...)``. Domain events still waiting (the leaves
   just emitted) name the pseudonym instead of the person (step 5), so subscribers still act.
4. **Audit** ``account.deleted`` (counts only).
5. **Replace the account with a placeholder.** A "Deleted account" row with a fresh random id
   (the *pseudonym*), no email, no identity, disabled. References that must outlive the person
   point at it: a team's ``leader_user_id`` (``RESTRICT``: the team records who led it) and the
   repository invitations still being taken away on GitHub (the sync deletes them once access
   is gone). Then the ``users`` row is deleted and Postgres applies every other foreign key:
   sessions, identities, builder tokens, device approvals and reminders are deleted (``CASCADE``);
   "created by" columns become NULL (``SET NULL``).
6. **Pseudonymise the audit log** (``privacy_pseudonymise_audit``, migration ``0141565d72c4``):
   in every entry by or about the person, including step 4's, their user actor, user target and
   person keys in the details now name the pseudonym, and GitHub ids or logins read
   ``[removed]``. The entries stay: they are the accountability record (who approved a team,
   who removed whom) and the app can't delete them. The function only works after
   ``privacy_begin_erasure`` (called first, right after the guards) in the same transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Column,
    ColumnElement,
    Table,
    Text,
    cast,
    delete,
    func,
    literal_column,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.base import Base
from pathcreators.db.registry import import_all_models
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.decisions import emit_team_event
from pathcreators.domain.teams.models import MemberRole, Membership, Team, TeamInvite, TeamStatus
from pathcreators.domain.teams.service import (
    get_team,
    member_count,
    registration_open,
    remove_member,
)
from pathcreators.domain.teams.settings import TeamSettings
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import grants_of
from pathcreators.outbox.models import OutboxEvent
from pathcreators.privacy.export import AccountNotFoundError, addresses_of
from pathcreators.privacy.registry import load_personal_data, sources
from pathcreators.security.auth.models import SignInChallenge
from pathcreators.security.device.models import BuilderToken
from pathcreators.settings import get_settings

DELETED_EMAIL = "deleted-account@pathcreators.invalid"
"""The placeholder's address: ``.invalid`` can never receive mail (RFC 2606). Also fixed in
migration ``0141565d72c4``."""
DELETED_NAME = "Deleted account"

JSON_NULL: ColumnElement[Any] = literal_column("'null'::jsonb")

PAYLOAD_IDENTIFIERS = ("github_user_id", "previous_github_user_id")
"""Domain-event payload keys that identify a person outside PathCreators (E07.S6's
``intake.github_*`` events)."""

KEEP_POINTING = frozenset({("team_repo_collaborators", "user_id")})
"""``SET NULL`` references moved to the placeholder instead: the repository sync still has to
take this GitHub account's access away, and deletes the row when it has."""


@dataclass(frozen=True)
class Blocker:
    code: str
    message: str
    """Plain words for the member (the CLI shows them to the admin too)."""
    team_id: uuid.UUID | None = None


class DeletionBlockedError(Exception):
    def __init__(self, blockers: list[Blocker]) -> None:
        super().__init__("; ".join(b.message for b in blockers))
        self.blockers = blockers


@dataclass(frozen=True)
class Deletion:
    pseudonym: uuid.UUID
    """The placeholder's id: what the audit log names instead of the person."""
    counts: dict[str, int] = field(default_factory=dict)


def is_placeholder(user: User) -> bool:
    return user.email == DELETED_EMAIL and user.display_name == DELETED_NAME


async def deletion_blockers(
    db: AsyncSession, user_id: uuid.UUID, *, now: datetime, lock: bool = False
) -> list[Blocker]:
    """What must happen before this account can be deleted (empty: nothing). ``lock`` locks
    the rows of the teams they lead until the transaction ends."""
    blockers: list[Blocker] = []
    roles = {g.role for g in await grants_of(db, user_id)}
    if Role.ADMIN in roles:
        blockers.append(
            Blocker(
                "admin_role",
                "You're a FaithTech admin. Another admin needs to take your admin role away "
                "first, so PathCreators always has someone in charge.",
            )
        )
    if Role.EVENT_MANAGER in roles:
        blockers.append(
            Blocker(
                "event_manager_role",
                "You're an event manager. Ask a FaithTech admin to hand your events to someone "
                "else and remove your event-manager role first.",
            )
        )
    led = await db.execute(
        select(Team, Event)
        .join(Membership, Membership.team_id == Team.id)
        .join(Event, Event.id == Team.event_id)
        .where(Membership.user_id == user_id, Membership.role == MemberRole.LEADER.value)
        .order_by(Event.starts_at, Team.name)
    )
    for team, event in led.all():
        if now >= event.ends_at:
            continue  # nothing left to lead: the team keeps a placeholder as its leader
        if lock:
            await get_team(db, team.id, for_update=True)
        if await member_count(db, team.id) > 1:
            blockers.append(
                Blocker(
                    "leads_team",
                    f"You lead {team.name}. Make someone else the team leader on the team "
                    "page first, then delete your account.",
                    team.id,
                )
            )
        elif registration_open(event, now):
            blockers.append(
                Blocker(
                    "only_member",
                    f"You're the only member of {team.name}. Withdraw the team on the team page "
                    "first, then delete your account.",
                    team.id,
                )
            )
    return blockers


async def _leave_teams(
    db: AsyncSession, user_id: uuid.UUID, actor: audit.Actor, now: datetime
) -> int:
    rows = await db.execute(
        select(Membership, Team, Event)
        .join(Team, Team.id == Membership.team_id)
        .join(Event, Event.id == Membership.event_id)
        .where(Membership.user_id == user_id)
        .order_by(Event.starts_at)
    )
    ttl = get_settings(TeamSettings).teams_join_link_ttl_hours
    left = 0
    for membership, team, event in rows.all():
        can_leave = (
            membership.role == MemberRole.MEMBER.value
            and registration_open(event, now)
            and team.status != TeamStatus.WITHDRAWN.value
        )
        if can_leave:
            # The teams feature's own leave path: audit, team.member_left, intake deleted.
            await remove_member(
                db, team.id, target_user_id=user_id, actor_id=user_id, now=now, ttl_hours=ttl
            )
        else:
            # After the start (or as a leader whose event ended) leaving is closed to members;
            # the account still goes, with the same audit action and domain event.
            await get_team(db, team.id, for_update=True)
            await db.delete(membership)
            await audit.record(
                db,
                actor=actor,
                action="team.member_left",
                target_type="user",
                target_id=user_id,
                event_id=team.event_id,
                team_id=team.id,
                details={
                    "was_builder": membership.is_builder,
                    "role": membership.role,
                    "reason": "account_deleted",
                },
            )
            await emit_team_event(
                db,
                "team.member_left",
                team,
                {"user_id": user_id, "was_builder": membership.is_builder},
            )
            await db.flush()
        left += 1
    return left


def _user_references() -> Iterator[tuple[Table, Column[uuid.UUID], str]]:
    """Every column with a foreign key to ``users.id``, with its ``ON DELETE`` action."""
    import_all_models()
    users_id = Base.metadata.tables["users"].c.id
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            if fk.column is users_id:
                yield table, fk.parent, (fk.ondelete or "NO ACTION").upper()


async def _point_at_placeholder(
    db: AsyncSession, user_id: uuid.UUID, placeholder: uuid.UUID
) -> int:
    moved = 0
    for table, column, on_delete in _user_references():
        keep = (table.name, column.name) in KEEP_POINTING
        if on_delete in {"RESTRICT", "NO ACTION"} or keep:
            result = await db.execute(
                update(table).where(column == user_id).values({column.name: placeholder})
            )
            moved += int(getattr(result, "rowcount", 0) or 0)
    return moved


async def _domain_events(db: AsyncSession, user_id: uuid.UUID, pseudonym: uuid.UUID) -> int:
    """Handled events that name the person are deleted. Waiting ones (the leaves just emitted,
    anything still retrying) are kept, naming the pseudonym instead: their subscribers find the
    rows that point at the placeholder (repository invitations), and the rest is already gone.
    GitHub ids in them become null: the person has left every team, so the repository sync takes
    every account of theirs away whatever the event said."""
    await db.flush()
    mentions = func.strpos(cast(OutboxEvent.payload, Text), str(user_id)) > 0
    handled = await db.execute(
        delete(OutboxEvent)
        .where(OutboxEvent.dispatched_at.is_not(None), mentions)
        .returning(OutboxEvent.id)
    )
    waiting = await db.execute(
        update(OutboxEvent)
        .where(OutboxEvent.dispatched_at.is_(None), mentions)
        .values(
            payload=cast(
                func.replace(cast(OutboxEvent.payload, Text), str(user_id), str(pseudonym)), JSONB
            )
        )
        .returning(OutboxEvent.id)
        .execution_options(synchronize_session=False)
    )
    rewritten = [row.id for row in waiting.all()]
    for key in PAYLOAD_IDENTIFIERS:
        await db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id.in_(rewritten),
                func.jsonb_exists(OutboxEvent.payload, key),
            )
            .values(payload=func.jsonb_set(OutboxEvent.payload, [key], JSON_NULL))
            .execution_options(synchronize_session=False)
        )
    return len(handled.all())


async def delete_account(
    db: AsyncSession, user_id: uuid.UUID, *, now: datetime, by: audit.Actor | None = None
) -> Deletion:
    """Delete the account (see the module docstring). ``by`` is who asked: ``None`` for the
    member themselves, otherwise an admin (``audit.Actor``). Raises ``AccountNotFoundError``
    or ``DeletionBlockedError``. Does not commit."""
    user = (
        await db.execute(select(User).where(User.id == user_id).with_for_update())
    ).scalar_one_or_none()
    if user is None or is_placeholder(user):
        raise AccountNotFoundError(str(user_id))
    blockers = await deletion_blockers(db, user_id, now=now, lock=True)
    if blockers:
        raise DeletionBlockedError(blockers)
    # The database's own check (no role, none in the audit history) and the proof, for
    # privacy_pseudonymise_audit below, that this transaction is deleting this account.
    await db.execute(text("SELECT public.privacy_begin_erasure(:subject)"), {"subject": user_id})
    actor = by or audit.Actor.user(user_id)
    addresses = await addresses_of(db, user)
    pseudonym = uuid.uuid4()

    counts = {"memberships_left": await _leave_teams(db, user_id, actor, now)}
    counts["builder_tokens"] = int(
        await db.scalar(
            select(func.count()).select_from(BuilderToken).where(BuilderToken.user_id == user_id)
        )
        or 0
    )
    counts["invites"] = len(
        (
            await db.execute(
                delete(TeamInvite)
                .where(func.lower(TeamInvite.email).in_(addresses))
                .returning(TeamInvite.id)
            )
        ).all()
    )
    counts["sign_in_emails"] = len(
        (
            await db.execute(
                delete(SignInChallenge)
                .where(func.lower(SignInChallenge.email).in_(addresses))
                .returning(SignInChallenge.id)
            )
        ).all()
    )
    counts["domain_events"] = await _domain_events(db, user_id, pseudonym)
    load_personal_data()
    for source in sources.all():
        if source.erase is not None:
            counts[f"other:{source.name}"] = await source.erase(db, user_id)

    await audit.record(
        db,
        actor=actor,
        action="account.deleted",
        target_type="user",
        target_id=user_id,
        details={"initiated_by": "self" if by is None else "admin", **counts},
    )
    db.add(User(id=pseudonym, email=DELETED_EMAIL, display_name=DELETED_NAME, disabled_at=now))
    await db.flush()
    counts["references_kept"] = await _point_at_placeholder(db, user_id, pseudonym)
    db.expunge(user)
    await db.execute(delete(User).where(User.id == user_id))
    counts["audit_entries"] = int(
        await db.scalar(
            text("SELECT public.privacy_pseudonymise_audit(:subject, :pseudonym)"),
            {"subject": user_id, "pseudonym": pseudonym},
        )
        or 0
    )
    return Deletion(pseudonym=pseudonym, counts=counts)
