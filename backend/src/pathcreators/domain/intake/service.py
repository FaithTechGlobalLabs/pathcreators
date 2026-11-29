"""Who may read and change intakes and project summaries, and what a complete intake is.

Functions here never commit; the API commits. They raise ``IntakeError`` with a stable
``code`` and plain words.

**Who sees what.**

===============================  ==========  ==========  ====================  =========
                                 The member  The leader  The event's managers  Teammates
===============================  ==========  ==========  ====================  =========
A member's intake (excl. needs)  read/edit   read        read                  no
A member's support needs         read/edit   read [1]    read                  no
Intake status of every member    own only    read        read                  no
Project summary                  read        read/edit   read                  read
===============================  ==========  ==========  ====================  =========

[1] While the team is open: pending, approved, or rejected (a rejected team fixes its intake
and asks again, so for intake it behaves exactly like a pending one). Once the team is out of
the event (``withdrawn``) support needs are shown to the event's managers only; the member
still sees their own. The data is purged when the event closes (E13).

Admins count as managers of every event. An event manager of the team's event who is also on
the team gets the manager view (and still has their own intake). Anyone else gets
``not_found``, so team ids reveal nothing.

**When.** Members edit their own intake, and the leader the project summary, while the team is
open and until the event starts (INT-01: "editable until the event starts"), the same moment
team changes stop.

**Audit.** Changing the project summary is audited (who and when, never the text). Intake saves
are not: they are frequent personal answers, and "needs" must never reach the audit log.

**Events.** Saving a GitHub username emits ``intake.github_verified`` (a verified account that is
new or another one) or ``intake.github_unverified`` (a verified account replaced by one GitHub
didn't confirm), in the same transaction (the outbox). The team repository reacts (GIT-04).
Re-saving the login already verified while GitHub can't answer keeps the verified account and
emits nothing.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import DeviceMatrix
from pathcreators.domain.intake.github import (
    GitHubNotice,
    GitHubResolution,
    GitHubState,
    github_state,
)
from pathcreators.domain.intake.models import (
    NEEDS_MAX_LENGTH,
    PROJECT_SUMMARY_MAX_LENGTH,
    Intake,
    IntakeRole,
    SkillLevel,
    TeamProject,
)
from pathcreators.domain.teams.models import MemberRole, Membership, Team, TeamStatus
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.roles import Principal


class IntakeError(Exception):
    """Something the person can act on. ``code`` is stable; ``message`` is plain words."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra


def _not_found() -> IntakeError:
    return IntakeError("not_found", "We can't find that team.")


log = structlog.get_logger(__name__)

OPEN_TEAM_STATUSES = frozenset(
    {TeamStatus.PENDING.value, TeamStatus.APPROVED.value, TeamStatus.REJECTED.value}
)
"""Statuses in which a team's intakes can change. ``rejected`` is open: the leader is told to
fix the intake and ask again (E05.S4). Only ``withdrawn`` (and any future terminal status)
closes them: read-only for members, needs for managers only."""

MEMBERSHIP_FK = "fk_intakes_membership_id_memberships"


def team_is_open(team: Team) -> bool:
    return team.status in OPEN_TEAM_STATUSES


def _closed(access: TeamAccess) -> IntakeError:
    if not team_is_open(access.team):
        return IntakeError(
            "intake_closed",
            f"Your team is no longer taking part in {access.event.name}, so answers can't "
            "change. Ask your event manager if you think this is a mistake.",
        )
    return IntakeError(
        "intake_closed",
        f"{access.event.name} has started, so answers can't change any more. "
        "Ask your event manager if something needs fixing.",
    )


class IntakeStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"


class Viewer(StrEnum):
    """How the person asking relates to the team."""

    MEMBER = "member"
    LEADER = "leader"
    MANAGER = "manager"
    """An event manager of the team's event (or an admin), whether or not they are also on the
    team."""


@dataclass(frozen=True)
class TeamAccess:
    team: Team
    event: Event
    membership: Membership | None
    viewer: Viewer

    @property
    def is_leader(self) -> bool:
        return self.membership is not None and self.membership.role == MemberRole.LEADER.value

    @property
    def sees_every_intake(self) -> bool:
        return self.viewer in (Viewer.LEADER, Viewer.MANAGER)

    @property
    def sees_others_needs(self) -> bool:
        """Managers always; the leader only while the team is open (module docstring, [1])."""
        return self.viewer == Viewer.MANAGER or (
            self.viewer == Viewer.LEADER and team_is_open(self.team)
        )

    def open(self, now: datetime) -> bool:
        return self.closed_because(now) is None

    def closed_because(self, now: datetime) -> Literal["team_not_open", "event_started"] | None:
        if not team_is_open(self.team):
            return "team_not_open"
        if now >= self.event.starts_at:
            return "event_started"
        return None


