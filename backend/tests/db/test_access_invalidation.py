"""Cached access answers are dropped on every gateway replica through a real Redis (EVT-03,
GW-08, E06.S4.T1): two replicas cache a window, a team and a builder for a minute; the outbox
subscriber publishes; both see the change within moments instead of a minute later.

A throwaway ``redis:7-alpine`` (``pc-test-redis-*``, loopback only) unless
``PATHCREATORS_TEST_REDIS_URL`` points at one.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators.domain import audit
from pathcreators.gateway.access import revocations
from pathcreators.gateway.access.directory import DbBuilderDirectory, DbTeamDirectory
from pathcreators.gateway.access.invalidation import AccessCacheListener, Invalidation, publish
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.subscribers import drop_gateway_caches
from pathcreators.gateway.window.source import DbEventWindows
from pathcreators.outbox import DomainEvent
from pathcreators.security.device.lookup import BuilderTokenVerifier
from pathcreators.security.device.models import BuilderToken, RevokedReason
from pathcreators.security.device.service import revoke_token
from pathcreators.security.device.tokens import new_builder_token, token_digest
from pathcreators.security.revocation import revoke_all_credentials
from pathcreators.settings import get_settings


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    external = os.environ.get("PATHCREATORS_TEST_REDIS_URL")
    if external:
        yield external
        return
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.community.redis import RedisContainer

    container = RedisContainer("redis:7-alpine")
    container.with_name(f"pc-test-redis-{uuid.uuid4().hex[:8]}")
    container.with_kwargs(labels={"com.pathcreators.purpose": "pytest"})
    container.ports["6379"] = ("127.0.0.1", None)  # type: ignore[assignment]
    with container:
        yield f"redis://127.0.0.1:{container.get_exposed_port(6379)}/0"


@pytest.fixture(autouse=True)
def fresh_settings() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def app_sessions(app_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(app_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@dataclass
class Replica:
    windows: DbEventWindows
    teams: DbTeamDirectory
    builders: DbBuilderDirectory
    listener: AccessCacheListener
    redis: Redis


@pytest.fixture
async def replicas(
    redis_url: str, app_sessions: async_sessionmaker[AsyncSession]
) -> AsyncIterator[list[Replica]]:
    made: list[Replica] = []
    for _ in range(2):
        client = Redis.from_url(redis_url, socket_timeout=1, socket_connect_timeout=1)
        windows = DbEventWindows(app_sessions, ttl_seconds=60)
        teams = DbTeamDirectory(app_sessions, ttl_seconds=60)
        builders = DbBuilderDirectory(app_sessions, ttl_seconds=60)
        listener = AccessCacheListener(client, [windows, teams, builders])
        await listener.start(ready_timeout=5)
        assert listener.subscribed.is_set()
        made.append(Replica(windows, teams, builders, listener, client))
    yield made
    for replica in made:
        await replica.listener.stop()
        await replica.redis.aclose()


async def _seed(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC).replace(microsecond=0)
    event_id, team_id, user_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await db.execute(
        text("INSERT INTO users (id, email, display_name) VALUES (:id, :e, 'Maya')"),
        {"id": user_id, "e": f"{user_id.hex[:10]}@example.org"},
    )
    await db.execute(
        text(
            "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
            " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
            " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id, 'E', 'UTC',"
            " :o, :e, :o, :o, :c, 10, 6, 1000, 100, 10, 50)"
        ),
        {
            "id": event_id,
            "o": now - timedelta(hours=2),
            "e": now + timedelta(hours=4),
            "c": now + timedelta(hours=3),
        },
    )
    await db.execute(
        text(
            "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
            " VALUES (:t, :e, 'Lamplight', :u, 'approved')"
        ),
        {"t": team_id, "e": event_id, "u": user_id},
    )
    await db.execute(
        text(
            "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
            " VALUES (:t, :e, :u, 'leader', true)"
        ),
        {"t": team_id, "e": event_id, "u": user_id},
    )
    await db.commit()
    return event_id, team_id, user_id


async def _until(check: object, seconds: float = 3.0) -> float:
    """Wait until ``check()`` (async, truthy); return how long it took."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    while loop.time() - started < seconds:
        if await check():  # type: ignore[operator]
            return loop.time() - started
        await asyncio.sleep(0.02)
    raise AssertionError(f"not within {seconds} s")


def _domain(type_: str, **payload: object) -> DomainEvent:
    return DomainEvent(
        id=uuid.uuid4(),
        seq=1,
        type=type_,
        payload={k: None if v is None else str(v) for k, v in payload.items()},
        occurred_at=datetime.now(UTC),
    )


