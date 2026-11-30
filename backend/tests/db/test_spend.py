"""E13.S3 on Postgres, through the HTTP API: event setup refuses a spend cap below a team's
fixed costs from set-up to teardown (T1), team AI budgets are the cap minus those costs and are
enforced, prices are data (frozen for open events), and the console's spend breakdown (T2).

The story demo is ``test_demo_over_cap_event_is_refused_then_the_spend_breakdown_shows``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import func, select, text

from pathcreators.db.session import Database
from pathcreators.domain.audit.models import AuditEvent
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.gateway.quota.provision import ai_quota_of, rederive_event_quotas
from pathcreators.gateway.quota.service import DbQuotaSource
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.spend.costs import fixed_costs_of, max_ai_budget_micros
from pathcreators.spend.model import DEFAULT_PRICES, ai_budget_micros
from pathcreators.spend.models import SpendPrice
from tests.db._auth_support import AuthHarness
from tests.db._events_support import event_body
from tests.db.test_teams_api import People, auth, ok, people, problem, register, send

__all__ = ["auth", "people"]

ADMIN = "root@example.org"
MANAGER = "sam.manager@example.org"
OTHER_MANAGER = "olga.manager@example.org"
MICROS = 1_000_000


def database_of(auth: AuthHarness) -> Database:
    database: Database = auth.app.state.database
    return database


async def _reset_prices(auth: AuthHarness) -> None:
    """Prices are shared by the whole test session's database: put the defaults back, and the
    budgets of every event's teams with them."""
    async with database_of(auth).session() as db:
        await db.execute(text("DELETE FROM spend_prices"))
        await db.execute(text("DELETE FROM spend_event_prices"))
        for event_id in (await db.execute(select(Event.id))).scalars().all():
            await rederive_event_quotas(db, event_id)
        await db.commit()


@pytest.fixture(autouse=True)
async def default_prices(auth: AuthHarness) -> AsyncIterator[None]:
    await _reset_prices(auth)
    yield
    await _reset_prices(auth)


def tag() -> str:
    return uuid.uuid4().hex[:6]


async def granted(
    auth: AuthHarness, people: People, email: str, role: Role, event: str | None = None
) -> AuthHarness:
    client = await people(email)
    async with database_of(auth).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role, event_id=uuid.UUID(event) if event else None)
        await db.commit()
    return client


def weekend(starts_in: timedelta = timedelta(days=2), **overrides: Any) -> dict[str, Any]:
    """A two-day hackathon starting soon (teams approved now are inside the set-up lead): AI
    access open for 46 hours, two days of CI."""
    starts = datetime.now(UTC).replace(microsecond=0) + starts_in
    times = {
        "starts_at": starts,
        "ends_at": starts + timedelta(hours=48),
        "build_starts_at": starts + timedelta(hours=1),
        "window_opens_at": starts,
        "window_closes_at": starts + timedelta(hours=46),
    }
    body = event_body(name="Weekend Build Beirut", **{k: v.isoformat() for k, v in times.items()})
    body.update(overrides)
    return body


def expected_fixed(
    window_hours: float, design_requests: int = 200, ends_after_window_hours: float = 0
) -> Decimal:
    """A team's fixed costs at the default prices, set-up to teardown, for a window this long
    in an event that ends ``ends_after_window_hours`` after it."""
    opens = datetime(2030, 1, 1, tzinfo=UTC)
    event = SimpleNamespace(
        window_opens_at=opens,
        window_closes_at=opens + timedelta(hours=window_hours),
        ends_at=opens + timedelta(hours=window_hours + ends_after_window_hours),
        quota_design_requests=design_requests,
        spend_cap_usd=50,
    )
    return fixed_costs_of(event, DEFAULT_PRICES).total


async def approve_team(
    auth: AuthHarness, people: People, manager: AuthHarness, event_id: str, name: str
) -> str:
    leader = await people(f"{name.lower()}.leader@example.org")
    team_id: str = (await register(leader, event_id, name=name))["id"]
    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    return team_id


