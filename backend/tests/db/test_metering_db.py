"""E06.S3 end to end on Postgres: approval creates the team's AI quota (T2), the gateway's
usage reaches the database in batches and the team page (T1, T5), the quota is enforced from
the database (T3), and the price table is data.

The gateway runs with its default, database-backed access pipeline and a real builder token
from the device flow; the caches are 0 s so each step shows at once.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr
from sqlalchemy import func, select, text

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.pricing.prices import DEFAULT_PRICES
from pathcreators.domain.pricing.service import DbPriceSource, add_price, list_prices
from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.metering.models import AIUsageRecord
from pathcreators.gateway.metering.writer import BufferedUsageWriter
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.gateway.proxy.usage import UsageRecord
from pathcreators.gateway.quota.jobs import ensure_missing_quotas
from pathcreators.gateway.quota.models import TeamQuota
from pathcreators.gateway.quota.provision import ai_quota_of, ensure_team_quota
from pathcreators.settings import get_settings
from pathcreators.spend.costs import max_ai_budget_micros
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, approved_team, auth, clock, sign_in_creator
from tests.db.test_team_approval import manager_of, team_with_builder
from tests.db.test_teams_api import DANIEL, People, ok, people, send, start_event_now
from tests.gateway.conftest import msg_body
from tests.gateway.fakes import anthropic_upstream

__all__ = ["auth", "clock", "people"]

STRANGER = "stranger@example.org"


async def budget_for(auth: AuthHarness, team_id: str) -> int:
    """E13.S3: the AI budget is the spend cap minus the team's fixed costs from set-up to
    teardown (``spend.costs``), worked out the same way."""
    from pathcreators.domain.events.models import Event
    from pathcreators.domain.teams.models import Team

    async with database_of(auth).session() as db:
        team = await db.get(Team, uuid.UUID(team_id))
        assert team is not None
        event = await db.get(Event, team.event_id)
        assert event is not None
        return await max_ai_budget_micros(db, event, team.id)


def database_of(auth: AuthHarness) -> Database:
    database: Database = auth.app.state.database
    return database


async def quota_row(auth: AuthHarness, team_id: str) -> TeamQuota | None:
    async with database_of(auth).session() as db:
        return await ai_quota_of(db, uuid.UUID(team_id))


@asynccontextmanager
async def gateway_on(
    app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[httpx.AsyncClient, Any, BufferedUsageWriter]]:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    monkeypatch.setenv("PATHCREATORS_QUOTA_CACHE_SECONDS", "0")
    monkeypatch.setenv("PATHCREATORS_METERING_FLUSH_SECONDS", "60")  # flushed by hand here
    get_settings.cache_clear()
    pool_key = "sk-fake-" + secrets.token_hex(12)
    fake = anthropic_upstream.create_app("anthropic-1", pool_key)
    credential_id = uuid.uuid4()
    app = create_gateway(
        upstreams=StaticUpstreamSource(
            [
                UpstreamSpec(
                    name="anthropic-1",
                    type=UpstreamType.ANTHROPIC_API,
                    base_url="http://anthropic.test",
                    credential_id=credential_id,
                )
            ]
        ),
        credentials=StaticCredentialResolver({credential_id: pool_key}),
        policies=StaticPolicySource(RoutingPolicy()),
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        http_client=lambda: httpx.AsyncClient(
            mounts={"http://anthropic.test": httpx.ASGITransport(app=fake)}
        ),
    )
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            yield client, fake.state.fake, app.state.usage_writer
    get_settings.cache_clear()


def headers(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}", "x-api-key": token}


async def test_approval_creates_the_team_quota_from_the_event_defaults(
    auth: AuthHarness, people: People
) -> None:
    """T2: ``team.approved`` → the outbox subscriber → a quota from the event's defaults
    (spend cap 50 USD minus the fixed costs, E13.S3; 1000 tokens and 100 requests from
    default_quotas)."""
    event_id, team_id = await team_with_builder(auth, people)
    assert await quota_row(auth, team_id) is None, "pending teams get no quota"
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    quota = await quota_row(auth, team_id)
    assert quota is not None
    assert (quota.budget_micros, quota.unit, quota.service) == (
        await budget_for(auth, team_id),
        "usd_micros",
        "ai",
    )
    assert 30_000_000 < quota.budget_micros < 50_000_000
    assert (quota.token_limit, quota.request_limit) == (1000, 100)
    assert (quota.rate_per_minute, quota.burst, quota.max_concurrent) == (120, 60, 12)
    assert quota.source == "event_defaults"
    assert str(quota.event_id) == event_id

    # Idempotent, and never overwrites a manager's change.
    async with database_of(auth).session() as db:
        await db.execute(
            text("UPDATE team_quotas SET budget_micros = 7, source = 'manual' WHERE id = :id"),
            {"id": quota.id},
        )
        again = await ensure_team_quota(db, uuid.UUID(team_id))
        await db.commit()
        assert again is not None
        assert (again.id, again.budget_micros) == (quota.id, 7)
        count = await db.scalar(select(func.count()).select_from(TeamQuota))
        assert count == 1


async def test_a_retried_approval_re_checks_the_team(auth: AuthHarness, people: People) -> None:
    """A late ``team.approved`` for a team rejected since creates nothing."""
    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/reject", {"reason": "Not a real team."})
    async with database_of(auth).session() as db:
        assert await ensure_team_quota(db, uuid.UUID(team_id)) is None
        await db.commit()
    assert await quota_row(auth, team_id) is None


async def test_the_sweep_gives_every_approved_team_its_quota(
    auth: AuthHarness, people: People
) -> None:
    _event_id, team_id = await approved_team(auth, people)
    async with database_of(auth).session() as db:
        await db.execute(
            text("DELETE FROM team_quotas WHERE team_id = :t"), {"t": uuid.UUID(team_id)}
        )
        await db.commit()
    ctx = SimpleNamespace(database=database_of(auth))
    await ensure_missing_quotas(ctx, {})  # type: ignore[arg-type]
    assert await quota_row(auth, team_id) is not None


async def test_usage_reaches_the_database_the_team_page_and_creator_status(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event_id, team_id = await approved_team(auth, people)
    await start_event_now(auth, event_id)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]

        async with gateway_on(app_database_url, monkeypatch) as (gateway, upstream, writer):
            for n in range(2):
                body = msg_body(f"MOCK:WRITE path=/work/{n}.txt content=secret-{n}")
                r = await gateway.post("/v1/messages", json=body, headers=headers(token))
                assert r.status_code == 200, r.text
            assert writer.pending == 2, "buffered: no database write per request"
            await writer.flush()

            async with database_of(auth).session() as db:
                rows = (
                    (
                        await db.execute(
                            select(AIUsageRecord).where(AIUsageRecord.team_id == uuid.UUID(team_id))
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(rows) == 2
                assert {r.upstream for r in rows} == {"anthropic-1"}
                assert {str(r.event_id) for r in rows} == {event_id}
                assert all(r.cost_micros > 0 and r.output_tokens > 1 for r in rows)
                assert all(r.outcome == "ok" and r.complete for r in rows)
                quota = await ai_quota_of(db, uuid.UUID(team_id))
                assert quota is not None
                assert quota.used_micros == sum(r.cost_micros for r in rows)
                assert quota.used_requests == 2
                assert quota.last_used_at is not None
                dump = " ".join(str(v) for r in rows for v in vars(r).values())
                assert "secret-" not in dump
                assert "MOCK:" not in dump

            # The team page (members) and `creator status` (builder token).
            mine = await ok(daniel, "GET", f"/api/ai-usage/teams/{team_id}")
            assert mine["status"] == "ok"
            assert mine["used_usd"] == round(quota.used_micros / 1e6, 4)
            assert mine["budget_usd"] == round(quota.budget_micros / 1e6, 4)
            assert mine["requests_used"] == 2
            assert mine["requests_limit"] == 100
            assert mine["message"].startswith("Your team has used")
            cli = await terminal.client.get(
                "/api/ai-usage/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert cli.status_code == 200
            assert cli.json() == mine
            assert cli.headers["cache-control"] == "no-store"
            refused = await terminal.client.get(
                "/api/ai-usage/me", headers={"Authorization": "Bearer pcb_nope"}
            )
            assert refused.status_code == 401

            # A manager lowers the team's budget below what it used: refused at once.
            async with database_of(auth).session() as db:
                await db.execute(
                    text("UPDATE team_quotas SET budget_micros = 10 WHERE team_id = :t"),
                    {"t": uuid.UUID(team_id)},
                )
                await db.commit()
            calls = len(upstream.requests)
            r = await gateway.post("/v1/messages", json=msg_body("hi"), headers=headers(token))
            assert r.status_code == 429
            assert r.json()["error"]["pathcreators_code"] == "quota_exhausted"
            assert "team quota reached" in r.json()["error"]["message"]
            assert len(upstream.requests) == calls
            page = await ok(daniel, "GET", f"/api/ai-usage/teams/{team_id}")
            assert (page["status"], page["percent_used"]) == ("reached", 100)


async def test_who_sees_a_teams_ai_usage(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await approved_team(auth, people)
    stranger = await people(STRANGER)
    hidden = await send(stranger, "GET", f"/api/ai-usage/teams/{team_id}")
    missing = await send(stranger, "GET", f"/api/ai-usage/teams/{uuid.uuid4()}")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    assert (
        await send(stranger, "GET", f"/api/ai-usage/events/{event_id}/teams")
    ).status_code == 403

    sam = await manager_of(auth, people, event_id)
    one = await ok(sam, "GET", f"/api/ai-usage/teams/{team_id}")
    assert one["team_name"] == "Lamplight"
    listing = await ok(sam, "GET", f"/api/ai-usage/events/{event_id}/teams")
    assert [t["team_id"] for t in listing["teams"]] == [team_id]


async def test_the_seeded_prices_are_the_documented_defaults(auth: AuthHarness) -> None:
    async with database_of(auth).session() as db:
        rows = await list_prices(db)
    seeded = {
        (r.model, r.upstream): (r.input_usd_per_mtok, r.output_usd_per_mtok,
                                r.cache_write_usd_per_mtok, r.cache_read_usd_per_mtok)
        for r in rows
    }  # fmt: skip
    expected = {
        (p.model, p.upstream): (p.input, p.output, p.cache_write, p.cache_read)
        for p in DEFAULT_PRICES
    }
    assert seeded == expected


async def test_a_new_price_applies_from_its_date_without_a_deploy(auth: AuthHarness) -> None:
    database = database_of(auth)
    source = DbPriceSource(database.session, ttl_seconds=3600)
    await source.refresh()
    before = (await source.book()).price_for("claude-opus-5-5")
    assert before.input == Decimal("4")
    async with database.session() as db:
        await add_price(
            db,
            model="claude-opus-5-5*",
            input_usd=Decimal("3"),
            output_usd=Decimal("15"),
            effective_from=datetime.now(UTC) - timedelta(seconds=1),
            note="test",
            actor=audit.Actor.system("test"),
        )
        await db.commit()
    assert (await source.book()).price_for("claude-opus-5-5").input == Decimal("4"), (
        "pricing reads memory only; the background refresh picks the change up"
    )
    await source.refresh()
    after = (await source.book()).price_for("claude-opus-5-5")
    assert (after.input, after.cache_write, after.cache_read) == (
        Decimal("3"),
        Decimal("3.75"),
        Decimal("0.3"),
    )
    assert after.ref
    assert after.ref != "default"
    async with database.session() as db:
        await db.execute(text("DELETE FROM model_prices WHERE note = 'test'"))
        await db.commit()


async def test_one_bad_row_does_not_block_the_batch(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await approved_team(auth, people)
    writer = BufferedUsageWriter(database_of(auth).session)
    good = UsageRecord(
        route="/v1/messages",
        started_at=datetime.now(UTC).timestamp(),
        team_id=uuid.UUID(team_id),
        event_id=uuid.UUID(event_id),
        outcome="ok",
        cost_micros=5,
    )
    bad = UsageRecord(
        **{**vars(good), "builder_id": uuid.uuid4(), "record_id": uuid.uuid4()}
    )  # no such user
    writer.add(good)
    writer.add(bad)
    await writer.flush()
    assert writer.pending == 0
    quota = await quota_row(auth, team_id)
    assert quota is not None
    assert quota.used_micros == 5


async def test_usage_records_forget_who_after_the_retention_window(
    auth: AuthHarness, people: People
) -> None:
    """NFR-11 / D-10: 30 days after the event ends, usage rows keep the team, event, model,
    upstream and cost but no longer say which builder (or token) made each request. Before
    that, a member's export shows their own usage."""
    from pathcreators.gateway.metering.retention import export_usage, usage_retention
    from pathcreators.gateway.metering.settings import MeteringSettings
    from pathcreators.gateway.metering.writer import BufferedUsageWriter as Writer

    event_id, team_id = await approved_team(auth, people)
    database = database_of(auth)
    async with database.session() as db:
        daniel = await db.scalar(
            text("SELECT user_id FROM memberships WHERE team_id = :t AND is_builder"),
            {"t": uuid.UUID(team_id)},
        )
    writer = Writer(database.session)
    for n in range(3):
        writer.add(
            UsageRecord(
                route="/v1/messages",
                started_at=datetime.now(UTC).timestamp(),
                team_id=uuid.UUID(team_id),
                event_id=uuid.UUID(event_id),
                builder_id=daniel,
                token_id=uuid.uuid4(),
                served_model="claude-opus-5-5",
                upstream="anthropic-1",
                outcome="ok",
                input_tokens=100 + n,
                output_tokens=10,
                cost_micros=600,
            )
        )
    await writer.flush()

    async with database.session() as db:
        exported = await export_usage(db, daniel)
        assert len(exported) == 1
        assert exported[0]["requests"] == 3
        assert exported[0]["cost_usd"] == 0.0018
        assert exported[0]["model"] == "claude-opus-5-5"
        assert await export_usage(db, uuid.uuid4()) == []

        now = datetime.now(UTC)
        assert await usage_retention(db, now) == 0, "the event hasn't ended"
        await db.execute(
            text(
                "UPDATE events SET starts_at = starts_at - interval '120 days',"
                " ends_at = ends_at - interval '120 days',"
                " build_starts_at = build_starts_at - interval '120 days',"
                " window_opens_at = window_opens_at - interval '120 days',"
                " window_closes_at = window_closes_at - interval '120 days' WHERE id = :e"
            ),
            {"e": uuid.UUID(event_id)},
        )
        assert await usage_retention(db, now) == 3
        assert await usage_retention(db, now) == 0, "idempotent"
        left = (
            (
                await db.execute(
                    select(AIUsageRecord).where(AIUsageRecord.team_id == uuid.UUID(team_id))
                )
            )
            .scalars()
            .all()
        )
        assert len(left) == 3
        assert {(r.builder_id, r.token_id) for r in left} == {(None, None)}
        assert {r.cost_micros for r in left} == {600}
        assert await export_usage(db, daniel) == []

        # Optionally the anonymised rows go too; the team totals never do.
        settings = MeteringSettings(metering_usage_record_days=60)
        assert await usage_retention(db, now, settings=settings) == 3
        await db.commit()
    quota = await quota_row(auth, team_id)
    assert quota is not None
    assert quota.used_micros == 1800


