"""The console overview API (E12.S1, OPS-01) on a real database, as the least-privilege app role.

The story demo, API side, is ``test_demo_a_seeded_50_team_event_loads_in_under_3_seconds``: a
50-team event (6 people per team, with intakes, environments, repositories, invitations,
Creator sign-ins, AI quotas and usage, deploys and help requests) answers well inside 3 seconds,
and filtering to "needs attention" finds exactly the teams with planted problems. The browser
side is ``frontend/e2e/console-overview-demo.spec.ts`` (live stack) and
``frontend/src/features/console/overview/team-overview.test.tsx``.
"""

from __future__ import annotations

import statistics
import time
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack, contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import event as sa_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.app import create_app
from pathcreators.console_overview.attention import Attention, urgency
from pathcreators.console_overview.demo import SeededEvent, grant_demo_manager, seed_event
from pathcreators.console_overview.design import set_design_usage_provider
from pathcreators.console_overview.schemas import OverviewAIUsageOut
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.design_gateway.usage import overview_provider
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.spend.costs import max_ai_budget_micros
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_teams_api import People, send

MANAGER = "mira.manager@example.org"
OTHER_MANAGER = "omar.manager@example.org"
ADMIN = "ada.admin@example.org"
OUTSIDER = "olly@example.org"
TIMED_RUNS = 20
TARGET_SECONDS = 3.0


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


def database(auth: AuthHarness) -> Database:
    db: Database = auth.app.state.database
    return db


async def seeded(auth: AuthHarness, teams: int = 50) -> SeededEvent:
    async with database(auth).session() as db:
        result = await seed_event(db, now=datetime.now(UTC), teams=teams)
        await db.commit()
    return result


async def manager_of(auth: AuthHarness, people: People, event_id: uuid.UUID) -> AuthHarness:
    client = await people(MANAGER)
    async with database(auth).session() as db:
        await grant_demo_manager(db, MANAGER, event_id)
        await db.commit()
    return client


def url(event_id: uuid.UUID | str) -> str:
    return f"/api/console-overview/events/{event_id}"


async def overview(client: AuthHarness, event_id: uuid.UUID) -> dict[str, Any]:
    response = await send(client, "GET", url(event_id))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    return body


