"""Event-manager alerts without a database (E12.S3): the rules, the rate limit, the wording, the
privacy of network sightings and the webhook address check."""

from __future__ import annotations

import asyncio
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI

from pathcreators.alerts.delivery import Composed, slack_escape
from pathcreators.alerts.evaluate import RedisHealthReader
from pathcreators.alerts.messages import AlertNames, describe
from pathcreators.alerts.models import AI_OUTAGE_SUBJECT, AlertKind, SuppressedReason
from pathcreators.alerts.rules import (
    PLATFORM_KINDS,
    URGENCY,
    EventTraffic,
    TokenFacts,
    UpstreamFacts,
    count_networks,
    gateway_condition,
    is_total_outage,
    outage_condition,
    suppression,
    team_conditions,
    teams_disk_condition,
    token_conditions,
    upstream_conditions,
)
from pathcreators.alerts.settings import AlertSettings
from pathcreators.alerts.sightings import (
    SightingRecorder,
    TokenSightingMiddleware,
    install_token_sightings,
    minute_of,
    network_key,
    network_of,
    network_ref,
    token_from_headers,
)
from pathcreators.alerts.webhook_net import (
    PinnedWebhookSender,
    WebhookBlockedError,
    WebhookError,
    WebhookPolicy,
    resolve_checked,
)
from pathcreators.console_overview.attention import Attention
from pathcreators.console_overview.schemas import (
    OverviewAIUsageOut,
    OverviewDatabaseOut,
    OverviewPartOut,
    OverviewProvisioningOut,
    TeamOverviewOut,
)
from pathcreators.orchestrator.state.machine import EnvState, PartState
from pathcreators.orchestrator.state.models import DatabaseSizeState
from pathcreators.security.device.tokens import new_builder_token, token_digest
from pathcreators.settings import Environment, get_settings

SETTINGS = AlertSettings()
NAMES = AlertNames("Build Night", "Lamplight")
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PEPPER = b"p" * 32


def usage(status: str = "ok", percent: int = 10, limiting: str | None = "budget") -> Any:
    return OverviewAIUsageOut(
        status=status,
        percent_used=percent,
        limiting=limiting,
        used_usd=percent / 10,
        budget_usd=10.0,
        spend_cap_usd=50,
    )


def team(
    attention: list[Attention] | None = None,
    ai: OverviewAIUsageOut | None = None,
    design: OverviewAIUsageOut | None = None,
    parts: list[OverviewPartOut] | None = None,
    database: OverviewDatabaseOut | None = None,
) -> TeamOverviewOut:
    fields: dict[str, Any] = {
        "database": database,
        "team_id": uuid.uuid4(),
        "team_name": "Lamplight",
        "attention": attention or [],
        "provisioning": OverviewProvisioningOut(
            state=EnvState.FAILED if parts else EnvState.READY, parts=parts or [], last_error=None
        ),
        "ai": ai or usage(),
        "design": design,
    }
    return TeamOverviewOut.model_construct(**fields)


# --- team rules reuse the overview's -------------------------------------------------------


def test_a_healthy_team_raises_nothing() -> None:
    assert team_conditions(team()) == []


def test_setup_and_repository_failures_follow_the_overview_reasons() -> None:
    t = team(
        [Attention.PROVISIONING_FAILED, Attention.REPO_PROBLEM],
        parts=[
            OverviewPartOut(part="database", state=PartState.FAILED),
            OverviewPartOut(part="namespace", state=PartState.SUCCEEDED),
        ],
    )
    kinds = {c.kind: c for c in team_conditions(t)}
    assert set(kinds) == {AlertKind.PROVISIONING_FAILED, AlertKind.REPO_FAILED}
    failed = kinds[AlertKind.PROVISIONING_FAILED]
    assert failed.details == {"parts": ["database"], "state": "failed"}
    assert kinds[AlertKind.PROVISIONING_FAILED].subject == str(t.team_id)


