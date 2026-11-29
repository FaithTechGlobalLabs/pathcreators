"""Unique web addresses on a real database (E07.S4, HOST-02): event slugs (unique, numbered on
a collision, race-safe, fixed once AI access opens) and team hostnames within an event (the
``web_address`` part's claim, unique per event, race-safe)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.domain.events.models import Event
from pathcreators.domain.events.service import create_event, update_event
from pathcreators.domain.events.validation import EventDraft
from pathcreators.orchestrator.reconcilers.web_address import DatabaseAddressBook, candidates
from pathcreators.orchestrator.state.models import TeamEnvironment
from tests.db._auth_support import truncate
from tests.db._events_support import event_times
from tests.db._orchestrator_support import seed_team

APPS = "apps.example.org"


@pytest.fixture
async def database(migrated_database_url: str, app_database_url: str) -> AsyncIterator[Database]:
    await truncate(migrated_database_url)
    db = Database(create_async_engine(app_database_url))
    yield db
    await db.dispose()


def draft(name: str, start_in: timedelta = timedelta(days=30)) -> EventDraft:
    t = event_times(start_in)
    return EventDraft(
        name=name,
        timezone="UTC",
        starts_at=t["starts_at"],
        ends_at=t["ends_at"],
        build_starts_at=t["build_starts_at"],
        window_opens_at=t["window_opens_at"],
        window_closes_at=t["window_closes_at"],
        max_teams=10,
        max_team_size=6,
        quota_ai_tokens=1000,
        quota_ai_requests=100,
        quota_design_requests=10,
        spend_cap_usd=50,
    )


async def actor(database: Database) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with database.session() as db:
        await db.execute(
            text("INSERT INTO users (id, email, display_name) VALUES (:id, :email, 'Sam')"),
            {"id": user_id, "email": f"{user_id.hex}@example.org"},
        )
        await db.commit()
    return user_id


async def new_event(database: Database, name: str) -> Event:
    user_id = await actor(database)
    async with database.session() as db:
        event = await create_event(db, draft(name), actor_id=user_id, now=datetime.now(UTC))
        await db.commit()
        return event


async def test_event_slugs_are_unique_and_numbered(database: Database) -> None:
    first = await new_event(database, "Build Night Beirut")
    second = await new_event(database, "Build Night: Beirut!")
    accented = await new_event(database, "Soirée à Zahlé")
    nothing = await new_event(database, "🚀🚀")
    assert first.slug == "build-night-beirut"
    assert second.slug == "build-night-beirut-2"
    assert accented.slug == "soiree-a-zahle"
    assert nothing.slug == "event"
    # Rows inserted without the service (tests, scripts) get one too.
    async with database.session() as db:
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Beirut', 'UTC', :starts_at, :ends_at, :build_starts_at,"
                " :window_opens_at, :window_closes_at, 10, 6, 1, 1, 1, 1)"
            ),
            {"id": uuid.uuid4(), **event_times()},
        )
        await db.commit()
        slugs = set(await db.scalars(select(Event.slug)))
    assert "build-night-beirut-3" in slugs


async def test_events_created_at_once_never_share_a_slug(database: Database) -> None:
    events = await asyncio.gather(*(new_event(database, "Same Name") for _ in range(8)))
    slugs = sorted(e.slug for e in events)
    assert len(set(slugs)) == 8
    assert slugs[0] == "same-name"


async def test_the_slug_follows_a_rename_until_something_is_handed_out(
    database: Database,
) -> None:
    event = await new_event(database, "Working Title")
    user = await actor(database)
    async with database.session() as db:
        row = await db.get(Event, event.id)
        assert row is not None
        await update_event(
            db, row, {"name": "Build Night Amman"}, actor_id=user, now=datetime.now(UTC)
        )
        await db.commit()
        assert row.slug == "build-night-amman"
    # A team environment exists: the address is out there, so the slug stays.
    await seed_team_env(database, event.id)
    async with database.session() as db:
        row = await db.get(Event, event.id)
        assert row is not None
        await update_event(
            db, row, {"name": "Build Night Irbid"}, actor_id=user, now=datetime.now(UTC)
        )
        await db.commit()
        assert (row.name, row.slug) == ("Build Night Irbid", "build-night-amman")


async def test_the_database_refuses_a_slug_change_once_ai_access_opened(
    database: Database,
) -> None:
    event = await new_event(database, "Tonight")
    async with database.session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = now() - interval '2 hours',"
                " window_opens_at = now() - interval '1 hour',"
                " build_starts_at = now() - interval '1 hour',"
                " window_closes_at = now() + interval '3 hours',"
                " ends_at = now() + interval '4 hours' WHERE id = :id"
            ),
            {"id": event.id},
        )
        await db.commit()
        with pytest.raises(DBAPIError, match="fixed once AI access has opened"):
            await db.execute(
                text("UPDATE events SET slug = 'renamed' WHERE id = :id"), {"id": event.id}
            )


async def seed_team_env(database: Database, event_id: uuid.UUID, name: str = "Lumen") -> uuid.UUID:
    async with database.session() as db:
        _, team_id = await seed_team(db, event_id=event_id, name=name)
        env = TeamEnvironment(
            team_id=team_id,
            event_id=event_id,
            state="provisioning",
            namespace=f"team-{team_id.hex}",
            database_name=f"t_{team_id.hex}",
        )
        db.add(env)
        await db.commit()
        return env.id


async def test_team_hostnames_are_unique_within_an_event_even_when_claimed_at_once(
    database: Database,
) -> None:
    event = await new_event(database, "BN1")
    envs = [await seed_team_env(database, event.id, f"Lumen {n}") for n in range(6)]
    book = DatabaseAddressBook(database)
    hosts = candidates("Lumen", event.slug, APPS)  # every team's name gives "lumen"
    claimed = await asyncio.gather(*(book.claim(env, event.id, hosts) for env in envs))
    assert sorted(claimed) == sorted(hosts[:6])
    assert claimed[0] in hosts
    # A retry keeps what it has; another event may use the same team label.
    assert await book.claim(envs[0], event.id, hosts) == claimed[0]
    other = await new_event(database, "BN2")
    elsewhere = await seed_team_env(database, other.id)
    assert await book.claim(elsewhere, other.id, candidates("Lumen", other.slug, APPS)) == (
        f"lumen.bn2.{APPS}"
    )
    # The URL is recorded separately, once the Gateway serves it; releasing frees the name.
    await book.set_url(envs[0], f"https://{claimed[0]}")
    await book.release(envs[0])
    async with database.session() as db:
        row = await db.get(TeamEnvironment, envs[0])
        assert row is not None
        assert (row.app_host, row.app_url) == (None, None)
    assert await book.claim(envs[0], event.id, hosts) == claimed[0]
    # Two environments of one event can never hold the same address, whatever writes it.
    async with database.session() as db:
        with pytest.raises(DBAPIError):
            await db.execute(
                text("UPDATE team_environments SET app_url = 'https://x' WHERE event_id = :id"),
                {"id": event.id},
            )
