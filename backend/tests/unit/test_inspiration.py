"""Team-page inspiration (E10.S3) without a database: the licence switch's defaults, the member
pass, which image and link URLs reach the browser, and how refusals read on the page."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from pydantic import SecretStr, ValidationError

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.design_gateway.limits import MemoryDesignLimiter
from pathcreators.design_gateway.service import (
    DesignGateway,
    DesignRefusal,
    StaticDesignQuotas,
)
from pathcreators.gateway.access.pipeline import AccessDenied, standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.metering.design import MemoryDesignUsage
from pathcreators.inspiration import service as inspiration_service
from pathcreators.inspiration.access import MemberPasses, _parse, member_pass
from pathcreators.inspiration.service import (
    InspirationSearchIn,
    Refused,
    WebSearch,
    _refused,
    access_text,
    unavailable_state,
    web_search_of,
    web_search_running,
)
from pathcreators.inspiration.settings import InspirationSettings
from pathcreators.integrations.mobbin import (
    DesignResult,
    FakeMobbinClient,
    Image,
    Kind,
    MobbinClient,
    MobbinSettings,
    Platform,
)
from pathcreators.settings import Environment, get_settings


@pytest.mark.parametrize(
    ("value", "environment", "on"),
    [
        (None, Environment.LOCAL, True),
        (None, Environment.TEST, True),
        (None, Environment.STAGING, False),
        (None, Environment.PRODUCTION, False),
        (True, Environment.PRODUCTION, True),
        (False, Environment.LOCAL, False),
    ],
)
def test_the_licence_switch_is_off_in_production_until_d02_is_confirmed(
    value: bool | None, environment: Environment, on: bool
) -> None:
    settings = InspirationSettings(inspiration_web_search=value)
    assert settings.web_search_on(environment) is on


def test_member_pass_round_trip_and_garbage() -> None:
    ids = (uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    assert _parse(member_pass(*ids)) == ids
    for bad in ("", "pcb_abc", "web-member:1:2:3", f"other:{ids[0]}:{ids[1]}:{ids[2]}",
                f"web-member:{ids[0]}:{ids[1]}"):  # fmt: skip
        assert _parse(bad) is None


async def test_a_builder_token_is_not_a_member_pass() -> None:
    def no_db() -> None:
        raise AssertionError("garbage never reaches the database")

    passes = MemberPasses(no_db)  # type: ignore[arg-type]
    assert await passes.verify("pcb_" + "x" * 24) is None


class Evil(MobbinClient):
    """Results whose URLs point anywhere: only Mobbin's hosts may reach the browser."""

    name = "evil"

    async def search(
        self, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> list[DesignResult]:
        urls = [
            ("https://cdn.mobbin.com/a.png", "https://mobbin.com/screens/a"),
            ("https://attacker.example/b.png", "javascript:alert(1)"),
            ("http://mobbin.com/c.png", "http://mobbin.com/screens/c"),
            ("https://user:pw@mobbin.com/d.png", "https://evil.example/screens/d"),
            ("", None),
        ]
        return [
            DesignResult(kind, f"r{i}", f"Result {i}", "App", platform, image, link=link)
            for i, (image, link) in enumerate(urls)
        ]

    async def image(self, url: str) -> Image | None:
        raise AssertionError("the team page never fetches images")


def _search(mobbin: MobbinClient, stub: StubAccess, quota: int = 5) -> tuple[WebSearch, uuid.UUID]:
    event_id = stub.add_event("Build Night Beirut")
    team_id = stub.add_team()
    gateway = DesignGateway(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        limiter=MemoryDesignLimiter(),
        quotas=StaticDesignQuotas({event_id: quota}),
        mobbin=mobbin,
        usage=MemoryDesignUsage(),
    )
    gateway.settings = gateway.settings.model_copy(update={"design_images_per_search": 0})
    return WebSearch(gateway, MobbinSettings(mobbin_api_url="https://api.mobbin.com")), team_id


async def test_only_mobbin_hosts_reach_the_browser() -> None:
    stub = StubAccess()
    search, team_id = _search(Evil(), stub)
    session_id, user_id = uuid.uuid4(), uuid.uuid4()
    stub.add_builder(
        member_pass(session_id, user_id, team_id),
        team_id=team_id,
        event_id=next(iter(stub.windows)),
    )
    out = await search.search(session_id, user_id, team_id, InspirationSearchIn(query="cart"))
    assert [(r.image_url, r.link) for r in out.results] == [
        ("https://cdn.mobbin.com/a.png", "https://mobbin.com/screens/a"),
        (None, None),
        (None, None),
        (None, None),
        (None, None),
    ]
    assert (out.searches_used, out.searches_left) == (1, 4)


async def test_the_built_in_fakes_images_are_not_mobbins_so_they_are_dropped() -> None:
    stub = StubAccess()
    search, team_id = _search(FakeMobbinClient(), stub)
    session_id, user_id = uuid.uuid4(), uuid.uuid4()
    token = member_pass(session_id, user_id, team_id)
    stub.add_builder(token, team_id=team_id, event_id=next(iter(stub.windows)))
    out = await search.search(session_id, user_id, team_id, InspirationSearchIn(query="cart"))
    assert out.results
    assert all(r.image_url is None for r in out.results)


async def test_a_pass_for_someone_else_is_refused() -> None:
    stub = StubAccess()
    search, team_id = _search(FakeMobbinClient(), stub)
    with pytest.raises(Refused) as refused:
        await search.search(uuid.uuid4(), uuid.uuid4(), team_id, InspirationSearchIn(query="cart"))
    assert (refused.value.status, refused.value.message) == (
        403,
        "Sign in to PathCreators to continue.",
    )


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("design_quota", 429),
        ("design_quota_none", 429),
        ("design_team_rate", 429),
        ("design_org_rate", 429),
        ("design_paused", 429),
        ("upstream_rate", 429),
        ("design_unavailable", 503),
        ("design_not_ready", 503),
        ("design_disabled", 503),
        ("upstream_not_configured", 503),
        ("upstream_auth", 502),
        ("upstream_error", 502),
    ],
)
def test_refusals_map_to_http(code: str, status: int) -> None:
    refused = _refused(DesignRefusal(code, "PathCreators: design quota reached. More.", 12))
    assert (refused.status, refused.retry_after) == (status, 12)
    if code in ("design_disabled", "upstream_not_configured"):
        assert refused.message.startswith("Design inspiration isn't set up")
    else:
        assert refused.message == "Design quota reached. More."