def test_quota_80_is_the_overviews_budget_high_and_100_is_reached() -> None:
    near = team([Attention.BUDGET_HIGH], usage("near_limit", 82))
    assert [c.kind for c in team_conditions(near)] == [AlertKind.QUOTA_80]
    assert team_conditions(near)[0].subject == f"{near.team_id}:ai"
    reached = team([Attention.BUDGET_HIGH], usage("reached", 100, "spend_cap"))
    assert [c.kind for c in team_conditions(reached)] == [AlertKind.QUOTA_80, AlertKind.QUOTA_100]
    # 79 % is not 80 %: the overview didn't flag it, so neither do alerts.
    assert team_conditions(team([], usage("ok", 79))) == []


def test_a_database_at_90_percent_of_its_limit_alerts_before_it_turns_read_only() -> None:
    """R-04: the managers hear at 90 %, before the lock at 100 %."""
    state = DatabaseSizeState.NEAR_LIMIT
    under = team(database=OverviewDatabaseOut(state=state, bytes=89 * 1024 * 1024, limit_mb=100))
    assert team_conditions(under, SETTINGS) == []
    over = team(database=OverviewDatabaseOut(state=state, bytes=91 * 1024 * 1024, limit_mb=100))
    [c] = team_conditions(over, SETTINGS)
    assert (c.kind, c.subject) == (AlertKind.DATABASE_NEAR_LIMIT, f"{over.team_id}:database")
    assert c.details == {"percent": 91, "used_mb": 91, "limit_mb": 100}
    assert "91% of its size limit" in describe(c.kind, c.subject, c.details, NAMES).headline


def test_the_teams_server_disk_alert_is_a_platform_alert_and_off_until_configured() -> None:
    gb = 1024 * 1024 * 1024
    assert teams_disk_condition(900 * gb, None, SETTINGS) is None
    assert teams_disk_condition(79 * gb, 100 * 1024, SETTINGS) is None
    c = teams_disk_condition(81 * gb, 100 * 1024, SETTINGS)
    assert c is not None
    assert (c.kind, c.subject, c.team_id) == (AlertKind.TEAMS_DISK_HIGH, "teams-db", None)
    assert c.details["percent"] == 81
    assert AlertKind.TEAMS_DISK_HIGH in PLATFORM_KINDS


def test_design_usage_alerts_on_its_own_subject() -> None:
    t = team(design=usage("near_limit", 90, "requests"))
    [c] = team_conditions(t)
    assert (c.kind, c.subject, c.details["service"]) == (
        AlertKind.QUOTA_80,
        f"{t.team_id}:design",
        "design",
    )


# --- upstreams, gateway, tokens ------------------------------------------------------------


def test_upstream_near_limit_uses_the_closest_per_minute_limit() -> None:
    u = UpstreamFacts(
        "anthropic-1",
        {"requests_per_minute": 100, "tokens_per_minute": 100_000, "concurrency": 5},
        requests_last_minute=50,
        tokens_last_minute=85_000,
    )
    [c] = upstream_conditions(u, SETTINGS)
    assert c.kind == AlertKind.UPSTREAM_NEAR_LIMIT
    assert c.details["limit"] == "tokens_per_minute"
    assert c.details["percent"] == 85
    assert upstream_conditions(UpstreamFacts("a-1", {}, requests_last_minute=10**6), SETTINGS) == []


def test_upstream_unhealthy_after_failures_in_a_row() -> None:
    assert upstream_conditions(UpstreamFacts("a-1", {}, failures=2), SETTINGS) == []
    [c] = upstream_conditions(UpstreamFacts("a-1", {}, failures=3, last_error="http 529"), SETTINGS)
    assert (c.kind, c.details["failures"]) == (AlertKind.UPSTREAM_UNHEALTHY, 3)


def test_the_total_outage_alert_needs_every_upstream_down() -> None:
    """Batch-1 review: one upstream failing while another serves is not an outage for the
    events (its own upstream_unhealthy goes to the platform team); all of them is."""
    down, up = UpstreamFacts("a-1", {}, failures=3), UpstreamFacts("a-2", {}, failures=0)
    assert outage_condition([down, up], SETTINGS) is None
    assert outage_condition([], SETTINGS) is None  # nothing configured: not an outage
    c = outage_condition([down, UpstreamFacts("a-2", {}, failures=7)], SETTINGS)
    assert c is not None
    assert (c.kind, c.subject, c.team_id, c.details) == (
        AlertKind.UPSTREAM_UNHEALTHY,
        AI_OUTAGE_SUBJECT,
        None,
        {"upstreams": 2},
    )
    assert is_total_outage(c.kind.value, c.subject)
    assert not is_total_outage(AlertKind.UPSTREAM_UNHEALTHY.value, "a-1")
    text = describe(c.kind, c.subject, c.details, NAMES)
    assert text.headline == "AI is down for every team"
    assert "All 2 AI provider connections" in text.detail