@contextmanager
def statements(auth: AuthHarness) -> Iterator[list[str]]:
    """Every SQL statement the app runs inside the block."""
    seen: list[str] = []
    engine = database(auth).engine.sync_engine

    def record(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    sa_event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        sa_event.remove(engine, "before_cursor_execute", record)


# --- the demo ------------------------------------------------------------------------------


async def test_the_demo_seed_keeps_the_usage_per_upstream_totals(auth: AuthHarness) -> None:
    """The routing panel reads usage per upstream from the running totals the gateway's writer
    keeps (R-43). A demo seed that wrote only the records left that table empty beside a full
    request list (guide finding: "per-upstream totals are empty"); it keeps them too now."""
    from pathcreators.console_overview.demo import USAGE_ROWS_PER_TEAM
    from pathcreators.gateway.metering.views import usage_by_upstream

    result = await seeded(auth, teams=3)
    async with database(auth).session() as db:
        totals = await usage_by_upstream(db, result.event_id)
    assert [(u.upstream, u.served_model, u.requests) for u in totals] == [
        ("anthropic-a", "claude-sonnet-4-5", 3 * USAGE_ROWS_PER_TEAM)
    ]
    assert totals[0].output_tokens == 3 * USAGE_ROWS_PER_TEAM * 400
    assert totals[0].cost_usd == pytest.approx(3 * USAGE_ROWS_PER_TEAM * 0.009)


async def test_demo_a_seeded_50_team_event_loads_in_under_3_seconds(
    auth: AuthHarness, people: People, capsys: pytest.CaptureFixture[str]
) -> None:
    # Another event's 50 teams share every table, so a lost event filter would show (wrong
    # teams in the answer) and cost time.
    unrelated = await seeded(auth, teams=50)
    event = await seeded(auth, teams=50)
    sam = await manager_of(auth, people, event.event_id)

    await overview(sam, event.event_id)  # warm up: first-request imports and caches
    timings: list[float] = []
    for _ in range(TIMED_RUNS):
        started = time.perf_counter()
        body = await overview(sam, event.event_id)
        timings.append(time.perf_counter() - started)
    timings.sort()
    p50 = statistics.median(timings)
    p95 = timings[int(0.95 * len(timings)) - 1]
    with capsys.disabled():
        print(  # noqa: T201 - the numbers are the point of this test
            f"\nconsole overview, 50 teams x 6 people: p50 {p50 * 1000:.0f} ms, "
            f"p95 {p95 * 1000:.0f} ms, max {timings[-1] * 1000:.0f} ms over {TIMED_RUNS} runs"
        )
    assert timings[-1] < TARGET_SECONDS

    # Every team is there, and filtering to "needs attention" finds exactly the planted problems.
    teams = {uuid.UUID(t["team_id"]): t for t in body["teams"]}
    assert set(teams) == set(event.team_ids)
    assert not set(teams) & set(unrelated.team_ids)
    assert body["counts"]["teams"] == 50
    assert body["window_open"] is True
    for team_id, planted in event.planted.items():
        team = teams[team_id]
        assert set(team["attention"]) == {a.value for a in planted}, team["team_name"]
        assert team["needs_attention"] == bool(planted)
    attention = [t for t in body["teams"] if t["needs_attention"]]
    assert len(attention) == body["counts"]["needs_attention"] == event.needing_attention
    assert 0 < len(attention) < 50
    # Most urgent first: by the most urgent reason, then more reasons, then by name; reasons
    # within a team most urgent first. The web app's default sort is the same.
    assert body["teams"][: len(attention)] == attention
    assert body["teams"] == sorted(
        body["teams"],
        key=lambda t: (*urgency([Attention(a) for a in t["attention"]]), t["team_name"].casefold()),
    )
    order = list(Attention)
    for t in attention:
        assert t["attention"] == sorted(t["attention"], key=lambda a: order.index(Attention(a)))
    # Every kind of problem the rules know is planted somewhere in the demo.
    assert {a for t in attention for a in t["attention"]} == {a.value for a in Attention}


async def test_one_team_s_columns(auth: AuthHarness, people: People) -> None:
    """Team 1 of the demo (index 0) is approved and active, with an open help request."""
    event = await seeded(auth, teams=3)
    sam = await manager_of(auth, people, event.event_id)
    body = await overview(sam, event.event_id)
    team = next(t for t in body["teams"] if t["team_id"] == str(event.team_ids[0]))
    assert team["team_name"] == "Lamplight 01"
    assert team["team_status"] == "approved"
    assert team["stage"] == "active"
    assert team["members"] == {"total": 6, "builders": 4, "participants": 2}
    assert team["intake"] == {"complete": 6, "total": 6}
    assert team["usernames"] == {"verified": 4, "unverified": 0, "missing": 0}
    assert team["provisioning"]["state"] == "active"
    assert team["provisioning"]["parts"] == [
        {"part": p, "state": "succeeded"}
        for p in ("namespace", "database", "repository", "web_address")
    ]
    assert team["repo"]["created"] is True
    assert team["repo"]["url"].startswith("https://github.com/faithtech-demo/")
    assert team["invites"] == {
        "invited": 4,
        "accepted": 4,
        "pending": 0,
        "pending_over_24h": 0,
        "failed": 0,
    }
    assert team["onboarding"] == {"onboarded": 4, "builders": 4}
    # The demo gives every team the whole cap as its budget; the gateway clamps it to the cap
    # minus the team's fixed costs (E13.S3), and the overview measures against that.
    async with database(auth).session() as db:
        demo_event = await db.get(Event, event.event_id)
        assert demo_event is not None
        enforced = min(50_000_000, await max_ai_budget_micros(db, demo_event, event.team_ids[0]))
    assert team["ai"]["status"] == "ok"
    assert team["ai"]["percent_used"] == 5_000_000 * 100 // enforced
    assert team["ai"]["used_usd"] == 5.0
    assert team["ai"]["budget_usd"] == round(enforced / 1_000_000, 4)
    assert team["ai"]["spend_cap_usd"] == 50
    # The design gateway's provider (E10.S1, api/design_usage.py): no searches yet.
    assert team["design"]["status"] == "ok"
    assert (team["design"]["percent_used"], team["design"]["limiting"]) == (0, "requests")
    assert team["last_deploy"]["status"] == "succeeded"
    assert team["deployed_ok"] is True
    assert team["help"]["open"] == 1
    assert team["help"]["in_progress"] == 0
    assert team["database"]["state"] == "ok"
    assert team["database"]["limit_mb"] == 1024
    assert team["attention"] == ["help_open"]
    # Nothing personal: no email addresses or GitHub usernames anywhere in the answer.
    text = str(body)
    assert "@example.org" not in text
    assert "demo-" not in text.replace("faithtech-demo/demo-", "")


async def test_the_statement_count_does_not_grow_with_the_event(
    auth: AuthHarness, people: People
) -> None:
    small = await seeded(auth, teams=3)
    large = await seeded(auth, teams=30)
    sam = await manager_of(auth, people, small.event_id)
    async with database(auth).session() as db:
        await grant_demo_manager(db, MANAGER, large.event_id)
        await db.commit()
    await overview(sam, small.event_id)  # warm up
    with statements(auth) as few:
        await overview(sam, small.event_id)
    with statements(auth) as many:
        body = await overview(sam, large.event_id)
    assert len(body["teams"]) == 30
    assert len(few) == len(many)
    # The overview itself is two statements (members, then one per-team aggregate); the rest is
    # the session and the permission check.
    assert sum("team_quotas" in s for s in many) == 1
    assert sum("intakes" in s for s in many) == 1


WINDOW_RULES = {Attention.NO_REPO, Attention.NO_DEPLOY, Attention.BUILDERS_NOT_ONBOARDED}


async def execute(auth: AuthHarness, sql: str, **params: Any) -> None:
    async with database(auth).session() as db:
        await db.execute(text(sql), params)
        await db.commit()


async def test_the_window_rules_stop_once_the_window_closes(
    auth: AuthHarness, people: People
) -> None:
    event = await seeded(auth, teams=10)
    sam = await manager_of(auth, people, event.event_id)
    body = await overview(sam, event.event_id)
    assert body["window_open"] is True
    flagged = {a for t in body["teams"] for a in t["attention"]}
    assert flagged >= WINDOW_RULES

    # The event ended three hours ago: nothing is expected of the teams any more.
    await execute(
        auth,
        "UPDATE events SET starts_at = now() - interval '10 hours',"
        " window_opens_at = now() - interval '10 hours',"
        " build_starts_at = now() - interval '9 hours 30 minutes',"
        " window_closes_at = now() - interval '3 hours',"
        " ends_at = now() - interval '2 hours' WHERE id = :id",
        id=event.event_id,
    )
    body = await overview(sam, event.event_id)
    assert body["window_open"] is False
    for t in body["teams"]:
        planted = event.planted[uuid.UUID(t["team_id"])]
        assert set(t["attention"]) == {a.value for a in planted - WINDOW_RULES}, t["team_name"]


async def test_a_closed_environment_needs_no_deploy(auth: AuthHarness, people: People) -> None:
    event = await seeded(auth, teams=2)
    team_id = event.team_ids[1]  # Beacon 02: active, never deployed
    assert event.planted[team_id] == {Attention.NO_DEPLOY}
    sam = await manager_of(auth, people, event.event_id)
    for state in ("closed", "archived"):
        await execute(
            auth, "UPDATE team_environments SET state = :s WHERE team_id = :t", s=state, t=team_id
        )
        body = await overview(sam, event.event_id)
        team = next(t for t in body["teams"] if t["team_id"] == str(team_id))
        assert team["attention"] == [], state
        assert team["stage"] == "closed"


async def test_only_current_builders_and_members_count(auth: AuthHarness, people: People) -> None:
    event = await seeded(auth, teams=1)
    team_id = event.team_ids[0]
    # A participant's unconfirmed username doesn't block anything: not counted, not flagged.
    await execute(
        auth,
        "UPDATE intakes SET github_username = 'maybe-me', github_verified = false,"
        " github_user_id = NULL FROM memberships m WHERE intakes.membership_id = m.id"
        " AND m.team_id = :t AND NOT m.is_builder",
        t=team_id,
    )
    # A builder left the team with an invitation still open for a day and a half.
    async with database(auth).session() as db:
        leaver = (
            await db.execute(
                text(
                    "SELECT user_id FROM memberships WHERE team_id = :t AND is_builder"
                    " AND role = 'member' ORDER BY joined_at LIMIT 1"
                ),
                {"t": team_id},
            )
        ).scalar_one()
    await execute(
        auth,
        "UPDATE team_repo_collaborators SET status = 'pending', accepted_at = NULL,"
        " invited_at = now() - interval '36 hours' WHERE user_id = :u",
        u=leaver,
    )
    await execute(
        auth, "DELETE FROM memberships WHERE team_id = :t AND user_id = :u", t=team_id, u=leaver
    )
    async with database(auth).session() as db:
        still_invited = await db.scalar(
            text(
                "SELECT count(*) FROM team_repo_collaborators"
                " WHERE user_id = :u AND status = 'pending'"
            ),
            {"u": leaver},
        )
    assert still_invited == 1  # the row is still there; the overview just doesn't chase it
    sam = await manager_of(auth, people, event.event_id)
    team = (await overview(sam, event.event_id))["teams"][0]
    assert team["usernames"] == {"verified": 3, "unverified": 0, "missing": 0}
    assert team["invites"] == {
        "invited": 3,
        "accepted": 3,
        "pending": 0,
        "pending_over_24h": 0,
        "failed": 0,
    }
    assert team["onboarding"] == {"onboarded": 3, "builders": 3}
    assert team["attention"] == ["help_open"]


async def test_design_usage_comes_from_a_registered_provider(
    auth: AuthHarness, people: People
) -> None:
    event = await seeded(auth, teams=2)
    sam = await manager_of(auth, people, event.event_id)
    # The design gateway registers its provider when the API starts (E10.S1).
    shown = [t["design"] for t in (await overview(sam, event.event_id))["teams"]]
    assert all(d is not None and d["limiting"] == "requests" for d in shown)
    calls: list[int] = []

    async def provider(
        _db: AsyncSession, _event: Event, teams: Sequence[Team]
    ) -> Mapping[uuid.UUID, OverviewAIUsageOut]:
        calls.append(len(teams))
        usage = OverviewAIUsageOut(
            status="ok",
            percent_used=25,
            limiting="requests",
            used_usd=0.0,
            budget_usd=0.0,
            spend_cap_usd=50,
        )
        return {teams[0].id: usage}

    set_design_usage_provider(provider)
    try:
        body = await overview(sam, event.event_id)
    finally:
        set_design_usage_provider(overview_provider)
    assert calls == [2]  # once per event, with every team
    designs = [t["design"] for t in body["teams"]]
    assert sorted(d["percent_used"] if d else 0 for d in designs) == [0, 25]


# --- who may see it ------------------------------------------------------------------------


async def test_only_the_event_s_managers_and_admins_see_it(
    auth: AuthHarness, people: People
) -> None:
    event = await seeded(auth, teams=2)
    other = await seeded(auth, teams=1)
    sam = await manager_of(auth, people, event.event_id)
    assert len((await overview(sam, event.event_id))["teams"]) == 2

    omar = await people(OTHER_MANAGER)
    ada = await people(ADMIN)
    olly = await people(OUTSIDER)
    async with database(auth).session() as db:
        for email, role, event_id in (
            (OTHER_MANAGER, Role.EVENT_MANAGER, other.event_id),
            (ADMIN, Role.ADMIN, None),
        ):
            user = await find_user_by_email(db, email)
            assert user is not None
            await grant_role(db, user.id, role, event_id=event_id)
        await db.commit()

    assert (await send(omar, "GET", url(event.event_id))).status_code == 403
    assert (await send(olly, "GET", url(event.event_id))).status_code == 403
    assert (await send(sam, "GET", url(other.event_id))).status_code == 403
    assert len((await overview(ada, event.event_id))["teams"]) == 2
    missing = await send(ada, "GET", url(uuid.uuid4()))
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "not_found"
    assert (await send(ada, "GET", url("not-a-uuid"))).status_code in (404, 422)
    anonymous = await auth.client.get(url(event.event_id))
    assert anonymous.status_code == 401
