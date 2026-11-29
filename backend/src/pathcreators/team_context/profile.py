"""The team profile Claude reads (INT-06): what the team is building and its skill mix, from
the intake, so the FaithTech skill can pitch its guidance at the right level.

Counts and anonymous rows only. No names, emails, GitHub usernames or support needs: a
member's ``needs`` is sensitive (``domain/intake``) and never leaves the intake screens.
"""

from __future__ import annotations

import uuid
from collections import Counter

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.intake.models import Intake, IntakeRole, SkillLevel, TeamProject
from pathcreators.domain.teams.models import Membership, Team

NOT_ANSWERED = "not_answered"


class MemberProfile(BaseModel):
    """One member, without anything that names them."""

    builder: bool
    """Uses Claude Code (has a builder seat) rather than taking part from the browser."""
    skill_level: str
    roles: list[str] = Field(default_factory=list)
    device: str
    """The computer family: ``macos``, ``windows``, ``linux``, ``chromeos``... or
    ``not_answered``."""


class TeamProfile(BaseModel):
    team_id: uuid.UUID
    team: str
    event: str
    project: str | None
    """What the team said it is building (the intake's project summary)."""
    members: int
    builders: int
    skill_levels: dict[str, int]
    roles: dict[str, int]
    devices: dict[str, int]
    people: list[MemberProfile]


async def team_profile(db: AsyncSession, team_id: uuid.UUID) -> TeamProfile | None:
    team = await db.get(Team, team_id)
    if team is None:
        return None
    event = await db.get(Event, team.event_id)
    project = await db.get(TeamProject, team_id)
    rows = (
        await db.execute(
            select(Membership, Intake)
            .outerjoin(Intake, Intake.membership_id == Membership.id)
            .where(Membership.team_id == team_id)
            .order_by(Membership.joined_at)
        )
    ).all()
    matrix = device_matrix()
    people: list[MemberProfile] = []
    for membership, intake in rows:
        option = matrix.find(intake.device_os if intake else None)
        people.append(
            MemberProfile(
                builder=bool(membership.is_builder),
                skill_level=(intake.skill_level if intake and intake.skill_level else NOT_ANSWERED),
                roles=sorted(intake.roles) if intake and intake.roles else [],
                device=option.family.value if option is not None else NOT_ANSWERED,
            )
        )
    skills = Counter(p.skill_level for p in people)
    roles = Counter(r for p in people for r in p.roles)
    devices = Counter(p.device for p in people)
    return TeamProfile(
        team_id=team.id,
        team=team.name,
        event=event.name if event is not None else "",
        project=project.summary if project is not None else None,
        members=len(people),
        builders=sum(p.builder for p in people),
        skill_levels={k: skills[k] for k in [*(s.value for s in SkillLevel), NOT_ANSWERED]},
        roles={r.value: roles[r.value] for r in IntakeRole},
        devices=dict(sorted(devices.items())),
        people=people,
    )
