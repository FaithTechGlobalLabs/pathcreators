"""Event-manager alerts on a real database, as the least-privilege app role (E12.S3, OPS-04,
NFR-04): firing once per crossing, re-arming, the rate limit, the audit trail, delivery, the
write-only chat webhook, misuse flags with their actions, and the sightings' retention.

The story demo (Mailpit, a fake chat webhook and the real gateway) is
``tests/db/test_alerts_demo.py``.
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text

from pathcreators.alerts.channel import credential_name
from pathcreators.alerts.delivery import AlertDeliveryError, send_chat, send_email
from pathcreators.alerts.evaluate import (
    AlertEvaluationError,
    EvaluationReport,
    RedisHealthReader,
    evaluate,
)
from pathcreators.alerts.models import (
    AI_OUTAGE_SUBJECT,
    AlertDelivery,
    AlertState,
    TokenNetworkSighting,
)
from pathcreators.alerts.personal_data import export_sightings, sighting_retention
from pathcreators.alerts.settings import AlertSettings
from pathcreators.alerts.sightings import SightingRecorder
from pathcreators.alerts.webhook_net import PinnedWebhookSender, WebhookPolicy
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.gateway.providers.health import RedisHealthStore
from pathcreators.integrations.email import (
    EmailDeliveryError,
    EmailMessage,
    EmailService,
    InMemoryTransport,
)
from pathcreators.security.credentials import CredentialSettings, CredentialStore
from pathcreators.security.credentials.models import OrgCredential
from pathcreators.settings import get_settings
from tests.db._alerts_support import (
    PEPPER,
    LiveTeam,
    WebhookReceiver,
    auth,
    database,
    live_team,
    use_quota,
    webhook,
)
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, clock
from tests.db.test_gateway_redis import redis, redis_url
from tests.db.test_team_approval import SAM
from tests.db.test_teams_api import People, ok, send

__all__ = ["auth", "clock", "redis", "redis_url", "webhook"]

BASE = "https://pathcreators.example"
LOCAL = PinnedWebhookSender(WebhookPolicy(allow_http=True, allow_loopback=True), timeout_seconds=5)


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


@pytest.fixture
async def team(auth: AuthHarness, people: People, clock: Clock) -> LiveTeam:
    return await live_team(auth, people, clock)


async def run(
    auth: AuthHarness, *, now: datetime | None = None, health: Any = None, **settings: Any
) -> EvaluationReport:
    return await evaluate(
        database(auth), now=now, settings=AlertSettings(**settings), health=health
    )


async def states(auth: AuthHarness, event_id: uuid.UUID | None) -> dict[str, AlertState]:
    scope = AlertState.event_id == event_id if event_id else AlertState.event_id.is_(None)
    async with database(auth).session() as db:
        rows = (await db.scalars(select(AlertState).where(scope))).all()
    # The total-outage alert shares its kind with each upstream's: give it its own key.
    return {r.kind if r.subject != AI_OUTAGE_SUBJECT else "ai_outage": r for r in rows}


async def audit_actions(auth: AuthHarness, event_id: uuid.UUID) -> list[tuple[str, Any]]:
    async with database(auth).session() as db:
        rows = await db.execute(
            text(
                "SELECT action, details FROM audit_events WHERE event_id = :e"
                " AND action LIKE 'alert.%' ORDER BY seq"
            ),
            {"e": event_id},
        )
        return [(r.action, r.details) for r in rows]


FIRED_SQL = {
    True: "SELECT payload FROM outbox_events WHERE type = 'alert.fired' AND event_id = :e"
    " AND seq > :after ORDER BY seq",
    False: "SELECT payload FROM outbox_events WHERE type = 'alert.fired' AND event_id IS NULL"
    " AND seq > :after ORDER BY seq",
}


async def fired_events(
    auth: AuthHarness, event_id: uuid.UUID | None, *, after: int = 0
) -> list[dict[str, Any]]:
    """``alert.fired`` events for ``event_id`` (None: platform alerts, which every test shares,
    so pass ``after=await last_seq(auth)`` to see only this test's)."""
    async with database(auth).session() as db:
        rows = await db.execute(
            text(FIRED_SQL[event_id is not None]), {"e": event_id, "after": after}
        )
        return [r.payload for r in rows]


async def last_seq(auth: AuthHarness) -> int:
    async with database(auth).session() as db:
        return int(await db.scalar(text("SELECT coalesce(max(seq), 0) FROM outbox_events")) or 0)


def ids(payload: dict[str, Any]) -> tuple[uuid.UUID, uuid.UUID]:
    return uuid.UUID(payload["alert_id"]), uuid.UUID(payload["send_id"])


# --- firing once per crossing --------------------------------------------------------------


async def test_quota_80_fires_once_re_arms_and_a_held_back_crossing_is_sent_later(
    auth: AuthHarness, team: LiveTeam
) -> None:
    now = datetime.now(UTC)
    await use_quota(auth, team.team_id, 80)
    report = await run(auth, now=now)
    assert report.kinds_fired(team.event_id) == {"quota_80"}
    assert [p["kind"] for p in await fired_events(auth, team.event_id)] == ["quota_80"]

    # Still at 80 %: nothing new.
    report = await run(auth, now=now + timedelta(minutes=1))
    assert (report.fired, report.sent_late) == ([], 0)
    assert len(await fired_events(auth, team.event_id)) == 1

    # The budget is raised (usage falls under 80 %): the alert clears and re-arms.
    await use_quota(auth, team.team_id, 40)
    report = await run(auth, now=now + timedelta(minutes=2))
    assert report.cleared == 1
    state = (await states(auth, team.event_id))["quota_80"]
    assert (state.firing, state.cleared_at) == (False, now + timedelta(minutes=2))

    # Crossing again 3 minutes later: it fires, but the cooldown holds it back ...
    await use_quota(auth, team.team_id, 85)
    report = await run(auth, now=now + timedelta(minutes=3))
    assert (report.sent, report.suppressed) == (0, 1)
    state = (await states(auth, team.event_id))["quota_80"]
    assert (state.firing, state.fire_count, state.suppressed_reason) == (True, 2, "cooldown")
    report = await run(auth, now=now + timedelta(minutes=20))
    assert report.sent_late == 0
    assert len(await fired_events(auth, team.event_id)) == 1

    # ... and it is sent once the cooldown allows, because it still fires.
    report = await run(auth, now=now + timedelta(minutes=31))
    assert report.sent_late == 1
    assert len(await fired_events(auth, team.event_id)) == 2
    assert (await states(auth, team.event_id))["quota_80"].suppressed_reason is None
    assert (await run(auth, now=now + timedelta(minutes=32))).sent_late == 0

    # Every fire, late send and clear is audited, with ids and numbers only.
    actions = await audit_actions(auth, team.event_id)
    assert [a for a, _ in actions] == [
        "alert.fired",
        "alert.cleared",
        "alert.fired",
        "alert.sent_late",
    ]
    assert [d["sent"] for a, d in actions if a == "alert.fired"] == [True, False]
    assert actions[3][1]["held_for"] == "cooldown"


async def test_100_percent_is_sent_and_80_percent_is_not_when_both_cross_together(
    auth: AuthHarness, team: LiveTeam
) -> None:
    await use_quota(auth, team.team_id, 100)
    report = await run(auth)
    assert report.kinds_fired(team.event_id) == {"quota_80", "quota_100"}
    assert [p["kind"] for p in await fired_events(auth, team.event_id)] == ["quota_100"]
    assert (await states(auth, team.event_id))["quota_80"].suppressed_reason == "superseded"
    # Still superseded while 100 % fires.
    assert (await run(auth)).sent_late == 0


async def test_the_hourly_limit_counts_sends_and_held_alerts_go_out_when_it_resets(
    auth: AuthHarness, team: LiveTeam
) -> None:
    now = datetime.now(UTC)
    async with database(auth).session() as db:
        await db.execute(
            text("UPDATE team_environments SET state = 'failed' WHERE team_id = :t"),
            {"t": team.team_id},
        )
        await db.commit()
    await use_quota(auth, team.team_id, 85)
    report = await run(auth, now=now, alerts_event_hourly_limit=1)
    # The most urgent goes first; the rest wait for the limit.
    assert [p["kind"] for p in await fired_events(auth, team.event_id)] == ["provisioning_failed"]
    assert (await states(auth, team.event_id))["quota_80"].suppressed_reason == "event_limit"
    assert (report.sent, report.suppressed) == (1, 1)
    report = await run(auth, now=now + timedelta(minutes=30), alerts_event_hourly_limit=1)
    assert report.sent_late == 0
    report = await run(auth, now=now + timedelta(minutes=61), alerts_event_hourly_limit=1)
    assert report.sent_late == 1
    assert [p["kind"] for p in await fired_events(auth, team.event_id)] == [
        "provisioning_failed",
        "quota_80",
    ]


async def test_an_event_leaving_evaluation_clears_its_alerts(
    auth: AuthHarness, team: LiveTeam
) -> None:
    await use_quota(auth, team.team_id, 85)
    await run(auth)
    assert (await states(auth, team.event_id))["quota_80"].firing is True
    async with database(auth).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = starts_at - interval '30 days',"
                " ends_at = ends_at - interval '30 days',"
                " build_starts_at = build_starts_at - interval '30 days',"
                " window_opens_at = window_opens_at - interval '30 days',"
                " window_closes_at = window_closes_at - interval '30 days' WHERE id = :e"
            ),
            {"e": team.event_id},
        )
        await db.commit()
    report = await run(auth)
    assert report.cleared == 1
    assert (await states(auth, team.event_id))["quota_80"].firing is False


