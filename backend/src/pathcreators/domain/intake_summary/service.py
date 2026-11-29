"""The intake summary per event and per team (INT-04): skill mix, builders vs participants,
device/OS mix, GitHub usernames, incomplete intakes, and who needs chasing.

Who counts: every member of a team that is still taking part (pending, approved or rejected:
a rejected team fixes its intake and asks again, as in ``domain/intake``). Withdrawn teams
have no members. The rules for "complete", "missing" and "needs attention" are the intake's
own (``domain/intake/service.py``), so the wizard, the team page and this summary agree.

Read-only; never commits. Event managers of the event and admins only (the API checks).
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import DeviceFamily, DeviceMatrix, Support
from pathcreators.domain.intake.github import GitHubState, github_state
from pathcreators.domain.intake.models import Intake, IntakeRole, SkillLevel
from pathcreators.domain.intake.service import (
    OPEN_TEAM_STATUSES,
    IntakeStatus,
    missing_answers,
    needs_attention,
    status_of,
)
from pathcreators.domain.intake_summary.schemas import (
    EventIntakeSummaryOut,
    FlaggedMember,
    GitHubUsernameCounts,
    IntakeCount,
    IntakeFlag,
    IntakeMix,
    IntakeStatusCounts,
    ReminderPlanOut,
    TeamIntakeSummaryOut,
)
from pathcreators.domain.intake_summary.settings import IntakeReminderSettings
from pathcreators.domain.teams.models import MemberRole, Membership, Team
from pathcreators.domain.users.models import User

NOT_ANSWERED = "not_answered"


@dataclass(frozen=True)
class MemberFacts:
    """One member and what their intake says, worked out once."""

    team: Team
    user_id: uuid.UUID
    display_name: str
    email: str
    is_builder: bool
    is_leader: bool
    intake: Intake | None
    status: IntakeStatus
    missing: list[str]
    attention: list[str]
    github: GitHubState | None
    device_family: str
    device_support: Support | None
    flags: list[IntakeFlag]

    @property
    def needs_chasing(self) -> bool:
        return bool(self.flags)

    @property
    def github_missing(self) -> bool:
        return IntakeFlag.GITHUB_MISSING in self.flags

    @property
    def github_unverified(self) -> bool:
        return IntakeFlag.GITHUB_UNVERIFIED in self.flags


def summary_status(
    intake: Intake | None, *, is_builder: bool, matrix: DeviceMatrix
) -> IntakeStatus:
    """The intake's own status, except that support needs alone don't make an intake
    "started" for the organisers: needs are optional, and someone who wrote only those has
    answered none of the questions the event plans with."""
    status = status_of(intake, is_builder=is_builder, matrix=matrix)
    if status == IntakeStatus.IN_PROGRESS and intake is not None:
        answered = (
            intake.skill_level is not None
            or bool(intake.roles)
            or intake.device_os is not None
            or intake.github_username is not None
        )
        if not answered:
            return IntakeStatus.NOT_STARTED
    return status


def facts(
    team: Team,
    membership: Membership,
    user: User,
    intake: Intake | None,
    matrix: DeviceMatrix,
) -> MemberFacts:
    builder = membership.is_builder
    missing = missing_answers(intake, is_builder=builder, matrix=matrix)
    attention = needs_attention(intake)
    option = matrix.find(intake.device_os) if intake is not None else None
    state = github_state(intake) if intake is not None else None
    flags: list[IntakeFlag] = []
    if builder and "github_username" in missing:
        flags.append(IntakeFlag.GITHUB_MISSING)
    if "github_username" in attention:
        flags.append(IntakeFlag.GITHUB_UNVERIFIED)
    if option is not None and option.support == Support.UNSUPPORTED:
        flags.append(IntakeFlag.DEVICE_UNSUPPORTED)
    elif option is not None and option.support == Support.UNKNOWN:
        flags.append(IntakeFlag.DEVICE_UNKNOWN)
    status = summary_status(intake, is_builder=builder, matrix=matrix)
    if status != IntakeStatus.COMPLETE:
        flags.append(IntakeFlag.INTAKE_INCOMPLETE)
    return MemberFacts(
        team=team,
        user_id=user.id,
        display_name=user.display_name,
        email=user.email,
        is_builder=builder,
        is_leader=membership.role == MemberRole.LEADER.value,
        intake=intake,
        status=status,
        missing=missing,
        attention=attention,
        github=state,
        device_family=option.family.value if option is not None else NOT_ANSWERED,
        device_support=option.support if option is not None else None,
        flags=flags,
    )


async def members_of(
    db: AsyncSession,
    matrix: DeviceMatrix,
    *,
    event_id: uuid.UUID,
    team_id: uuid.UUID | None = None,
) -> list[MemberFacts]:
    """Every member of the event's teams that are taking part (or of one team), with their
    intake: teams by name, then leader first, then by joining order."""
    query = (
        select(Team, Membership, User, Intake)
        .join(Membership, Membership.team_id == Team.id)
        .join(User, User.id == Membership.user_id)
        .outerjoin(Intake, Intake.membership_id == Membership.id)
        .where(Team.event_id == event_id, Team.status.in_(sorted(OPEN_TEAM_STATUSES)))
        .order_by(
            Team.name,
            Team.id,
            (Membership.role == MemberRole.LEADER.value).desc(),
            Membership.joined_at,
        )
    )
    if team_id is not None:
        query = query.where(Team.id == team_id)
    rows = (await db.execute(query)).all()
    return [facts(team, m, user, intake, matrix) for team, m, user, intake in rows]


def _counts(keys: Iterable[str], seen: Counter[str]) -> list[IntakeCount]:
    return [IntakeCount(key=k, count=seen.get(k, 0)) for k in keys]


def mix_of(members: Sequence[MemberFacts]) -> IntakeMix:
    skill: Counter[str] = Counter()
    roles: Counter[str] = Counter()
    family: Counter[str] = Counter()
    support: Counter[str] = Counter()
    status: Counter[str] = Counter()
    github: Counter[str] = Counter()
    for m in members:
        level = m.intake.skill_level if m.intake is not None else None
        skill[level or NOT_ANSWERED] += 1
        roles.update(m.intake.roles if m.intake is not None else [])
        family[m.device_family] += 1
        support[m.device_support.value if m.device_support else NOT_ANSWERED] += 1
        status[m.status.value] += 1
        if m.github == GitHubState.VERIFIED:
            github["verified"] += 1
        elif m.github is not None:
            github["unverified"] += 1
        elif m.is_builder:
            github["missing"] += 1
    builders = sum(m.is_builder for m in members)
    return IntakeMix(
        members=len(members),
        builders=builders,
        participants=len(members) - builders,
        status=IntakeStatusCounts(**{s.value: status.get(s.value, 0) for s in IntakeStatus}),
        skill=_counts([*(s.value for s in SkillLevel), NOT_ANSWERED], skill),
        roles=_counts([r.value for r in IntakeRole], roles),
        device_family=_counts([*(f.value for f in DeviceFamily), NOT_ANSWERED], family),
        device_support=_counts([*(s.value for s in Support), NOT_ANSWERED], support),
        github=GitHubUsernameCounts(
            verified=github["verified"], unverified=github["unverified"], missing=github["missing"]
        ),
        flagged_members=sum(m.needs_chasing for m in members),
    )


def team_summaries(members: Sequence[MemberFacts]) -> list[TeamIntakeSummaryOut]:
    teams: dict[uuid.UUID, list[MemberFacts]] = {}
    for m in members:
        teams.setdefault(m.team.id, []).append(m)
    out = []
    for group in teams.values():
        team = group[0].team
        out.append(
            TeamIntakeSummaryOut(
                team_id=team.id,
                team_name=team.name,
                team_status=team.status,
                mix=mix_of(group),
                flagged=[
                    FlaggedMember(
                        user_id=m.user_id,
                        display_name=m.display_name,
                        is_builder=m.is_builder,
                        is_leader=m.is_leader,
                        status=m.status,
                        missing=m.missing,
                        flags=m.flags,
                        device_support=m.device_support,
                    )
                    for m in group
                    if m.needs_chasing
                ],
            )
        )
    return out


def reminder_moment(starts_at: datetime, timezone: str, days_before: int) -> datetime:
    """When the ``days_before`` reminder is due: the same wall-clock time, that many calendar
    days earlier, in the event's own time zone (so a clock change in between doesn't move it
    by an hour). In UTC."""
    local = starts_at.astimezone(ZoneInfo(timezone))
    # Aware arithmetic on a ZoneInfo datetime keeps the wall-clock time; the offset is
    # recomputed when it is converted back.
    earlier = (local.replace(tzinfo=None) - timedelta(days=days_before)).replace(
        tzinfo=ZoneInfo(timezone)
    )
    return earlier.astimezone(UTC)


def next_reminder_at(
    starts_at: datetime,
    settings: IntakeReminderSettings,
    now: datetime,
    timezone: str = "UTC",
) -> datetime | None:
    """When the next reminder for an event is due, or None if none is left."""
    if not settings.intake_reminders_enabled:
        return None
    moments = [
        reminder_moment(starts_at, timezone, d) for d in settings.intake_reminder_days_before
    ]
    upcoming = [m for m in moments if m > now]
    return min(upcoming) if upcoming else None


async def event_summary(
    db: AsyncSession,
    event: Event,
    matrix: DeviceMatrix,
    settings: IntakeReminderSettings,
    *,
    now: datetime | None = None,
) -> EventIntakeSummaryOut:
    now = now or datetime.now(UTC)
    members = await members_of(db, matrix, event_id=event.id)
    return EventIntakeSummaryOut(
        event_id=event.id,
        event_name=event.name,
        event_starts_at=event.starts_at,
        event_timezone=event.timezone,
        generated_at=now,
        totals=mix_of(members),
        teams=team_summaries(members),
        reminders=ReminderPlanOut(
            days_before=settings.intake_reminder_days_before,
            enabled=settings.intake_reminders_enabled,
            next_at=next_reminder_at(event.starts_at, settings, now, event.timezone),
        ),
    )


async def team_summary(db: AsyncSession, team: Team, matrix: DeviceMatrix) -> TeamIntakeSummaryOut:
    members = await members_of(db, matrix, event_id=team.event_id, team_id=team.id)
    summaries = team_summaries(members)
    if summaries:
        return summaries[0]
    return TeamIntakeSummaryOut(
        team_id=team.id, team_name=team.name, team_status=team.status, mix=mix_of([]), flagged=[]
    )