async def budget_of(auth: AuthHarness, team_id: str) -> int:
    async with database_of(auth).session() as db:
        quota = await ai_quota_of(db, uuid.UUID(team_id))
        assert quota is not None
        return quota.budget_micros


async def most_for(auth: AuthHarness, team_id: str) -> int:
    async with database_of(auth).session() as db:
        team = await db.get(Team, uuid.UUID(team_id))
        assert team is not None
        event = await db.get(Event, team.event_id)
        assert event is not None
        return await max_ai_budget_micros(db, event, team.id)


async def use_ai(auth: AuthHarness, team_id: str, usd: float) -> None:
    """What the gateway's metering writer does: add to the team's usage totals."""
    async with database_of(auth).session() as db:
        await db.execute(
            text("UPDATE team_quotas SET used_micros = :m WHERE team_id = :t"),
            {"m": int(usd * MICROS), "t": uuid.UUID(team_id)},
        )
        await db.commit()


async def open_now(auth: AuthHarness, event_id: str) -> None:
    """AI access opened an hour ago (straight in the table: the API won't move a past time)."""
    async with database_of(auth).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = now() - interval '1 hour',"
                " window_opens_at = now() - interval '1 hour',"
                " build_starts_at = now() - interval '30 minutes',"
                " window_closes_at = now() + interval '45 hours',"
                " ends_at = now() + interval '47 hours' WHERE id = :id"
            ),
            {"id": uuid.UUID(event_id)},
        )
        await db.commit()


async def set_database_limit(auth: AuthHarness, team_id: str, event_id: str, mb: int) -> None:
    async with database_of(auth).session() as db:
        env = (
            await db.execute(
                select(TeamEnvironment).where(TeamEnvironment.team_id == uuid.UUID(team_id))
            )
        ).scalar_one_or_none()
        if env is None:
            env = TeamEnvironment(
                team_id=uuid.UUID(team_id),
                event_id=uuid.UUID(event_id),
                state="ready",
                namespace=f"team-spend-{uuid.UUID(team_id).hex}",
                database_name=f"t_spend_{uuid.UUID(team_id).hex}",
            )
            db.add(env)
        env.database_size_limit_mb = mb
        await db.commit()


# --- the demo -----------------------------------------------------------------------------