def test_gateway_errors_need_volume_and_a_share() -> None:
    assert gateway_condition(EventTraffic(10, 10), SETTINGS) is None  # too few requests
    assert gateway_condition(EventTraffic(100, 9), SETTINGS) is None  # 9 % < 10 %
    c = gateway_condition(EventTraffic(100, 10), SETTINGS)
    assert c is not None
    assert c.details == {"requests": 100, "errors": 10, "percent": 10, "window_minutes": 5}


def test_token_rules_many_networks_and_bursts() -> None:
    token, team_id, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def facts(networks: int, burst: int) -> TokenFacts:
        return TokenFacts(token, team_id, user, networks=networks, burst_requests=burst)

    assert token_conditions(facts(3, 899), SETTINGS) == []
    found = token_conditions(facts(4, 900), SETTINGS)
    assert [c.kind for c in found] == [AlertKind.TOKEN_MANY_NETWORKS, AlertKind.TOKEN_BURST]
    assert all(c.subject == str(token) for c in found)
    assert found[0].details["builder_user_id"] == str(user)


# --- rate limit ----------------------------------------------------------------------------


def _suppression(**overrides: Any) -> SuppressedReason | None:
    args: dict[str, Any] = {
        "kind": AlertKind.QUOTA_80,
        "subject": "t:ai",
        "last_notified_at": None,
        "now": NOW,
        "settings": SETTINGS,
        "sent_this_hour": 0,
        "firing_now": set(),
    }
    return suppression(**(args | overrides))


def test_first_crossing_is_sent() -> None:
    assert _suppression() is None


def test_a_crossing_within_the_cooldown_is_not_sent_again() -> None:
    assert _suppression(last_notified_at=NOW - timedelta(minutes=10)) == SuppressedReason.COOLDOWN
    assert _suppression(last_notified_at=NOW - timedelta(minutes=31)) is None


def test_the_event_hourly_limit() -> None:
    assert _suppression(sent_this_hour=20) == SuppressedReason.EVENT_LIMIT
    assert _suppression(sent_this_hour=19) is None


def test_100_supersedes_80_when_both_cross_together() -> None:
    assert _suppression(firing_now={("quota_100", "t:ai")}) == SuppressedReason.SUPERSEDED
    assert _suppression(firing_now={("quota_100", "other:ai")}) is None
    assert _suppression(kind=AlertKind.QUOTA_100, firing_now={("quota_100", "t:ai")}) is None


# --- wording -------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(AlertKind))
def test_every_kind_has_plain_words(kind: AlertKind) -> None:
    text = describe(kind.value, "anthropic-1", {}, AlertNames("Build Night", "Lamplight", "Dan"))
    for part in (text.headline, text.detail, text.next_step):
        assert part
        assert part.strip() == part
        assert "None" not in part
        assert "{" not in part


def test_quota_words_name_the_limit() -> None:
    names = AlertNames("Build Night", "Lamplight")
    text = describe("quota_80", "x", {"percent": 80, "limiting": "spend_cap"}, names)
    assert text.headline == "Lamplight has used 80% of the event's spend cap"
    text = describe("quota_100", "x", {"limiting": "budget"}, names)
    assert text.headline == "Lamplight has used all of its AI budget"
    dan = AlertNames("E", "Lamplight", "Dan")
    text = describe("token_many_networks", "x", {"networks": 3}, dan)
    assert text.headline == "A sign-in for Dan (Lamplight) was used from 3 networks"


# --- sightings: privacy --------------------------------------------------------------------