def test_access_refusals_never_mention_the_terminal() -> None:
    for code in ("no_token", "bad_token", "signed_out_at_close", "builder_not_on_team",
                 "builder_suspended", "team_not_approved", "team_rejected", "team_withdrawn",
                 "team_suspended", "event_closed", "event_unknown"):  # fmt: skip
        text = access_text(AccessDenied(code, "PathCreators: run `creator login`."))
        assert "creator login" not in text.lower(), code
        assert "PathCreators:" not in text, code
    opens = access_text(AccessDenied("window_not_open", "PathCreators: the window opens Fri."))
    assert opens == "The window opens Fri."


# --- starting up never fails ------------------------------------------------------------------


def _nowhere() -> Database:
    database = Database.from_settings(
        DatabaseSettings(database_url=SecretStr("postgresql+asyncpg://u:p@127.0.0.1:1/none"))
    )
    assert database is not None
    return database


class _Log:
    """Records the service's log calls. Replaces its module logger: earlier tests may have
    configured structlog to cache loggers, which ``capture_logs`` can't see into."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def _record(self, level: str) -> Any:
        def record(event: str, **fields: Any) -> None:
            self.events.append({"event": event, "log_level": level, **fields})

        return record

    def __getattr__(self, level: str) -> Any:
        return self._record(level)


async def _started(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch, *, db: bool = True
) -> tuple[str, str]:
    """Run the lifespan with ``env``; say what the section would show."""
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    app = FastAPI()
    if db:
        app.state.database = _nowhere()
    recorder = _Log()
    monkeypatch.setattr(inspiration_service, "log", recorder)
    try:
        async with web_search_running(app):
            shown = "running" if web_search_of(app) is not None else unavailable_state(app)
        errors = " ".join(
            f"{e['event']} {e.get('reason', '')}"
            for e in recorder.events
            if e["log_level"] == "error"
        )
        return shown, errors
    finally:
        if db:
            await app.state.database.dispose()
        get_settings.cache_clear()


async def test_without_a_database_the_section_says_not_set_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shown, errors = await _started({}, monkeypatch, db=False)
    assert shown == "not_set_up"
    assert "no database" in errors


async def test_a_bad_switch_value_is_off_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = {"PATHCREATORS_INSPIRATION_WEB_SEARCH": "perhaps"}
    assert await _started(env, monkeypatch) == ("off", "inspiration.web_search_misconfigured ")


async def test_bad_device_auth_settings_fall_back_to_the_default_cache_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = {"PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS": "a while"}
    assert await _started(env, monkeypatch) == ("running", "inspiration.cache_seconds_default ")


async def test_a_malformed_redis_url_leaves_it_not_set_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = {"PATHCREATORS_REDIS_URL": "not a redis url"}
    assert await _started(env, monkeypatch) == (
        "not_set_up",
        "inspiration.web_search could not be set up",
    )


def test_a_query_of_spaces_is_refused() -> None:
    assert InspirationSearchIn(query="  cart  ").query == "cart"
    for blank in ("   ", " a ", "\t\n"):
        with pytest.raises(ValidationError):
            InspirationSearchIn(query=blank)