async def team_access(db: AsyncSession, team_id: uuid.UUID, user: Principal) -> TeamAccess:
    """The team and how ``user`` relates to it, or ``not_found`` if they may not see it."""
    row = (
        await db.execute(
            select(Team, Event).join(Event, Event.id == Team.event_id).where(Team.id == team_id)
        )
    ).first()
    if row is None:
        raise _not_found()
    team, event = row
    membership = (
        await db.execute(
            select(Membership).where(
                Membership.team_id == team_id, Membership.user_id == user.user_id
            )
        )
    ).scalar_one_or_none()
    if await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        viewer = Viewer.MANAGER
    elif membership is not None:
        viewer = Viewer.LEADER if membership.role == MemberRole.LEADER.value else Viewer.MEMBER
    else:
        raise _not_found()
    return TeamAccess(team=team, event=event, membership=membership, viewer=viewer)


# --- completeness ---------------------------------------------------------------------------


def missing_answers(intake: Intake | None, *, is_builder: bool, matrix: DeviceMatrix) -> list[str]:
    """The required answers still missing, by field name, in wizard order.

    Skill level and at least one role for everyone; the device and a GitHub username for
    builders (INT-01, INT-02). A device that has since left the matrix counts as missing for
    anyone, so the wizard sends the member back to pick again (or, for a participant, to skip).
    A username GitHub hasn't verified isn't missing (nobody is blocked by an outage), but it
    needs attention: see ``needs_attention``. Support needs are optional.
    """
    missing: list[str] = []
    if intake is None or intake.skill_level is None:
        missing.append("skill_level")
    if intake is None or not intake.roles:
        missing.append("roles")
    device = None if intake is None else intake.device_os
    if (is_builder and device is None) or (device is not None and matrix.find(device) is None):
        missing.append("device_os")
    if is_builder and (intake is None or intake.github_username is None):
        missing.append("github_username")
    return missing


def needs_attention(intake: Intake | None) -> list[str]:
    """Answers that are given but should be looked at again, by field name. They don't block
    anything; the wizard and the organisers flag them. Today: a GitHub username that isn't
    verified (unchecked, or found by a background lookup and waiting for the member to confirm
    it)."""
    if intake is not None and github_state(intake) in (
        GitHubState.UNCHECKED,
        GitHubState.PENDING_CONFIRMATION,
    ):
        return ["github_username"]
    return []


def status_of(intake: Intake | None, *, is_builder: bool, matrix: DeviceMatrix) -> IntakeStatus:
    if not missing_answers(intake, is_builder=is_builder, matrix=matrix):
        return IntakeStatus.COMPLETE
    answered = intake is not None and (
        intake.skill_level is not None
        or bool(intake.roles)
        or intake.device_os is not None
        or intake.github_username is not None
        or bool(intake.needs)
    )
    return IntakeStatus.IN_PROGRESS if answered else IntakeStatus.NOT_STARTED


# --- a member's own intake ------------------------------------------------------------------


async def intake_of(db: AsyncSession, membership_id: uuid.UUID) -> Intake | None:
    return (
        await db.execute(select(Intake).where(Intake.membership_id == membership_id))
    ).scalar_one_or_none()


def clean_text(raw: str | None) -> str | None:
    """Remove control characters (Unicode category Cc) except line breaks and tabs, then trim;
    empty is no answer. Format characters such as zero-width joiners and right-to-left marks
    are kept: Arabic, Hebrew and emoji text needs them."""
    if raw is None:
        return None
    text = "".join(ch for ch in raw if ch in "\n\t" or unicodedata.category(ch) != "Cc").strip()
    return text or None


def check_changes(changes: dict[str, Any], matrix: DeviceMatrix) -> dict[str, Any]:
    """Validate a partial update (only the fields the member sent) and normalise it."""
    clean: dict[str, Any] = {}
    if "skill_level" in changes:
        level = changes["skill_level"]
        clean["skill_level"] = None if level is None else SkillLevel(level).value
    if "roles" in changes:
        roles = changes["roles"] or []
        # Keep the order of the list in IntakeRole, without duplicates.
        chosen = {IntakeRole(r) for r in roles}
        clean["roles"] = [r.value for r in IntakeRole if r in chosen]
    if "device_os" in changes:
        device = changes["device_os"]
        if device is not None and matrix.find(device) is None:
            raise IntakeError(
                "unknown_device",
                "That device isn't on our list any more. Reload the page and pick again.",
                field="device_os",
            )
        clean["device_os"] = device
    if "needs" in changes:
        needs = clean_text(changes["needs"])
        if needs is not None and len(needs) > NEEDS_MAX_LENGTH:
            raise IntakeError(
                "needs_too_long",
                f"Use {NEEDS_MAX_LENGTH} characters or fewer. Your event manager can ask you "
                "for more detail.",
                field="needs",
            )
        clean["needs"] = needs
    return clean