def test_network_of_cuts_ipv4_to_its_24_and_ipv6_to_its_64() -> None:
    assert network_of("203.0.113.9") == ("203.0.113.0/24", 4)
    assert network_of("203.0.113.200") == network_of("203.0.113.9")
    assert network_of("203.0.114.9") != network_of("203.0.113.9")
    assert network_of("2001:db8:1:2:aaaa::1") == network_of("2001:db8:1:2:bbbb::2")
    assert network_of("2001:db8:1:2::1")[1] == 6
    assert network_of("2001:db8:1:3::1") != network_of("2001:db8:1:2::1")
    assert network_of("::ffff:203.0.113.9") == ("203.0.113.0/24", 4)


def test_network_ref_is_keyed_by_an_hkdf_key_short_and_never_the_address() -> None:
    key = network_key(PEPPER)
    assert key != PEPPER
    assert len(key) == 32
    ref, family = network_ref(key, "203.0.113.9")
    assert (len(ref), family) == (32, 4)
    assert "203" not in ref
    assert network_ref(key, "203.0.113.77")[0] == ref, "same /24"
    assert network_ref(network_key(b"q" * 32), "203.0.113.9")[0] != ref, "another pepper"
    assert network_ref(key, "198.51.100.1")[0] != ref
    # Not the token hashes' key: a network tag never equals a keyed hash of the same text.
    assert token_digest(PEPPER, "203.0.113.0/24").hex()[:32] != ref


M0 = NOW
M1 = NOW + timedelta(minutes=1)


def test_a_dual_stack_pair_in_the_same_minute_is_one_network() -> None:
    assert count_networks([("a4", 4, M0), ("a6", 6, M0)]) == 1
    # Seen in different minutes only: two networks.
    assert count_networks([("a4", 4, M0), ("a6", 6, M1)]) == 2
    # Three dual-stack computers at once are still three networks, not one.
    three = [(f"{c}{f}", f, M0) for c in "abc" for f in (4, 6)]
    assert count_networks(three) == 3
    # One IPv6 network can't absorb several IPv4 ones.
    assert count_networks([("a4", 4, M0), ("b4", 4, M0), ("a6", 6, M0)]) == 2
    assert count_networks([("a4", 4, M0), ("b4", 4, M1), ("c4", 4, M1), ("d4", 4, M1)]) == 4


def test_urgency_puts_100_before_80_and_covers_every_kind() -> None:
    assert set(URGENCY) == set(AlertKind)
    assert URGENCY.index(AlertKind.QUOTA_100) < URGENCY.index(AlertKind.QUOTA_80)


def test_token_from_headers_accepts_either_header_and_only_builder_tokens() -> None:
    token = new_builder_token()
    assert token_from_headers([(b"authorization", f"Bearer {token}".encode())]) == token
    assert token_from_headers([(b"x-api-key", token.encode())]) == token
    assert token_from_headers([(b"x-api-key", b"sk-ant-something-else")]) is None
    assert token_from_headers([]) is None


async def test_the_recorder_counts_per_token_network_and_minute_without_io() -> None:
    clock = [NOW.replace(second=10)]
    recorder = SightingRecorder(PEPPER, lambda: None, now=lambda: clock[0], max_pending=3)
    token = new_builder_token()
    recorder.note(token, "203.0.113.1")
    recorder.note(token, "203.0.113.99")  # the same /24
    recorder.note(token, "198.51.100.7")
    assert recorder.pending == 2
    key = next(iter(recorder._pending))
    assert key.token_hash == token_digest(PEPPER, token)
    assert key.minute == minute_of(NOW)
    assert recorder._pending[key] == 2
    clock[0] = NOW + timedelta(minutes=1)
    recorder.note(token, "203.0.113.1")
    recorder.note(token, "192.0.2.1")  # over max_pending: dropped and counted
    assert (recorder.pending, recorder.dropped) == (3, 1)
    # No database: the batch is dropped with a warning, never raised.
    assert await recorder.flush() == 0
    assert recorder.pending == 0
    await recorder.stop()