async def test_demo_over_cap_event_is_refused_then_the_spend_breakdown_shows(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)

    # 1. A weekend event with a 1-dollar cap: a team's hosting, database and builds from set-up
    #    to teardown cost more than that, so it is refused, with what to do.
    fixed = expected_fixed(46, ends_after_window_hours=2)
    assert Decimal(5) < fixed < Decimal(20)
    name = f"Weekend Build {tag()}"
    refused = await send(admin, "POST", "/api/events", weekend(name=name, spend_cap_usd=1))
    message = problem(refused, 422, "invalid_event")
    assert message == "1 field needs attention."
    why = refused.json()["detail"]["fields"]["spend_cap_usd"]
    assert why.startswith("Each team's fixed costs come to about $")
    assert "from set-up to teardown" in why
    assert "hosting $" in why
    assert "database $" in why
    assert "CI $" in why
    assert "more than the $1 spend cap" in why
    assert "Raise the cap to at least $" in why
    assert "make AI access shorter" in why
    async with database_of(auth).session() as db:
        assert await db.scalar(select(Event.id).where(Event.name == name)) is None

    # 2. With a 50-dollar cap it saves, and says what is left for AI.
    event = await ok(admin, "POST", "/api/events", weekend(name=name, spend_cap_usd=50))
    spend = event["spend"]
    assert spend["within_cap"] is True
    assert spend["estimate"] is True
    assert spend["prices_frozen"] is False
    assert spend["window_hours"] == 46
    # Set-up lead, until the event ends (48 h: the close timers count from ends_at, 2 h after
    # the window), then the app kept 14 days and the database 30.
    assert spend["hosting_hours"] == 72 + 48 + 14 * 24
    assert spend["database_hours"] == 72 + 48 + 30 * 24
    assert spend["fixed_per_team"]["total_usd"] == round(float(fixed), 4)
    assert spend["fixed_per_team"]["ci_usd"] == 1.68  # (2 days x 90 + 30 set-up) x $0.008
    assert spend["fixed_per_team"]["design_usd"] == 0
    assert spend["ai_budget_per_team_usd"] == round(50 - float(fixed), 4)
    assert spend["min_ai_budget_usd"] == 1
    assert spend["minimum_cap_usd"] == int(fixed) + 2  # fixed costs plus $1, rounded up

    # 3. Two teams are approved: each AI budget is the cap minus the fixed costs.
    event_id = event["id"]
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event_id)
    lamplight = await approve_team(auth, people, sam, event_id, "Lamplight")
    harbour = await approve_team(auth, people, sam, event_id, "Harbour")
    assert await budget_of(auth, lamplight) == ai_budget_micros(
        50, fixed_costs_of(SimpleNamespace(**_times(event)), DEFAULT_PRICES)
    )
    assert await budget_of(auth, lamplight) == await most_for(auth, lamplight)

    # 4. Lamplight has used $12.50 of AI. The event manager views the breakdown.
    await use_ai(auth, lamplight, 12.5)
    breakdown = await ok(sam, "GET", f"/api/spend/events/{event_id}")
    assert breakdown["spend_cap_usd"] == 50
    assert breakdown["budget_line_usd"] == 10 * 50
    assert breakdown["estimate"] is True
    assert [t["team_name"] for t in breakdown["teams"]] == ["Lamplight", "Harbour"]
    first, second = breakdown["teams"]
    assert first["team_id"] == lamplight
    assert second["team_id"] == harbour
    assert first["ai_usd"] == 12.5
    assert second["ai_usd"] == 0
    assert first["design_usd"] is None  # until the design gateway (E10)
    assert first["ci_usd"] == 1.68
    assert first["hosting_usd"] > 0
    assert first["database_usd"] > 0
    assert first["total_usd"] == round(12.5 + float(fixed), 4)
    assert first["ceiling_usd"] <= 50  # the most it can cost, set-up to teardown
    assert first["over_cap"] is False
    assert first["database_limit_mb"] == 1024
    totals = breakdown["totals"]
    assert totals["ai_usd"] == 12.5
    assert totals["design_usd"] is None
    assert totals["ci_usd"] == 3.36
    assert totals["total_usd"] == round(first["total_usd"] + second["total_usd"], 4)
    assert {p["key"] for p in breakdown["prices"]} == set(DEFAULT_PRICES)
    assert all(p["estimate"] for p in breakdown["prices"])


def _times(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "window_opens_at": datetime.fromisoformat(event["window_opens_at"]),
        "window_closes_at": datetime.fromisoformat(event["window_closes_at"]),
        "ends_at": datetime.fromisoformat(event["ends_at"]),
        "quota_design_requests": event["default_quotas"]["design_requests"],
        "spend_cap_usd": event["spend_cap_usd"],
    }


# --- T1: event setup ------------------------------------------------------------------------