def ensure_can_save(access: TeamAccess, now: datetime) -> None:
    """Raise unless ``access`` may save their own intake now (checked again when saving)."""
    if access.membership is None:
        raise _not_found()
    if not access.open(now):
        raise _closed(access)


@dataclass(frozen=True)
class SavedIntake:
    intake: Intake
    github_notice: GitHubNotice | None = None
    """Set when the GitHub username was saved without GitHub confirming it."""


async def save_own_intake(
    db: AsyncSession,
    access: TeamAccess,
    changes: dict[str, Any],
    *,
    matrix: DeviceMatrix,
    now: datetime,
    github: GitHubResolution | None = None,
) -> SavedIntake:
    """Save some answers (save-as-you-go): only the fields in ``changes`` change. A GitHub
    username must already be resolved (``github.resolve_github_username``, called with no
    transaction open): ``github`` is what to store for it. Does not commit."""
    ensure_can_save(access, now)
    assert access.membership is not None  # noqa: S101 - ensure_can_save checked it
    clean = check_changes(changes, matrix)
    notice: GitHubNotice | None = None
    github_change: tuple[int | None, int | None] | None = None
    """(verified id before, verified id after) when the username is being saved."""
    if "github_username" in changes:
        if github is None:  # pragma: no cover - the API always resolves it first
            raise ValueError("resolve the GitHub username before saving it")
        if github.verified_id is not None:
            await _check_github_unclaimed(db, access, github.verified_id)
        stored = await _stored_github(db, access.membership.id)
        previous_id = stored[1] if stored is not None and stored[2] else None
        if _same_verified_name_unchecked(stored, github):
            # GitHub couldn't answer (outage, rate limit, check limit) and the member saved the
            # name they already have verified: keep the verified account, change nothing.
            github_change = (previous_id, previous_id)
        else:
            clean.update(github.values)
            notice = github.notice
            github_change = (previous_id, github.verified_id)
    values: dict[str, Any] = {"membership_id": access.membership.id, **clean}
    try:
        await db.execute(
            insert(Intake)
            .values(values)
            .on_conflict_do_update(
                index_elements=[Intake.membership_id],
                set_={**clean, "updated_at": func.now()},
            )
        )
    except IntegrityError as exc:
        await db.rollback()
        if MEMBERSHIP_FK in str(exc.orig):
            # The membership went away in the meantime (they left, or the team was withdrawn).
            raise _not_found() from None
        # A rule in the database caught something the checks above let through: a bug, so log
        # it (without the answers) and say plainly that nothing was saved.
        log.error("intake.save_rejected", fields=sorted(clean), error=type(exc.orig).__name__)
        raise IntakeError(
            "answer_not_saved",
            "We couldn't save that answer. Reload the page and try again.",
        ) from None
    intake = await intake_of(db, access.membership.id)
    if intake is None:  # pragma: no cover - just written
        raise _not_found()
    await db.refresh(intake)
    if github_change is not None:
        await _emit_github_change(db, access, *github_change)
    return SavedIntake(intake, notice)


async def _stored_github(
    db: AsyncSession, membership_id: uuid.UUID
) -> tuple[str | None, int | None, bool] | None:
    """(login, id, verified) as stored now, or None without an intake."""
    row = (
        await db.execute(
            select(Intake.github_username, Intake.github_user_id, Intake.github_verified).where(
                Intake.membership_id == membership_id
            )
        )
    ).first()
    return (row[0], row[1], bool(row[2])) if row is not None else None


def _same_verified_name_unchecked(
    stored: tuple[str | None, int | None, bool] | None, github: GitHubResolution
) -> bool:
    """The resolution is "unchecked" for the very login already stored as verified (GitHub
    logins compare without case)."""
    login = github.values.get("github_username")
    unchecked = login is not None and not github.values.get("github_verified")
    return (
        unchecked
        and stored is not None
        and stored[2]
        and stored[0] is not None
        and stored[0].lower() == str(login).lower()
    )