async def test_the_middleware_records_ai_routes_only_and_passes_requests_through() -> None:
    seen: list[str] = []
    recorder = SightingRecorder(PEPPER, lambda: None)
    recorder.note = lambda token, address: seen.append(address)  # type: ignore[method-assign]

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.append("app")

    middleware = TokenSightingMiddleware(app, recorder)
    token = new_builder_token()
    headers = [(b"x-api-key", token.encode())]

    async def nothing() -> Any:
        return {}

    async def ignore(message: Any) -> None:
        return None

    for path in ("/v1/messages", "/healthz", "/design/mcp", "/design/status"):
        scope = {
            "type": "http",
            "path": path,
            "headers": headers,
            "client": ("203.0.113.5", 4000),
        }
        await middleware(scope, nothing, ignore)
    # F-15: the design gateway's MCP endpoint is watched too.
    assert seen == ["203.0.113.5", "app", "app", "203.0.113.5", "app", "app"]


async def test_a_lifespan_ended_without_shutdown_leaves_no_timer_behind() -> None:
    """A cancelled lifespan never sends lifespan.shutdown; the recorder's timer must not
    outlive the app (it would write through a database that is gone)."""
    recorder = SightingRecorder(PEPPER, lambda: None, flush_seconds=60)
    recorder.note(new_builder_token(), "203.0.113.1")
    assert recorder._task is not None

    async def app(scope: Any, receive: Any, send: Any) -> None:
        raise asyncio.CancelledError

    async def receive() -> Any:
        return {"type": "lifespan.startup"}

    async def send(message: Any) -> None:
        return None

    with pytest.raises(asyncio.CancelledError):
        await TokenSightingMiddleware(app, recorder)({"type": "lifespan"}, receive, send)
    assert recorder._task is None
    recorder.note(new_builder_token(), "203.0.113.2")
    assert recorder._task is None  # requests still finishing don't restart it


async def test_the_middleware_flushes_on_shutdown() -> None:
    flushed = asyncio.Event()
    recorder = SightingRecorder(PEPPER, lambda: None)

    async def stop() -> None:
        flushed.set()

    recorder.stop = stop  # type: ignore[method-assign]
    messages = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])

    async def receive() -> Any:
        return next(messages)

    async def app(scope: Any, receive: Any, send: Any) -> None:
        await receive()
        assert not flushed.is_set()
        await receive()

    async def send(message: Any) -> None:
        return None

    await TokenSightingMiddleware(app, recorder)({"type": "lifespan"}, receive, send)
    assert flushed.is_set()


# --- webhook address -----------------------------------------------------------------------


PROD = WebhookPolicy.for_environment(Environment.PRODUCTION)
DEV = WebhookPolicy.for_environment(Environment.TEST)
HOOK = "https://hooks.slack.com/services/T000/B000/abc"


def resolver(answers: dict[str, list[str]]) -> Any:
    async def resolve(host: str, port: int) -> list[str]:
        return answers.get(host, [])

    return resolve


PUBLIC = resolver({"hooks.slack.com": ["34.235.104.97"]})


async def test_a_public_https_webhook_passes_and_is_pinned_to_its_address() -> None:
    target = await resolve_checked(f"  {HOOK} ", PROD, PUBLIC)
    assert (target.host, target.port, str(target.address)) == (
        "hooks.slack.com",
        443,
        "34.235.104.97",
    )


@pytest.mark.parametrize(
    ("url", "answers"),
    [
        ("", {}),
        ("http://hooks.slack.com/services/x", {"hooks.slack.com": ["34.235.104.97"]}),
        ("https://user:pw@hooks.slack.com/x", {"hooks.slack.com": ["34.235.104.97"]}),
        ("https://hooks.slack.com/a b", {}),
        ("ftp://example.org/x", {}),
        ("https://127.0.0.1/hook", {}),
        ("https://10.0.0.5/hook", {}),
        ("https://169.254.169.254/latest", {}),
        ("https://100.64.1.1/hook", {}),
        ("https://[::1]/hook", {}),
        ("https://[fd00:ec2::254]/hook", {}),
        ("https://[::ffff:10.0.0.1]/hook", {}),
        ("https://2130706433/hook", {}),
        ("https://0x7f000001/hook", {}),
        ("https://127.1/hook", {}),
        ("https://0177.0.0.1/hook", {}),
        ("https://unknown.example/hook", {}),
        ("https://rebind.example/hook", {"rebind.example": ["34.235.104.97", "10.1.2.3"]}),
        ("https://internal.example/hook", {"internal.example": ["192.168.1.9"]}),
        ("https://cgnat.example/hook", {"cgnat.example": ["100.100.0.1"]}),
        ("https://localhost/hook", {"localhost": ["127.0.0.1"]}),
    ],
)
async def test_unsafe_webhooks_are_refused_without_echoing_them(
    url: str, answers: dict[str, list[str]]
) -> None:
    with pytest.raises(WebhookBlockedError) as error:
        await resolve_checked(url, PROD, resolver(answers))
    assert "/hook" not in str(error.value), "never echo the address"
    assert "slack.com/services" not in str(error.value)