async def test_edits_are_checked_when_the_cap_window_or_design_quota_moves(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    night = await ok(admin, "POST", "/api/events", event_body(spend_cap_usd=50))
    minimum = night["spend"]["minimum_cap_usd"]
    url = f"/api/events/{night['id']}"
    await ok(admin, "PATCH", url, {"spend_cap_usd": minimum})
    lower = await send(admin, "PATCH", url, {"spend_cap_usd": minimum - 1})
    problem(lower, 422, "invalid_event")
    assert "minimum AI budget" in lower.json()["detail"]["fields"]["spend_cap_usd"]

    # A longer window (another day of builds, more hosting) no longer fits.
    ends = datetime.fromisoformat(night["ends_at"]) + timedelta(hours=24)
    closes = datetime.fromisoformat(night["window_closes_at"]) + timedelta(hours=20)
    longer = await send(
        admin, "PATCH", url, {"ends_at": ends.isoformat(), "window_closes_at": closes.isoformat()}
    )
    problem(longer, 422, "invalid_event")
    assert set(longer.json()["detail"]["fields"]) == {"spend_cap_usd"}

    # Design searches are free until the design gateway prices them...
    await ok(admin, "PATCH", url, {"default_quotas": {"design_requests": 1000}})
    # ...an admin prices them, and a bigger design quota no longer fits.
    await ok(admin, "PUT", "/api/spend/prices/design_usd_per_request", {"value": "0.001"})
    bigger = await send(admin, "PATCH", url, {"default_quotas": {"design_requests": 5000}})
    problem(bigger, 422, "invalid_event")
    assert "design $5.00" in bigger.json()["detail"]["fields"]["spend_cap_usd"]


async def test_an_over_cap_event_still_takes_edits_that_dont_make_it_worse(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    night = await ok(admin, "POST", "/api/events", event_body(spend_cap_usd=20))
    url = f"/api/events/{night['id']}"
    # Builds now cost 10 cents a minute: the event (not open yet) is over its cap.
    await ok(admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "0.1"})
    over = await ok(admin, "GET", url)
    assert over["spend"]["within_cap"] is False
    assert over["spend"]["ai_budget_per_team_usd"] < 1

    renamed = await ok(admin, "PATCH", url, {"name": "Build Night Tripoli"})  # unrelated
    assert renamed["spend"]["within_cap"] is False
    raised = await ok(admin, "PATCH", url, {"spend_cap_usd": 21})  # better, still over
    assert raised["spend"]["within_cap"] is False
    closes = datetime.fromisoformat(night["window_closes_at"]) - timedelta(hours=2)
    await ok(admin, "PATCH", url, {"window_closes_at": closes.isoformat()})  # shorter: cheaper
    worse = await send(admin, "PATCH", url, {"spend_cap_usd": 20})
    problem(worse, 422, "invalid_event")
    fixed = await ok(admin, "PATCH", url, {"spend_cap_usd": over["spend"]["minimum_cap_usd"]})
    assert fixed["spend"]["within_cap"] is True


async def test_only_an_admin_raises_the_cap_once_ai_access_opens(
    auth: AuthHarness, people: People
) -> None:
    """E14.S6 R-20: before AI access opens a manager sets the cap freely; after, they may only
    lower it (that can only save money). Raising it again is an admin's call."""
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    night = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=200))
    url = f"/api/events/{night['id']}"
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, night["id"])
    await ok(sam, "PATCH", url, {"spend_cap_usd": 300})  # not open yet: fine

    await open_now(auth, night["id"])
    raised = await send(sam, "PATCH", url, {"spend_cap_usd": 100_000})
    problem(raised, 403, "spend_cap_admin_only")
    assert set(raised.json()["detail"]["fields"]) == {"spend_cap_usd"}
    assert (await ok(sam, "GET", url))["spend_cap_usd"] == 300
    lowered = await ok(sam, "PATCH", url, {"spend_cap_usd": 250})
    assert lowered["spend_cap_usd"] == 250
    assert (await ok(admin, "PATCH", url, {"spend_cap_usd": 400}))["spend_cap_usd"] == 400
    # Other open-event edits stay with the manager.
    assert (await ok(sam, "PATCH", url, {"max_teams": 12}))["max_teams"] == 12