async def _emit_github_change(
    db: AsyncSession, access: TeamAccess, previous_id: int | None, verified_id: int | None
) -> None:
    """``intake.github_verified`` when the member's verified GitHub account is new or another
    one, ``intake.github_unverified`` when a verified one was replaced by a name GitHub didn't
    confirm (or cleared). A rename of the same account emits nothing. Ids only, never logins.
    Ordered with the team's own events (aggregate ``team:<id>``), so a later
    ``team.member_left`` is never handled before it."""
    if verified_id == previous_id:
        return
    assert access.membership is not None  # noqa: S101 - the caller checked it
    team = access.team
    payload: dict[str, Any] = {
        "team_id": team.id,
        "event_id": team.event_id,
        "user_id": access.membership.user_id,
        "membership_id": access.membership.id,
        "previous_github_user_id": previous_id,
    }
    if verified_id is not None:
        type_ = "intake.github_verified"
        payload["github_user_id"] = verified_id
    else:
        type_ = "intake.github_unverified"
    await outbox.emit(
        db,
        type_,
        payload=payload,
        aggregate=("team", team.id),
        event_id=team.event_id,
        team_id=team.id,
    )


async def _check_github_unclaimed(db: AsyncSession, access: TeamAccess, github_id: int) -> None:
    """One verified GitHub account per event: refuse it if another member of the event already
    has it. An advisory lock on (event, account) for the rest of the transaction makes two
    simultaneous claims take turns, so the second one sees the first."""
    assert access.membership is not None  # noqa: S101 - checked by the caller
    event_id = access.team.event_id
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtext(f"intake-github:{event_id}:{github_id}")))
    )
    taken = (
        await db.execute(
            select(Intake.id)
            .join(Membership, Membership.id == Intake.membership_id)
            .where(
                Membership.event_id == event_id,
                Intake.github_user_id == github_id,
                Intake.github_verified.is_(True),
                Intake.membership_id != access.membership.id,
            )
            .limit(1)
        )
    ).first()
    if taken is not None:
        raise IntakeError(
            "github_account_taken",
            "That GitHub account is already on another member's intake for this event. Check "
            "the username, or ask your event manager for help if it really is yours.",
            field="github_username",
        )


# --- every member's intake (leader, managers) -------------------------------------------------


@dataclass(frozen=True)
class MemberIntake:
    user_id: uuid.UUID
    display_name: str
    role: MemberRole
    is_builder: bool
    intake: Intake | None


async def team_intakes(db: AsyncSession, access: TeamAccess) -> list[MemberIntake]:
    """Every member with their intake (or None), leader first, then by joining order."""
    if not access.sees_every_intake:
        raise IntakeError(
            "forbidden",
            "Only your team leader and event managers can see everyone's answers.",
        )
    rows = await db.execute(
        select(Membership, User.display_name, Intake)
        .join(User, User.id == Membership.user_id)
        .outerjoin(Intake, Intake.membership_id == Membership.id)
        .where(Membership.team_id == access.team.id)
        .order_by((Membership.role == MemberRole.LEADER.value).desc(), Membership.joined_at)
    )
    return [
        MemberIntake(
            user_id=m.user_id,
            display_name=name,
            role=MemberRole(m.role),
            is_builder=m.is_builder,
            intake=intake,
        )
        for m, name, intake in rows.all()
    ]


# --- the project summary (INT-03) ------------------------------------------------------------


async def project_of(db: AsyncSession, team_id: uuid.UUID) -> TeamProject | None:
    return await db.get(TeamProject, team_id)


async def save_project(
    db: AsyncSession,
    access: TeamAccess,
    summary: str,
    *,
    actor_id: uuid.UUID,
    now: datetime,
) -> TeamProject | None:
    """Set the team's project summary (leader only). An empty summary removes it. Does not
    commit."""
    # Lock the team row (shared), so a leadership handover can't slip in between the check and
    # the write: handing over takes the row for update.
    team = (
        await db.execute(
            select(Team)
            .where(Team.id == access.team.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if team is None:  # pragma: no cover - the caller just read it
        raise _not_found()
    if team.leader_user_id != actor_id or access.membership is None:
        raise IntakeError("forbidden", "Only the team leader can change the project summary.")
    if not access.open(now):
        raise _closed(access)
    text = clean_text(summary)
    if text is not None and len(text) > PROJECT_SUMMARY_MAX_LENGTH:
        raise IntakeError(
            "summary_too_long",
            f"Use {PROJECT_SUMMARY_MAX_LENGTH} characters or fewer. A few sentences is plenty.",
            field="summary",
        )
    existing = await project_of(db, team.id)
    if text is None:
        if existing is not None:
            await db.delete(existing)
    elif existing is None:
        db.add(TeamProject(team_id=team.id, summary=text, updated_by_user_id=actor_id))
    else:
        existing.summary = text
        existing.updated_by_user_id = actor_id
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="team.project_summary_updated",
        target_type="team",
        target_id=team.id,
        event_id=team.event_id,
        team_id=team.id,
        details={"removed": text is None, "length": len(text or "")},
    )
    await db.flush()
    if text is None:
        return None
    project = await project_of(db, team.id)
    if project is not None:
        await db.refresh(project)
    return project
