"""Reads shared by the API side (``service.py``) and the worker side (``sync.py``)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.teams.models import MemberRole, Membership
from pathcreators.domain.users.models import User
from pathcreators.orchestrator.framework.service import lock_key
from pathcreators.team_repos.models import TeamRepoCollaborator, TeamRepository


@dataclass(frozen=True)
class MemberAccount:
    """A team member and their GitHub account as the intake has it."""

    user_id: uuid.UUID
    display_name: str
    is_leader: bool
    is_builder: bool
    github_login: str | None
    github_user_id: int | None
    github_verified: bool
    joined_at: datetime | None = None
    """When this membership began (a member who left and joined again has a new one)."""

    @property
    def invitable(self) -> bool:
        """Only ids the intake marks ``github_verified`` are invited (the intake contract)."""
        return self.github_verified and self.github_user_id is not None


async def repository_of(session: AsyncSession, team_id: uuid.UUID) -> TeamRepository | None:
    return (
        await session.scalars(
            select(TeamRepository)
            .where(TeamRepository.team_id == team_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()


async def collaborators_of(
    session: AsyncSession, repository_id: uuid.UUID
) -> list[TeamRepoCollaborator]:
    return list(
        (
            await session.scalars(
                select(TeamRepoCollaborator)
                .where(TeamRepoCollaborator.repository_id == repository_id)
                .execution_options(populate_existing=True)
            )
        ).all()
    )


async def member_accounts(session: AsyncSession, team_id: uuid.UUID) -> list[MemberAccount]:
    """Every member of the team, leader first, then in joining order."""
    rows = await session.execute(
        select(Membership, User.display_name, Intake)
        .join(User, User.id == Membership.user_id)
        .outerjoin(Intake, Intake.membership_id == Membership.id)
        .where(Membership.team_id == team_id)
        .order_by((Membership.role == MemberRole.LEADER.value).desc(), Membership.joined_at)
    )
    out = []
    for membership, name, intake in rows.all():
        out.append(
            MemberAccount(
                user_id=membership.user_id,
                display_name=name,
                is_leader=membership.role == MemberRole.LEADER.value,
                is_builder=membership.is_builder,
                github_login=intake.github_username if intake else None,
                github_user_id=intake.github_user_id if intake else None,
                github_verified=bool(intake and intake.github_verified),
                joined_at=membership.joined_at,
            )
        )
    return out


@asynccontextmanager
async def team_lock(database: Database, team_id: uuid.UUID) -> AsyncIterator[bool]:
    """The team's advisory lock (the orchestrator's, ``lock_key``) without waiting, held on a
    connection of its own so no transaction stays open while GitHub is asked. Yields whether
    it was taken."""
    async with database.engine.connect() as conn:
        got = bool(
            (
                await conn.execute(
                    text("SELECT pg_try_advisory_lock(:k)"), {"k": lock_key(team_id)}
                )
            ).scalar()
        )
        await conn.commit()
        try:
            yield got
        finally:
            if got:
                await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_key(team_id)})
                await conn.commit()