async def test_extending_ai_access_must_still_fit_in_the_cap(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", event_body(spend_cap_usd=50))
    url = f"/api/events/{event['id']}"
    tight = await ok(admin, "PATCH", url, {"spend_cap_usd": event["spend"]["minimum_cap_usd"]})
    closes = datetime.fromisoformat(event["window_closes_at"]) + timedelta(hours=20)
    refused = await send(admin, "POST", f"{url}/window/extend", {"closes_at": closes.isoformat()})
    message = problem(refused, 422, "invalid_window")
    assert f"${tight['spend_cap_usd']} spend cap" in message
    assert refused.json()["detail"]["fields"] == {"closes_at": message}

    await ok(admin, "PATCH", url, {"spend_cap_usd": tight["spend_cap_usd"] + 5})
    extended = await ok(admin, "POST", f"{url}/window/extend", {"closes_at": closes.isoformat()})
    assert extended["spend"]["fixed_per_team"]["ci_usd"] == 1.68  # two days of builds now


# --- budgets are the cap minus the team's own fixed costs, and enforced --------------------


async def test_a_bigger_database_or_an_early_approval_means_less_ai(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=50))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    lamplight = await approve_team(auth, people, sam, event["id"], "Lamplight")
    harbour = await approve_team(auth, people, sam, event["id"], "Harbour")
    assert await budget_of(auth, lamplight) == await budget_of(auth, harbour)

    # Harbour's database limit is raised to 4 GiB: its budget follows on the next re-derive.
    await set_database_limit(auth, harbour, event["id"], 4096)
    await ok(admin, "PATCH", f"/api/events/{event['id']}", {"spend_cap_usd": 51})
    small, big = await budget_of(auth, lamplight), await budget_of(auth, harbour)
    assert big < small
    assert big == await most_for(auth, harbour)
    breakdown = await ok(sam, "GET", f"/api/spend/events/{event['id']}")
    harbour_row = next(t for t in breakdown["teams"] if t["team_id"] == harbour)
    assert harbour_row["database_limit_mb"] == 4096
    assert harbour_row["ceiling_usd"] <= 51

    # A team approved a month before its event is hosted for that month too.
    early_event = await ok(
        admin, "POST", "/api/events", weekend(starts_in=timedelta(days=30), name="Later Build")
    )
    early_manager = await granted(
        auth, people, OTHER_MANAGER, Role.EVENT_MANAGER, early_event["id"]
    )
    early = await approve_team(auth, people, early_manager, early_event["id"], "Early")
    assert await budget_of(auth, early) < small
    assert await budget_of(auth, early) == await most_for(auth, early)


async def test_the_gateway_clamps_ai_to_the_cap_minus_fixed_costs(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=50))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    team = await approve_team(auth, people, sam, event["id"], "Lamplight")
    # A budget someone set straight in the table, above what the cap allows.
    async with database_of(auth).session() as db:
        await db.execute(
            text(
                "UPDATE team_quotas SET budget_micros = 50000000, source = 'manual'"
                " WHERE team_id = :t"
            ),
            {"t": uuid.UUID(team)},
        )
        await db.commit()
    source = DbQuotaSource(database_of(auth).session, ttl_seconds=0)
    state = await source.quota_for(uuid.UUID(team))
    assert state is not None
    assert state.budget_micros == 50 * MICROS
    assert state.effective_budget == await most_for(auth, team) < 50 * MICROS
    assert state.capped_by_spend_cap is True