async def test_a_retried_write_never_counts_a_request_twice(
    auth: AuthHarness, people: People
) -> None:
    """The idempotency key: a batch written again (the commit's answer was lost) adds
    nothing, rows or totals."""
    event_id, team_id = await approved_team(auth, people)
    writer = BufferedUsageWriter(database_of(auth).session)
    usage = UsageRecord(
        route="/v1/messages",
        started_at=datetime.now(UTC).timestamp(),
        team_id=uuid.UUID(team_id),
        event_id=uuid.UUID(event_id),
        outcome="ok",
        cost_micros=7,
    )
    writer.add(usage)
    writer.add(usage)  # the same request twice in one batch
    await writer.flush()
    writer.add(usage)  # and again later
    await writer.flush()
    async with database_of(auth).session() as db:
        count = await db.scalar(
            select(func.count()).where(AIUsageRecord.record_id == usage.record_id)
        )
    assert count == 1
    quota = await quota_row(auth, team_id)
    assert quota is not None
    assert (quota.used_micros, quota.used_requests) == (7, 1)


async def test_event_default_changes_reach_quotas_on_the_defaults_only(
    auth: AuthHarness, people: People
) -> None:
    """A manager changes the event's spend cap and AI token default: a team quota still on
    the defaults follows (``event.updated`` through the outbox); a manager's own quota
    doesn't."""
    event_id, team_id = await approved_team(auth, people)
    sam = await manager_of(auth, people, event_id)
    await ok(
        sam,
        "PATCH",
        f"/api/events/{event_id}",
        {"spend_cap_usd": 100, "default_quotas": {"ai_tokens": 5000}},
    )
    quota = await quota_row(auth, team_id)
    assert quota is not None
    assert (quota.budget_micros, quota.token_limit, quota.request_limit) == (
        await budget_for(auth, team_id),
        5000,
        100,
    )

    async with database_of(auth).session() as db:
        await db.execute(
            text("UPDATE team_quotas SET budget_micros = 1234, source = 'manual' WHERE id = :q"),
            {"q": quota.id},
        )
        await db.commit()
    await ok(sam, "PATCH", f"/api/events/{event_id}", {"spend_cap_usd": 20})
    quota = await quota_row(auth, team_id)
    assert quota is not None
    assert (quota.budget_micros, quota.token_limit, quota.source) == (1234, 5000, "manual")


async def test_other_teams_and_other_events_managers_see_nothing(
    auth: AuthHarness, people: People
) -> None:
    from tests.db.test_teams_api import make_event, register

    event_id, team_id = await approved_team(auth, people)
    rival = await people("rival.leader@example.org")
    rival_team = (await register(rival, event_id, name="Rivals"))["id"]
    assert (await send(rival, "GET", f"/api/ai-usage/teams/{team_id}")).status_code == 404
    assert (await send(rival, "GET", f"/api/ai-usage/teams/{rival_team}")).status_code == 200

    elsewhere = await make_event(auth, name="Another Night")
    other_manager = await manager_of(auth, people, elsewhere, email="other.manager@example.org")
    assert (await send(other_manager, "GET", f"/api/ai-usage/teams/{team_id}")).status_code == 404
    listing = await send(other_manager, "GET", f"/api/ai-usage/events/{event_id}/teams")
    assert listing.status_code == 403
    assert (
        await send(other_manager, "GET", f"/api/ai-usage/events/{elsewhere}/teams")
    ).status_code == 200