async def test_every_replica_drops_its_cache_when_access_changes(
    replicas: list[Replica],
    owner: async_sessionmaker[AsyncSession],
    redis_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PATHCREATORS_REDIS_URL", redis_url)
    get_settings.cache_clear()
    async with owner() as db:
        event_id, team_id, user_id = await _seed(db)
    for r in replicas:  # warm every cache (60 s lifetime)
        assert await r.windows.window(event_id) is not None
        assert not (await r.builders.builder_status(user_id, team_id)).suspended
        team = await r.teams.team_status(team_id)
        assert team is not None
        assert not team.suspended

    # 1. Close early: the window moves in the database; the caches still say open ...
    async with owner() as db:
        await db.execute(
            text(
                "UPDATE events SET window_closes_at = now(), window_closed_early_at = now()"
                " WHERE id = :e"
            ),
            {"e": event_id},
        )
        await db.commit()
    for r in replicas:
        cached = await r.windows.window(event_id)
        assert cached is not None
        assert cached.closes_at > datetime.now(UTC)
    # ... until the outbox subscriber publishes event.updated.
    async with owner() as db:
        await drop_gateway_caches(db, _domain("event.updated", event_id=event_id))

    async def closed_everywhere() -> bool:
        found = [await r.windows.window(event_id) for r in replicas]
        return all(w is not None and w.closes_at <= datetime.now(UTC) for w in found)

    assert await _until(closed_everywhere) < 1.0

    # 2. Suspend the builder, then the team (rows written as the service would).
    async with owner() as db:
        membership = (
            await db.execute(text("SELECT id FROM memberships WHERE user_id = :u"), {"u": user_id})
        ).scalar_one()
        await db.execute(
            text(
                "INSERT INTO access_suspensions (event_id, team_id, membership_id, user_id)"
                " VALUES (:e, :t, :m, :u)"
            ),
            {"e": event_id, "t": team_id, "m": membership, "u": user_id},
        )
        await db.commit()
        await drop_gateway_caches(db, _domain("access.suspended", team_id=team_id, user_id=user_id))

    async def builder_paused() -> bool:
        found = [await r.builders.builder_status(user_id, team_id) for r in replicas]
        return all(b.suspended for b in found)

    assert await _until(builder_paused) < 1.0

    async with owner() as db:
        await db.execute(
            text("INSERT INTO access_suspensions (event_id, team_id) VALUES (:e, :t)"),
            {"e": event_id, "t": team_id},
        )
        await db.commit()
        await drop_gateway_caches(db, _domain("access.suspended", team_id=team_id, user_id=None))

    async def team_paused() -> bool:
        statuses = [await r.teams.team_status(team_id) for r in replicas]
        return all(s is not None and s.suspended for s in statuses)

    assert await _until(team_paused) < 1.0
    assert all(r.listener.applied >= 3 for r in replicas)


async def test_a_reconnecting_replica_starts_clean(
    replicas: list[Replica], owner: async_sessionmaker[AsyncSession], redis_url: str
) -> None:
    """A message published while a replica wasn't listening is lost, so subscribing again
    drops every cached answer."""
    async with owner() as db:
        event_id, _, _ = await _seed(db)
    replica = replicas[0]
    await replica.listener.stop()
    assert await replica.windows.window(event_id) is not None
    async with owner() as db:
        await db.execute(text("UPDATE events SET name = 'Renamed' WHERE id = :e"), {"e": event_id})
        await db.commit()
    other = Redis.from_url(redis_url)
    try:
        await publish(other, Invalidation("event", event_id=event_id))  # nobody hears it
    finally:
        await other.aclose()
    cached = await replica.windows.window(event_id)
    assert cached is not None
    assert cached.name == "E"
    replica.listener.subscribed.clear()
    await replica.listener.start(ready_timeout=5)
    fresh = await replica.windows.window(event_id)
    assert fresh is not None
    assert fresh.name == "Renamed"


async def test_publishing_without_redis_is_a_no_op_and_never_raises(
    owner: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PATHCREATORS_REDIS_URL", raising=False)
    get_settings.cache_clear()
    async with owner() as db:
        await drop_gateway_caches(db, _domain("event.updated", event_id=uuid.uuid4()))
    monkeypatch.setenv("PATHCREATORS_REDIS_URL", "redis://127.0.0.1:1/0")  # nothing listens
    get_settings.cache_clear()
    async with owner() as db:
        await drop_gateway_caches(db, _domain("event.updated", event_id=uuid.uuid4()))
    get_settings.cache_clear()


async def test_a_revoked_token_stops_on_every_replica_at_once(
    redis_url: str,
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    """``creator logout``, an organiser's sign-out, the revoke CLI and replaced tokens note the
    token on their session and announce it after the commit: every replica's token cache
    drops it within moments, not after its 45 s lifetime."""
    async with owner() as db:
        event_id, team_id, user_id = await _seed(db)
    pepper = secrets.token_bytes(32)
    tokens = [new_builder_token() for _ in range(2)]
    async with owner() as db:
        rows = [
            BuilderToken(
                token_hash=token_digest(pepper, token),
                user_id=user_id,
                team_id=team_id,
                event_id=event_id,
                client_name="Creator test",
                expires_at=datetime.now(UTC) + timedelta(hours=6),
            )
            for token in tokens
        ]
        db.add_all(rows)
        await db.commit()
        ids = [row.id for row in rows]

    made: list[tuple[BuilderTokenVerifier, AccessCacheListener, Redis]] = []
    for _ in range(2):
        client = Redis.from_url(redis_url, socket_timeout=1, socket_connect_timeout=1)
        verifier = BuilderTokenVerifier(app_sessions, pepper, ttl_seconds=60)
        pipeline = standard_pipeline(
            tokens=verifier,
            builders=DbBuilderDirectory(app_sessions, ttl_seconds=60),
            teams=DbTeamDirectory(app_sessions, ttl_seconds=60),
            windows=DbEventWindows(app_sessions, ttl_seconds=60),
        )
        listener = AccessCacheListener.for_pipeline(client, pipeline)
        await listener.start(ready_timeout=5)
        assert listener.subscribed.is_set()
        made.append((verifier, listener, client))
    try:
        for verifier, _, _ in made:
            for token in tokens:
                assert await verifier.verify(token) is not None  # cached for a minute

        # Without the announcement the caches would keep accepting it.
        async with app_sessions() as db:
            row = await db.get(BuilderToken, ids[0])
            assert row is not None
            await revoke_token(
                db, row, reason=RevokedReason.SIGNED_OUT, now=datetime.now(UTC),
                actor=audit.Actor.user(user_id),
            )  # fmt: skip
            assert revocations.pending(db) == {ids[0]}
            await db.commit()
            for verifier, _, _ in made:
                assert await verifier.verify(tokens[0]) is not None
            publisher = Redis.from_url(redis_url, socket_timeout=1, socket_connect_timeout=1)
            try:
                assert await revocations.announce(db, redis=publisher) == 1
            finally:
                await publisher.aclose()

        async def everywhere_refused() -> bool:
            return all([await v.verify(tokens[0]) is None for v, _, _ in made])

        assert await _until(everywhere_refused) < 2
        for verifier, _, _ in made:
            assert await verifier.verify(tokens[1]) is not None  # only that token
    finally:
        for _, listener, client in made:
            await listener.stop()
            await client.aclose()


async def test_a_commit_that_revokes_tokens_tells_every_replica_even_without_announce(
    redis_url: str,
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wipe-and-grant, a reset link and an email reclaim all end in ``revoke_all_credentials``.
    The commit itself announces what it revoked (``after_commit``), so a path that forgets
    ``announce`` still has every replica refuse the token within moments, not 45 s."""
    monkeypatch.setenv("PATHCREATORS_REDIS_URL", redis_url)
    get_settings.cache_clear()
    async with owner() as db:
        event_id, team_id, user_id = await _seed(db)
    pepper = secrets.token_bytes(32)
    token = new_builder_token()
    async with owner() as db:
        db.add(
            BuilderToken(
                token_hash=token_digest(pepper, token),
                user_id=user_id,
                team_id=team_id,
                event_id=event_id,
                client_name="Creator test",
                expires_at=datetime.now(UTC) + timedelta(hours=6),
            )
        )
        await db.commit()

    made: list[tuple[BuilderTokenVerifier, AccessCacheListener, Redis]] = []
    for _ in range(2):
        client = Redis.from_url(redis_url, socket_timeout=1, socket_connect_timeout=1)
        verifier = BuilderTokenVerifier(app_sessions, pepper, ttl_seconds=60)
        pipeline = standard_pipeline(
            tokens=verifier,
            builders=DbBuilderDirectory(app_sessions, ttl_seconds=60),
            teams=DbTeamDirectory(app_sessions, ttl_seconds=60),
            windows=DbEventWindows(app_sessions, ttl_seconds=60),
        )
        listener = AccessCacheListener.for_pipeline(client, pipeline)
        await listener.start(ready_timeout=5)
        made.append((verifier, listener, client))
    try:
        for verifier, _, _ in made:
            assert await verifier.verify(token) is not None  # cached for a minute
        async with owner() as db:
            await revoke_all_credentials(db, user_id, RevokedReason.ADMIN, datetime.now(UTC))
            await db.commit()  # and no announce()

        async def everywhere_refused() -> bool:
            return all([await v.verify(token) is None for v, _, _ in made])

        assert await _until(everywhere_refused) < 2
    finally:
        for _, listener, client in made:
            await listener.stop()
            await client.aclose()


def test_token_invalidations_round_trip() -> None:
    token_id = uuid.uuid4()
    change = Invalidation.decode(Invalidation("token", token_id=token_id).encode())
    assert change == Invalidation("token", token_id=token_id)
    assert Invalidation.decode('{"scope": "token"}').scope == "all"  # no id: drop everything