async def test_usage_views_and_alerts_measure_against_what_the_gateway_enforces(
    auth: AuthHarness, people: People
) -> None:
    """A budget above the cap minus fixed costs (set before the checks existed, or straight in
    the table) is clamped by the gateway, so the team page, the console overview and therefore
    the 80 % / 100 % alerts (E12.S3, which reuse the overview) must measure against the clamp."""
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=50))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    team = await approve_team(auth, people, sam, event["id"], "Lamplight")
    most = await most_for(auth, team)
    async with database_of(auth).session() as db:
        await db.execute(
            text(
                "UPDATE team_quotas SET budget_micros = 50000000, source = 'manual',"
                " used_micros = :u WHERE team_id = :t"
            ),
            {"u": -(-most * 85 // 100), "t": uuid.UUID(team)},  # 85 % of what is enforced
        )
        await db.commit()

    page = await ok(sam, "GET", f"/api/ai-usage/teams/{team}")
    assert page["budget_usd"] == round(most / MICROS, 4)
    assert page["percent_used"] == 85
    assert page["limiting"] == "spend_cap"
    assert page["status"] == "near_limit"

    overview = await ok(sam, "GET", f"/api/console-overview/events/{event['id']}")
    (row,) = overview["teams"]
    assert row["ai"]["percent_used"] == 85
    assert "budget_high" in row["attention"]  # what quota_80 fires on


# --- prices are data, frozen once an event opens ----------------------------------------


async def test_admins_change_prices_and_budgets_of_events_not_yet_open_follow(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=50))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    team = await approve_team(auth, people, sam, event["id"], "Lamplight")
    before = await budget_of(auth, team)

    prices = await ok(admin, "GET", "/api/spend/prices")
    ci = next(p for p in prices if p["key"] == "ci_usd_per_minute")
    assert ci == {
        "key": "ci_usd_per_minute",
        "label": "CI minutes",
        "unit": "USD per build minute",
        "value": 0.008,
        "default": 0.008,
        "estimate": True,
        "changed": False,
        "source": ci["source"],
        "note": None,
    }
    assert "ADR-004" in ci["source"]

    # Managers can read prices but not change them.
    assert (await send(sam, "GET", "/api/spend/prices")).status_code == 403  # per-event only
    platform = await granted(auth, people, OTHER_MANAGER, Role.EVENT_MANAGER)
    assert (await send(platform, "GET", "/api/spend/prices")).status_code == 200
    put = await send(platform, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "0.01"})
    assert put.status_code == 403
    missing = await send(admin, "PUT", "/api/spend/prices/gold_per_ounce", {"value": "1"})
    problem(missing, 404, "not_found")
    negative = await send(admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "-1"})
    assert negative.status_code == 422
    too_big = await send(
        admin, "PUT", "/api/spend/prices/ci_minutes_per_team_day", {"value": "1e9"}
    )
    problem(too_big, 422, "invalid_price")
    too_fine = await send(
        admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "0.0000001"}
    )
    assert problem(too_fine, 422, "invalid_price") == "Use at most 6 decimal places."

    # A dry run says what would happen and saves nothing.
    preview = await ok(
        admin, "PUT", "/api/spend/prices/ci_usd_per_minute?dry_run=true", {"value": "0.01"}
    )
    assert preview["dry_run"] is True
    mine = next(e for e in preview["events"] if e["id"] == event["id"])
    (change,) = mine["teams"]
    assert change["team_id"] == team
    assert change["budget_from_usd"] == round(before / MICROS, 4)
    assert change["budget_to_usd"] == round((before - 210 * 2_000) / MICROS, 4)
    assert await budget_of(auth, team) == before
    assert (await ok(admin, "GET", "/api/spend/prices"))[4]["changed"] is False

    # A confirmed quote: CI now costs a cent a minute. The event isn't open: its budget follows.
    saved = await ok(
        admin,
        "PUT",
        "/api/spend/prices/ci_usd_per_minute",
        {"value": "0.01", "confirmed": True, "note": "GitHub invoice, Nov"},
    )
    assert saved["dry_run"] is False
    assert saved["price"]["value"] == 0.01
    assert saved["price"]["estimate"] is False
    assert saved["price"]["changed"] is True
    assert await budget_of(auth, team) == before - 210 * 2_000  # 210 minutes x $0.002
    async with database_of(auth).session() as db:
        entry = (
            await db.execute(
                select(AuditEvent)
                .where(AuditEvent.action == "spend.price_set")
                .order_by(AuditEvent.seq.desc())
                .limit(1)
            )
        ).scalar_one()
        assert entry.target_id == "ci_usd_per_minute"
        assert entry.details["from"] == "0.008"
        assert entry.details["to"] == "0.01"
        assert entry.details["confirmed"] is True
        assert entry.details["note_given"] is True
        assert "invoice" not in str(entry.details)

    # Saving again updates the one row (an upsert, safe for two first saves at once).
    await ok(admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "0.009"})
    async with database_of(auth).session() as db:
        rows = await db.scalar(
            select(func.count())
            .select_from(SpendPrice)
            .where(SpendPrice.key == "ci_usd_per_minute")
        )
        assert rows == 1

    # A price so high the event's cap no longer covers it: named, and its budget goes to 0.
    over = await ok(admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "1"})
    assert event["id"] in [e["id"] for e in over["events_over_cap"]]
    assert await budget_of(auth, team) == 0
    breakdown = await ok(sam, "GET", f"/api/spend/events/{event['id']}")
    assert breakdown["teams"][0]["over_cap"] is True
    assert breakdown["summary"]["within_cap"] is False