async def test_local_and_test_allow_loopback_only_not_everything() -> None:
    assert await resolve_checked("http://127.0.0.1:5000/hook", DEV, resolver({}))
    local = resolver({"localhost": ["127.0.0.1", "::1"]})
    assert await resolve_checked("http://localhost:5000/hook", DEV, local)
    for private in ("http://10.0.0.5/hook", "http://169.254.169.254/", "http://100.64.0.1/"):
        with pytest.raises(WebhookBlockedError):
            await resolve_checked(private, DEV, resolver({}))


async def test_the_sender_connects_to_the_checked_address_with_the_real_host() -> None:
    import httpx2 as httpx

    seen: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    sender = PinnedWebhookSender(PROD, resolver=PUBLIC, transport=httpx.MockTransport(handler))
    await sender.post(HOOK, {"text": "hi"})
    [request] = seen
    assert request.url.host == "34.235.104.97"
    assert request.url.path == "/services/T000/B000/abc"
    assert request.headers["host"] == "hooks.slack.com"
    assert request.extensions["sni_hostname"] == "hooks.slack.com"

    # A name that now resolves inside the network is refused at send time, generically.
    rebound = PinnedWebhookSender(
        PROD,
        resolver=resolver({"hooks.slack.com": ["10.0.0.7"]}),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(WebhookError) as error:
        await rebound.post(HOOK, {"text": "hi"})
    assert "slack" not in str(error.value)
    assert len(seen) == 1


def test_slack_escaping_keeps_names_from_pinging_or_linking() -> None:
    assert slack_escape("<!channel> & <https://evil|x>") == (
        "&lt;!channel&gt; &amp; &lt;https://evil|x&gt;"
    )


def test_a_chat_message_never_carries_raw_markup_from_names() -> None:
    from pathcreators.alerts.models import AlertState

    for name in ("<!channel>", "<https://evil|x>"):
        names = AlertNames("Build <!here> Night", name, "<@U123>")
        text = describe("token_many_networks", "t", {"networks": 4}, names)
        state = AlertState(kind="token_many_networks", subject="t", details={})
        composed = Composed(state=state, event=None, text=text, link="https://p.example/console")
        payload = composed.chat_payload()["text"]
        body = payload.split("*", 2)[2]  # after our own bold title
        assert "<" not in body
        assert ">" not in body
        assert "&lt;" in body


async def test_health_is_unknown_not_healthy_when_redis_is_down() -> None:
    import socket

    from redis.asyncio import Redis

    with socket.socket() as probe:  # a free port, then closed: nothing listens there
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    client = Redis.from_url(
        f"redis://127.0.0.1:{port}/0", socket_timeout=1, socket_connect_timeout=1
    )
    try:
        assert await RedisHealthReader(client).failures(["anthropic-1"]) is None
    finally:
        await client.aclose()


def test_sightings_are_off_without_a_pepper_and_on_with_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert install_token_sightings(FastAPI()) is False
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    app = FastAPI()
    assert install_token_sightings(app) is True
    assert isinstance(app.state.token_sightings, SightingRecorder)
    assert any(getattr(m, "cls", None) is TokenSightingMiddleware for m in app.user_middleware)


def test_the_real_gateway_factory_installs_sightings_through_its_extension_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathcreators.gateway.app import create_app as create_gateway
    from pathcreators.gateway.app import load_gateway_middlewares

    assert "pathcreators.alerts.gateway_middleware" in [
        m.__name__ for m in load_gateway_middlewares()
    ]
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    app = create_gateway()
    assert "pathcreators.alerts.gateway_middleware" in app.state.gateway_middlewares
    assert isinstance(app.state.token_sightings, SightingRecorder)