async def test_a_failed_setup_alerts_from_the_overview_rule(
    auth: AuthHarness, team: LiveTeam
) -> None:
    async with database(auth).session() as db:
        changed = await db.execute(
            text("UPDATE team_environments SET state = 'failed' WHERE team_id = :t"),
            {"t": team.team_id},
        )
        assert changed.rowcount == 1  # type: ignore[attr-defined]
        await db.commit()
    report = await run(auth)
    assert "provisioning_failed" in report.kinds_fired(team.event_id)


async def test_disabled_alerts_do_nothing(auth: AuthHarness, team: LiveTeam) -> None:
    await use_quota(auth, team.team_id, 100)
    assert (await run(auth, alerts_enabled=False)).fired == []


# --- upstreams and gateway errors ----------------------------------------------------------


async def _usage_rows(
    auth: AuthHarness, team: LiveTeam, count: int, *, upstream: str = "anthropic-1",
    status: int = 200, outcome: str = "ok", tokens: int = 100, with_token: bool = True,
) -> None:  # fmt: skip
    async with database(auth).session() as db:
        await db.execute(
            text(
                "INSERT INTO ai_usage_records (record_id, occurred_at, event_id, team_id,"
                " builder_id, token_id, route, requested_model, served_model, upstream, status,"
                " outcome, stream, complete, input_tokens, output_tokens,"
                " cache_creation_input_tokens, cache_read_input_tokens, cost_micros, price_ref,"
                " request_bytes, response_bytes, duration_ms, attempts)"
                " SELECT gen_random_uuid(), now() - interval '5 seconds', :e, :t, :b, :k,"
                " '/v1/messages', 'claude-sonnet-4-5', 'claude-sonnet-4-5', :u, :s, :o, true,"
                " true, :n, 0, 0, 0, 1, 'default', 10, 10, 5, '[]'::jsonb"
                " FROM generate_series(1, :c)"
            ),
            {
                "e": team.event_id,
                "t": team.team_id,
                "b": team.daniel_id if with_token else None,
                "k": team.token_id if with_token else None,
                "u": upstream,
                "s": status,
                "o": outcome,
                "n": tokens,
                "c": count,
            },
        )
        await db.commit()


