"""The builder and team steps of the access pipeline on real team data (E04.S3 tables)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators.gateway.access.directory import DbBuilderDirectory, DbTeamDirectory
from tests.db._events_support import insert_event


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def app_sessions(app_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """The app's least-privilege role, as the gateway connects."""
    engine = create_async_engine(app_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _user(db: AsyncSession) -> uuid.UUID:
    user_id = uuid.uuid4()
    await db.execute(
        text("INSERT INTO users (id, email, display_name) VALUES (:id, :email, 'Test')"),
        {"id": user_id, "email": f"{user_id.hex[:12]}@example.org"},
    )
    return user_id


async def _team(db: AsyncSession, event_id: uuid.UUID, status: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A team with its leader (a builder). Returns (team id, leader id)."""
    leader = await _user(db)
    team_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO teams (id, event_id, name, leader_user_id, status) "
            "VALUES (:id, :event, :name, :leader, :status)"
        ),
        {
            "id": team_id,
            "event": event_id,
            "name": f"T {team_id.hex[:6]}",
            "leader": leader,
            "status": status,
        },
    )
    await _member(db, team_id, event_id, leader, role="leader")
    return team_id, leader


async def _member(
    db: AsyncSession,
    team_id: uuid.UUID,
    event_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    role: str = "member",
    builder: bool = True,
) -> None:
    await db.execute(
        text(
            "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder) "
            "VALUES (:team, :event, :user, :role, :builder)"
        ),
        {"team": team_id, "event": event_id, "user": user_id, "role": role, "builder": builder},
    )


async def test_builder_and_team_checks_follow_team_membership(
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with owner() as db:
        event_id = await insert_event(db)
        approved, lead = await _team(db, event_id, "approved")
        pending, _ = await _team(db, event_id, "pending")
        web_only = await _user(db)
        await _member(db, approved, event_id, web_only, builder=False)
        outsider = await _user(db)
        await db.commit()

    builders = DbBuilderDirectory(app_sessions, ttl_seconds=0)
    teams = DbTeamDirectory(app_sessions, ttl_seconds=0)
    assert (await builders.builder_status(lead, approved)).on_team
    assert not (await builders.builder_status(web_only, approved)).on_team  # participant only
    assert not (await builders.builder_status(outsider, approved)).on_team
    assert not (await builders.builder_status(lead, pending)).on_team  # not their team

    approved_status = await teams.team_status(approved)
    assert approved_status is not None
    assert approved_status.approved
    pending_status = await teams.team_status(pending)
    assert pending_status is not None
    assert not pending_status.approved
    assert await teams.team_status(uuid.uuid4()) is None

    # Leaving the team ends access on the next lookup after the cache expires.
    async with owner() as db:
        await db.execute(
            text("DELETE FROM memberships WHERE user_id = :u AND role = 'member'"), {"u": web_only}
        )
        await db.execute(text("UPDATE teams SET status = 'approved' WHERE id = :t"), {"t": pending})
        await db.commit()
    now_approved = await teams.team_status(pending)
    assert now_approved is not None
    assert now_approved.approved


async def test_answers_are_cached_briefly(
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with owner() as db:
        event_id = await insert_event(db)
        team, _ = await _team(db, event_id, "pending")
        await db.commit()
    clock = [0.0]
    teams = DbTeamDirectory(app_sessions, ttl_seconds=30, clock=lambda: clock[0])
    first = await teams.team_status(team)
    assert first is not None
    assert not first.approved
    async with owner() as db:
        await db.execute(text("UPDATE teams SET status = 'approved' WHERE id = :t"), {"t": team})
        await db.commit()
    cached = await teams.team_status(team)
    assert cached is not None
    assert not cached.approved  # still the cached answer
    clock[0] = 31
    fresh = await teams.team_status(team)
    assert fresh is not None
    assert fresh.approved