async def test_open_events_keep_the_prices_they_opened_with(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=50))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    team = await approve_team(auth, people, sam, event["id"], "Lamplight")
    await open_now(auth, event["id"])
    url = f"/api/events/{event['id']}"
    before_summary = (await ok(admin, "GET", url))["spend"]
    before_budget = await budget_of(auth, team)

    change = await ok(admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "1"})
    assert event["id"] not in [e["id"] for e in change["events"]]  # open: not affected
    assert await budget_of(auth, team) == before_budget
    after = (await ok(admin, "GET", url))["spend"]
    assert after["prices_frozen"] is True
    assert after["fixed_per_team"] == before_summary["fixed_per_team"]
    breakdown = await ok(sam, "GET", f"/api/spend/events/{event['id']}")
    ci = next(p for p in breakdown["prices"] if p["key"] == "ci_usd_per_minute")
    assert ci["value"] == 0.008  # the price it opened with

    # A cap change after opening re-derives with the frozen prices, not today's.
    await ok(admin, "PATCH", url, {"spend_cap_usd": 60})
    assert await budget_of(auth, team) == before_budget + 10 * MICROS


async def test_a_budget_is_never_lowered_below_what_the_team_used(
    auth: AuthHarness, people: People
) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend(spend_cap_usd=50))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    team = await approve_team(auth, people, sam, event["id"], "Lamplight")
    await use_ai(auth, team, 30)  # a test-night before the event, say

    await ok(admin, "PUT", "/api/spend/prices/ci_usd_per_minute", {"value": "0.1"})  # ~$21 CI
    assert await most_for(auth, team) < 30 * MICROS
    assert await budget_of(auth, team) == 30 * MICROS  # kept at what it used: AI pauses

    await ok(admin, "PATCH", f"/api/events/{event['id']}", {"spend_cap_usd": 45})
    assert await budget_of(auth, team) == 30 * MICROS  # the event.updated path too


# --- T2: who sees the breakdown -------------------------------------------------------------


async def test_only_the_events_managers_see_its_spend(auth: AuthHarness, people: People) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend())
    elsewhere = await ok(admin, "POST", "/api/events", weekend(name="Another Night"))
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    team = await approve_team(auth, people, sam, event["id"], "Lamplight")
    leader = await people("lamplight.leader@example.org")
    other = await granted(auth, people, OTHER_MANAGER, Role.EVENT_MANAGER, elsewhere["id"])

    url = f"/api/spend/events/{event['id']}"
    allowed = await send(sam, "GET", url)
    assert allowed.status_code == 200
    assert allowed.headers["cache-control"] == "no-store"
    assert [t["team_id"] for t in allowed.json()["teams"]] == [team]
    assert (await send(leader, "GET", url)).status_code == 403
    assert (await send(other, "GET", url)).status_code == 403
    assert (await send(admin, "GET", url)).status_code == 200
    unknown = await send(admin, "GET", f"/api/spend/events/{uuid.uuid4()}")
    problem(unknown, 404, "not_found")
    assert (await auth.client.get(url)).status_code == 401


async def test_pending_and_rejected_teams_cost_nothing(auth: AuthHarness, people: People) -> None:
    admin = await granted(auth, people, ADMIN, Role.ADMIN)
    event = await ok(admin, "POST", "/api/events", weekend())
    sam = await granted(auth, people, MANAGER, Role.EVENT_MANAGER, event["id"])
    pending = await people("pending.leader@example.org")
    await register(pending, event["id"], name="Pending")
    rejected = await people("rejected.leader@example.org")
    rejected_id = (await register(rejected, event["id"], name="Rejected"))["id"]
    await ok(sam, "POST", f"/api/teams/{rejected_id}/reject", {"reason": "Not a real team."})
    breakdown = await ok(sam, "GET", f"/api/spend/events/{event['id']}")
    assert breakdown["teams"] == []
    assert breakdown["totals"]["total_usd"] == 0