class StubHealth:
    def __init__(self, failures: dict[str, int] | None) -> None:
        self._failures = failures

    async def failures(self, names: Sequence[str]) -> dict[str, tuple[int, str]] | None:
        if self._failures is None:
            return None
        return {n: (self._failures.get(n, 0), "http 529") for n in names}


async def _one_upstream(
    auth: AuthHarness, limits: str = '{"requests_per_minute": 50}', *, also: Sequence[str] = ()
) -> None:
    """Upstream ``anthropic-1`` with ``limits``, plus one with no limits per name in ``also``."""
    async with database(auth).session() as db:
        await db.execute(text("DELETE FROM upstreams"))
        for name, lim in [("anthropic-1", limits), *((n, "{}") for n in also)]:
            await db.execute(
                text(
                    "INSERT INTO upstreams (name, type, base_url, limits) VALUES"
                    " (:n, 'anthropic_api', 'https://api.anthropic.test', CAST(:l AS jsonb))"
                ),
                {"n": name, "l": lim},
            )
        await db.commit()


async def test_upstream_alerts_are_platform_alerts_and_gateway_errors_are_per_event(
    auth: AuthHarness, team: LiveTeam, people: People
) -> None:
    await _one_upstream(auth, also=["anthropic-2"])  # the second still serves: no outage
    # Platform alerts are shared by every test: forget other tests' and count only this one's.
    async with database(auth).session() as db:
        await db.execute(text("DELETE FROM alert_states WHERE event_id IS NULL"))
        await db.commit()
    before = await last_seq(auth)
    # A second live event: the upstream alert must still be one alert, not one per event.
    async with database(auth).session() as db:
        await db.execute(
            text(
                "INSERT INTO events (name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size,"
                " quota_ai_tokens, quota_ai_requests, quota_design_requests, spend_cap_usd)"
                " SELECT 'Other night', timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size,"
                " quota_ai_tokens, quota_ai_requests, quota_design_requests, spend_cap_usd"
                " FROM events WHERE id = :e"
            ),
            {"e": team.event_id},
        )
        await db.commit()
    await _usage_rows(auth, team, 30, with_token=False)
    await _usage_rows(auth, team, 12, status=529, outcome="upstream_error", with_token=False)
    report = await run(auth, health=StubHealth({"anthropic-1": 4}))
    assert report.kinds_fired(None) == {"upstream_near_limit", "upstream_unhealthy"}
    assert report.kinds_fired(team.event_id) == {"gateway_errors"}
    assert len(await fired_events(auth, None, after=before)) == 2
    platform = await states(auth, None)
    assert platform["upstream_near_limit"].details["percent"] == 84  # 42 of 50 a minute
    assert (await states(auth, team.event_id))["gateway_errors"].details == {
        "requests": 42,
        "errors": 12,
        "percent": 28,
        "window_minutes": 5,
    }
    # The event's console shows the platform alerts too.
    body = await ok(team.manager, "GET", f"/api/alerts/events/{team.event_id}")
    assert {a["kind"] for a in body["alerts"] if a["platform"]} == {
        "upstream_near_limit",
        "upstream_unhealthy",
    }

    # Platform alerts go to the platform's managers (admins, managers of every event), once.
    async with database(auth).session() as db:
        await people("ada.admin@example.org")
        ada = await find_user_by_email(db, "ada.admin@example.org")
        assert ada is not None
        await grant_role(db, ada.id, Role.ADMIN)
        await db.commit()
    mail = InMemoryTransport()
    for payload in await fired_events(auth, None, after=before):
        async with database(auth).session() as db:
            await send_email(db, *ids(payload), email=EmailService(mail), public_base_url=BASE)
            await db.commit()
    # Other tests' admins may get them too; this test's admin gets each once.
    to_ada = [m for m in mail.outbox if m.to == "ada.admin@example.org"]
    assert len(to_ada) == 2
    assert "look after the PathCreators platform" in to_ada[0].text
    # One provider down while another serves is the platform team's: Sam, who manages an
    # event with AI access open, hears nothing.
    assert SAM not in [m.to for m in mail.outbox]


async def test_a_total_outage_raises_the_events_failing_requests_alert(
    auth: AuthHarness, team: LiveTeam
) -> None:
    """E15.S1 rehearsal: with every upstream down, builders get "capacity busy" (a 429), which
    counts as a failure only then, so the event's failing-requests alert fires."""
    await _one_upstream(auth, "{}")
    await _usage_rows(auth, team, 25, status=429, outcome="capacity_busy", with_token=False)
    healthy = await run(auth, health=StubHealth({"anthropic-1": 0}))
    assert "gateway_errors" not in healthy.kinds_fired(team.event_id)  # back-pressure only
    unknown = await run(auth, health=StubHealth(None))
    assert "gateway_errors" not in unknown.kinds_fired(team.event_id)
    down = await run(auth, health=StubHealth({"anthropic-1": 4}))
    assert "gateway_errors" in down.kinds_fired(team.event_id)
    assert (await states(auth, team.event_id))["gateway_errors"].details["errors"] == 25


async def test_only_a_total_ai_outage_reaches_open_events_managers_and_chat(
    auth: AuthHarness, team: LiveTeam, webhook: WebhookReceiver
) -> None:
    """One provider down while another still serves stays with the platform team. With none
    left (a total AI outage), one alert also goes to the managers and the chat channel of
    every event whose AI access is open, not only to admins."""
    await ok(
        team.manager, "PUT", f"/api/alerts/events/{team.event_id}/webhook", {"url": webhook.url}
    )
    await _one_upstream(auth, also=["anthropic-2"])
    async with database(auth).session() as db:
        await db.execute(text("DELETE FROM alert_states WHERE event_id IS NULL"))
        await db.commit()
    mail = InMemoryTransport()
    store = CredentialStore(get_settings(CredentialSettings).keyring())

    async def deliver(payloads: list[dict[str, Any]]) -> None:
        for _ in range(2):  # a redelivery reaches nobody twice
            for payload in payloads:
                async with database(auth).session() as db:
                    await send_email(
                        db, *ids(payload), email=EmailService(mail), public_base_url=BASE
                    )
                    # Other tests' open events may have webhooks that no longer answer.
                    with contextlib.suppress(AlertDeliveryError):
                        await send_chat(
                            db, *ids(payload), store=store, sender=LOCAL, public_base_url=BASE
                        )
                    await db.commit()

    # One of two down, and the other near its limit: platform alerts only.
    before = await last_seq(auth)
    await _usage_rows(auth, team, 45, with_token=False)  # 90 % of 50 a minute: near the limit
    await run(auth, health=StubHealth({"anthropic-1": 4}))
    fired = await fired_events(auth, None, after=before)
    assert {(p["kind"], p["subject"]) for p in fired} == {
        ("upstream_unhealthy", "anthropic-1"),
        ("upstream_near_limit", "anthropic-1"),
    }
    await deliver(fired)
    assert SAM not in [m.to for m in mail.outbox]
    assert webhook.bodies == []

    # Both down: the outage alert fires, once, and reaches Sam and the event's channel.
    before = await last_seq(auth)
    await run(auth, health=StubHealth({"anthropic-1": 5, "anthropic-2": 3}))
    fired = await fired_events(auth, None, after=before)
    assert {(p["kind"], p["subject"]) for p in fired} == {
        ("upstream_unhealthy", "anthropic-2"),
        ("upstream_unhealthy", AI_OUTAGE_SUBJECT),
    }
    await deliver(fired)
    to_sam = [m for m in mail.outbox if m.to == SAM]
    assert len(to_sam) == 1
    assert "AI access is open for" in to_sam[0].text
    assert "AI is down for every team" in to_sam[0].text
    [chat] = webhook.bodies
    assert "AI is down for every team" in chat["text"]
    assert "the PathCreators platform" not in chat["text"]  # names the event instead

    # One back: the outage clears (a later outage is a new alert).
    await run(auth, health=StubHealth({"anthropic-1": 5, "anthropic-2": 0}))
    assert (await states(auth, None))["ai_outage"].firing is False


async def test_a_full_teams_server_disk_raises_a_platform_alert(
    auth: AuthHarness, team: LiveTeam, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-04: the team databases together near the teams server's disk."""
    async with database(auth).session() as db:
        await db.execute(text("DELETE FROM alert_states WHERE event_id IS NULL"))
        await db.execute(
            text("UPDATE team_environments SET database_size_bytes = :b WHERE team_id = :t"),
            {"b": 900 * 1024 * 1024, "t": team.team_id},
        )
        await db.commit()
    before = await last_seq(auth)
    report = await run(auth)  # disk size not configured: off
    assert "teams_disk_high" not in report.kinds_fired(None)
    monkeypatch.setenv("PATHCREATORS_TEAMS_DATABASE_SERVER_DISK_MB", "1000")
    get_settings.cache_clear()
    try:
        report = await run(auth)
    finally:
        monkeypatch.delenv("PATHCREATORS_TEAMS_DATABASE_SERVER_DISK_MB")
        get_settings.cache_clear()
    assert "teams_disk_high" in report.kinds_fired(None)
    kinds = [p["kind"] for p in await fired_events(auth, None, after=before)]
    assert kinds.count("teams_disk_high") == 1
    assert (await states(auth, None))["teams_disk_high"].details["disk_mb"] == 1000


async def test_health_unknown_when_redis_is_down_never_clears_and_real_redis_works(
    auth: AuthHarness, team: LiveTeam, redis: Any
) -> None:
    import socket

    from redis.asyncio import Redis

    await _one_upstream(auth, "{}")
    prefix = f"pc:test:{uuid.uuid4().hex[:6]}:"
    store = RedisHealthStore(redis, prefix=prefix)
    for _ in range(4):
        await store.record_failure("anthropic-1", "http 529", 30)
    report = await run(auth, health=RedisHealthReader(redis, prefix=prefix))
    assert report.kinds_fired(None) == {"upstream_unhealthy"}
    assert (await states(auth, None))["upstream_unhealthy"].details["failures"] == 4

    # Redis down: the real reader says "unknown", and the alert is neither re-checked nor
    # cleared (the gateway's own store would fall back to "all healthy" here).
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    broken = Redis.from_url(
        f"redis://127.0.0.1:{port}/0", socket_timeout=1, socket_connect_timeout=1
    )
    try:
        report = await run(auth, health=RedisHealthReader(broken, prefix=prefix))
    finally:
        await broken.aclose()
    assert report.cleared == 0
    assert (await states(auth, None))["upstream_unhealthy"].firing is True

    # Known and healthy again: cleared.
    await store.record_success("anthropic-1")
    report = await run(auth, health=RedisHealthReader(redis, prefix=prefix))
    assert (await states(auth, None))["upstream_unhealthy"].firing is False


async def _seen_from(auth: AuthHarness, token: str, *addresses: str) -> int:
    recorder = SightingRecorder(PEPPER.encode(), lambda: database(auth).session)
    for address in addresses:
        recorder.note(token, address)
    return await recorder.flush()


async def test_made_up_tokens_cost_one_lookup_and_are_then_ignored(
    auth: AuthHarness, team: LiveTeam
) -> None:
    recorder = SightingRecorder(PEPPER.encode(), lambda: database(auth).session)
    fake = "pcb_" + "x" * 43
    recorder.note(fake, "203.0.113.99")
    assert await recorder.flush() == 0  # looked up once, not a real token
    for i in range(50):
        recorder.note(fake, f"198.51.{i}.1")
    assert recorder.pending == 0, "remembered as unknown: no buffer, no lookup"
    # A real token's networks are capped per batch, and big batches are chunked.
    for i in range(40):
        recorder.note(team.token, f"10.{i}.0.1")
    assert recorder.pending == 32
    assert await recorder.flush() == 32


async def test_a_token_from_four_networks_is_flagged_and_can_be_signed_out_or_paused(
    auth: AuthHarness, team: LiveTeam, people: People
) -> None:
    seen = await _seen_from(
        auth,
        team.token,
        "203.0.113.1",
        "203.0.113.200",  # the same /24: one network
        "198.51.100.2",
        "2001:db8:1:2::5",  # the IPv6 side of a dual-stack laptop, the same minute
        "192.0.2.77",
    )
    assert seen == 4
    assert (await run(auth)).fired == [], "three networks (one dual-stack) are fine"
    assert await _seen_from(auth, team.token, "100.24.1.1") == 1
    report = await run(auth)
    assert report.kinds_fired(team.event_id) == {"token_many_networks"}

    url = f"/api/alerts/events/{team.event_id}"
    body = await ok(team.manager, "GET", url)
    [flag] = body["token_flags"]
    assert flag["token_id"] == str(team.token_id)
    assert flag["builder_user_id"] == str(team.daniel_id)
    assert flag["networks"] == 4
    assert flag["device_name"] == "daniels-laptop"
    assert (flag["active"], flag["signed_out"], flag["builder_paused"]) == (True, False, False)
    [alert] = body["alerts"]
    assert alert["headline"].endswith("was used from 4 networks")
    for address in ("203.0.113.1", "198.51.100.2", "192.0.2.77", "100.24.1.1"):
        assert address not in str(body), "never an address"

    # Pause the builder (E06.S4's endpoint), then sign that computer out.
    await ok(
        team.manager,
        "POST",
        f"/api/events/{team.event_id}/teams/{team.team_id}/members/{team.daniel_id}/suspend",
        {"reason": None},
    )
    result = await ok(team.manager, "POST", f"{url}/tokens/{team.token_id}/revoke")
    assert result == {"signed_out": True, "changed": True}
    again = await ok(team.manager, "POST", f"{url}/tokens/{team.token_id}/revoke")
    assert again["changed"] is False
    [flag] = (await ok(team.manager, "GET", url))["token_flags"]
    assert (flag["signed_out"], flag["builder_paused"]) == (True, True)

    # Only this event's managers may look or act.
    response = await send(team.daniel, "GET", url)
    assert response.status_code == 403
    response = await send(team.daniel, "POST", f"{url}/tokens/{team.token_id}/revoke")
    assert response.status_code == 403
    response = await send(team.manager, "POST", f"{url}/tokens/{uuid.uuid4()}/revoke")
    assert response.status_code == 404


async def test_a_burst_of_requests_from_one_token_is_flagged(
    auth: AuthHarness, team: LiveTeam
) -> None:
    await _usage_rows(auth, team, 20)
    assert "token_burst" not in (await run(auth, alerts_token_burst_requests=40)).kinds_fired(
        team.event_id
    )
    await _usage_rows(auth, team, 20)
    report = await run(auth, alerts_token_burst_requests=40)
    assert "token_burst" in report.kinds_fired(team.event_id)
    assert (await states(auth, team.event_id))["token_burst"].details["requests"] == 40


async def test_sightings_expire_and_are_in_the_members_export(
    auth: AuthHarness, team: LiveTeam
) -> None:
    await _seen_from(auth, team.token, "203.0.113.1")
    async with database(auth).session() as db:
        [entry] = await export_sightings(db, team.daniel_id)
        assert entry["sign_in_id"] == str(team.token_id)
        assert len(entry["network"]) == 32
        assert entry["requests"] == 1
        assert await sighting_retention(db, datetime.now(UTC)) == 0
        assert await sighting_retention(db, datetime.now(UTC) + timedelta(hours=25)) == 1
        await db.commit()
        assert (await db.scalars(select(TokenNetworkSighting))).all() == []


# --- delivery and the write-only webhook ---------------------------------------------------


async def test_the_webhook_is_write_only_and_only_managers_set_it(
    auth: AuthHarness, team: LiveTeam, webhook: WebhookReceiver
) -> None:
    url = f"/api/alerts/events/{team.event_id}/webhook"
    status = (await ok(team.manager, "GET", f"/api/alerts/events/{team.event_id}"))["webhook"]
    assert status == {"configured": False, "set_at": None}
    assert (await ok(team.manager, "POST", f"{url}/test"))["sent"] is False

    response = await send(team.manager, "PUT", url, {"url": "ftp://example.org/hook"})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_webhook"
    assert "example.org" not in response.text
    assert (await send(team.daniel, "PUT", url, {"url": webhook.url})).status_code == 403

    saved = await ok(team.manager, "PUT", url, {"url": webhook.url})
    assert saved["configured"] is True
    assert webhook.url not in str(saved)
    body = await ok(team.manager, "GET", f"/api/alerts/events/{team.event_id}")
    assert body["webhook"]["configured"] is True
    assert webhook.url.split("/services/")[1] not in str(body)

    # Sealed in the credential store, never in the clear in the database.
    async with database(auth).session() as db:
        credential = (
            await db.scalars(
                select(OrgCredential).where(OrgCredential.name == credential_name(team.event_id))
            )
        ).one()
        assert webhook.url.encode() not in credential.ciphertext
        store = CredentialStore(get_settings(CredentialSettings).keyring())
        assert (await store.reveal(db, credential.id)).get_secret_value() == webhook.url

    assert (await ok(team.manager, "POST", f"{url}/test"))["sent"] is True
    assert "This is a test" in webhook.bodies[-1]["text"]

    # Replacing rotates the same credential; removing stops posting.
    await ok(team.manager, "PUT", url, {"url": webhook.url + "x"})
    async with database(auth).session() as db:
        versions = (
            await db.scalars(
                select(OrgCredential.version).where(
                    OrgCredential.name == credential_name(team.event_id)
                )
            )
        ).all()
    assert versions == [2]
    removed = await ok(team.manager, "DELETE", url)
    assert removed == {"configured": False, "set_at": None}
    actions = [a for a, _ in await audit_actions(auth, team.event_id)]
    assert actions == ["alert.webhook_set", "alert.webhook_set", "alert.webhook_removed"]


async def test_an_alert_is_emailed_to_the_managers_and_posted_to_chat_once(
    auth: AuthHarness, team: LiveTeam, webhook: WebhookReceiver
) -> None:
    await ok(
        team.manager, "PUT", f"/api/alerts/events/{team.event_id}/webhook", {"url": webhook.url}
    )
    await use_quota(auth, team.team_id, 80)
    await run(auth)
    [payload] = await fired_events(auth, team.event_id)

    mail = InMemoryTransport()
    store = CredentialStore(get_settings(CredentialSettings).keyring())
    for _ in range(2):  # a redelivery reaches nobody twice
        async with database(auth).session() as db:
            await send_email(db, *ids(payload), email=EmailService(mail), public_base_url=BASE)
            await send_chat(db, *ids(payload), store=store, sender=LOCAL, public_base_url=BASE)
            await db.commit()
    [message] = mail.outbox
    assert message.to == SAM
    assert message.subject.endswith("has used 80% of its AI budget")
    assert f"{BASE}/console" in message.text
    assert "You get this because you manage" in message.text
    [chat] = webhook.bodies
    assert "PathCreators alert" in chat["text"]
    assert "has used 80% of its AI budget" in chat["text"]
    delivered = [d for a, d in await audit_actions(auth, team.event_id) if a == "alert.delivered"]
    assert sorted(d["channel"] for d in delivered) == ["chat", "email"]
    assert all("@" not in str(d) for d in delivered)


class FlakyTransport(InMemoryTransport):
    """Refuses one address the first time."""

    def __init__(self, refuse: str) -> None:
        super().__init__()
        self.refuse: str | None = refuse

    async def send(self, message: EmailMessage) -> None:
        if message.to == self.refuse:
            self.refuse = None
            raise EmailDeliveryError("mailbox unavailable")
        await super().send(message)


async def test_a_partial_email_failure_retries_only_the_missed_recipient(
    auth: AuthHarness, team: LiveTeam, people: People
) -> None:
    other = "omar.manager@example.org"
    await people(other)
    async with database(auth).session() as db:
        omar = await find_user_by_email(db, other)
        assert omar is not None
        await grant_role(db, omar.id, Role.EVENT_MANAGER, event_id=team.event_id)
        await db.commit()
    await use_quota(auth, team.team_id, 80)
    await run(auth)
    [payload] = await fired_events(auth, team.event_id)
    mail = FlakyTransport(refuse=other)
    async with database(auth).session() as db:
        with pytest.raises(AlertDeliveryError, match="1 alert email"):
            await send_email(db, *ids(payload), email=EmailService(mail), public_base_url=BASE)
        await db.rollback()  # the outbox rolls the subscriber back ...
    assert [m.to for m in mail.outbox] == [SAM]
    async with database(auth).session() as db:  # ... but Sam's receipt was kept
        reached = (await db.scalars(select(AlertDelivery.recipient))).all()
        assert len(reached) == 1
        await send_email(db, *ids(payload), email=EmailService(mail), public_base_url=BASE)
        await db.commit()
    assert sorted(m.to for m in mail.outbox) == sorted([SAM, other])


async def test_a_failing_chat_webhook_raises_so_the_outbox_retries(
    auth: AuthHarness, team: LiveTeam
) -> None:
    with WebhookReceiver(status=500) as broken:
        url = f"/api/alerts/events/{team.event_id}/webhook"
        await ok(team.manager, "PUT", url, {"url": broken.url})
        response = await send(team.manager, "POST", f"{url}/test")
        assert response.status_code == 502
        assert "500" not in response.json()["detail"]["message"], "a generic message"
        await use_quota(auth, team.team_id, 80)
        await run(auth)
        [payload] = await fired_events(auth, team.event_id)
        store = CredentialStore(get_settings(CredentialSettings).keyring())
        async with database(auth).session() as db:
            with pytest.raises(AlertDeliveryError, match="http 500") as error:
                await send_chat(db, *ids(payload), store=store, sender=LOCAL, public_base_url=BASE)
        assert broken.url not in str(error.value)


async def test_a_private_webhook_address_is_refused_at_save_even_in_tests(
    auth: AuthHarness, team: LiveTeam
) -> None:
    url = f"/api/alerts/events/{team.event_id}/webhook"
    for private in ("http://10.0.0.5/hook", "http://169.254.169.254/x", "http://2130706433/x"):
        response = await send(team.manager, "PUT", url, {"url": private})
        assert response.status_code == 422, private
        assert "/hook" not in response.text


async def test_one_event_failing_does_not_hold_back_the_others(
    auth: AuthHarness, team: LiveTeam, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathcreators.console_overview.service import event_overview as real

    calls: list[uuid.UUID] = []

    async def flaky(db: Any, event: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(event.id)
        if len(calls) == 1:
            raise RuntimeError("a bad row")
        return await real(db, event, *args, **kwargs)

    monkeypatch.setattr("pathcreators.alerts.evaluate.event_overview", flaky)
    async with database(auth).session() as db:
        other = await db.scalar(
            text(
                "INSERT INTO events (name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size,"
                " quota_ai_tokens, quota_ai_requests, quota_design_requests, spend_cap_usd)"
                " SELECT 'Other night', timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size,"
                " quota_ai_tokens, quota_ai_requests, quota_design_requests, spend_cap_usd"
                " FROM events WHERE id = :e RETURNING id"
            ),
            {"e": team.event_id},
        )
        await db.commit()
    await use_quota(auth, team.team_id, 80)
    with pytest.raises(AlertEvaluationError, match="1 scope"):
        await run(auth)
    assert set(calls) == {team.event_id, other}
    if calls[0] == team.event_id:  # the team's event failed this time: the next run sends
        assert (await states(auth, team.event_id)) == {}
        await run(auth)
    assert (await states(auth, team.event_id))["quota_80"].firing is True
