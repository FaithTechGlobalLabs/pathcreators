"""Review hardening (E10.S1): a design configuration error never stops the AI gateway, start-up
failures stop what already started, fake Mobbin stays local, cancelled searches are still
metered, and a builder is told a search didn't count only when that is true."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI

from pathcreators.design_gateway import wiring as design_wiring
from pathcreators.design_gateway.limits import DesignLimiterUnavailableError, MemoryDesignLimiter
from pathcreators.domain.upstreams import StaticUpstreamSource
from pathcreators.gateway import app as gateway_app
from pathcreators.gateway.access.pipeline import AccessGrant, standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.prober import HealthProber
from pathcreators.integrations.mobbin import DesignResult, Image, Kind, MobbinClient, Platform
from pathcreators.settings import Environment, Settings, get_settings
from tests.design_gateway.support import design_gateway, text_of


@pytest.fixture
def fresh_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    monkeypatch.setenv("PATHCREATORS_SECRETS_DIR", str(tmp_path))  # no mobbin_api_key
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_a_design_configuration_error_only_switches_design_off(
    monkeypatch: pytest.MonkeyPatch,
    fresh_settings: Any,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("PATHCREATORS_DESIGN_ORG_REQUESTS_PER_MINUTE", "0")  # invalid (ge=1)
    async with design_gateway() as h:
        assert h.gateway.disabled is not None
        async with h.asgi_client(h.token) as client:
            assert (await client.get("/healthz")).status_code == 200, "the AI gateway serves"
            status = await client.get("/design/status")
        assert status.status_code == 503
        assert status.json()["error"]["pathcreators_code"] == "design_disabled"
        result = await h.call("search_screens", {"query": "checkout"})
        assert result.isError
        assert "switched off on the gateway" in text_of(result)
        assert h.mobbin.state.searches() == []
    assert "design_gateway.disabled" in logged(capsys, caplog)


class Recorder:
    def __init__(self) -> None:
        self.stopped: list[str] = []


async def test_a_failed_start_stops_what_already_started(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = Recorder()

    @asynccontextmanager
    async def broken(*args: Any, **kwargs: Any) -> AsyncIterator[None]:
        raise RuntimeError("boom")
        yield  # pragma: no cover

    original_stop = HealthProber.stop

    async def stop(self: Any) -> None:
        seen.stopped.append("prober")
        await original_stop(self)

    class Client(httpx.AsyncClient):
        async def aclose(self) -> None:
            seen.stopped.append("client")
            await super().aclose()

    monkeypatch.setattr(design_wiring, "running", broken)
    monkeypatch.setattr(HealthProber, "stop", stop)
    stub = StubAccess()
    app = gateway_app.create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource([]),
        credentials=StaticCredentialResolver({}),
        http_client=lambda: Client(),
    )
    with pytest.raises(RuntimeError, match="boom"):
        async with LifespanManager(app):
            pass
    assert seen.stopped == ["prober", "client"], "stopped in reverse order of starting"


def logged(capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture) -> str:
    out = capsys.readouterr()
    records = [f"{r.levelname} {r.getMessage()}" for r in caplog.records]
    return "\n".join([out.out, out.err, *records])


async def _run_wiring(environment: Environment) -> Any:
    app = FastAPI()
    stub = StubAccess()
    settings = Settings(environment=environment)
    async with design_wiring.running(
        app,
        settings=settings,
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        database=None,
        redis=None,
    ) as gateway:
        return gateway


@pytest.mark.parametrize("environment", [Environment.STAGING, Environment.PRODUCTION])
async def test_fake_mobbin_is_refused_outside_local_and_test(
    environment: Environment,
    monkeypatch: pytest.MonkeyPatch,
    fresh_settings: Any,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("PATHCREATORS_MOBBIN_MODE", "fake")
    gateway = await _run_wiring(environment)
    assert gateway.mobbin_mode == "disabled"
    assert "only allowed locally and in tests" in (gateway.disabled or "")
    assert "design_gateway.disabled" in logged(capsys, caplog)


async def test_a_missing_key_is_a_warning_when_deployed(
    fresh_settings: Any, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    gateway = await _run_wiring(Environment.STAGING)
    assert gateway.mobbin_mode == "not_configured"
    text = logged(capsys, caplog)
    lines = [line for line in text.splitlines() if "mobbin_not_configured" in line]
    assert lines, text
    assert "warning" in lines[0].lower()
    local = await _run_wiring(Environment.LOCAL)
    assert local.mobbin_mode == "fake", "locally the built-in fake serves"


class Hanging(MobbinClient):
    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def search(
        self, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> list[DesignResult]:
        self.started.set()
        await asyncio.sleep(3600)
        return []

    async def image(self, url: str) -> Image | None:
        return None


async def test_a_cancelled_search_is_still_metered() -> None:
    mobbin = Hanging()
    async with design_gateway(mobbin=mobbin) as h:
        grant = AccessGrant(uuid.uuid4(), uuid.uuid4(), h.team_id, h.event_id)
        task = asyncio.create_task(
            h.gateway.search(grant, "screen", "checkout", platform="web", limit=3)
        )
        await mobbin.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await h.limiter.used(h.team_id) == 1, "it kept its place in the quota"
        assert h.usage.total("requests") == 1, "and the database will count it"


class NoRefund(MemoryDesignLimiter):
    async def refund(self, team_id: uuid.UUID) -> None:
        raise DesignLimiterUnavailableError("ConnectionError")


async def test_a_failed_give_back_is_not_called_free() -> None:
    async with design_gateway(limiter=NoRefund()) as h:
        h.mobbin.state.mode = "error500"
        result = await h.call("search_screens", {"query": "checkout"})
        assert result.isError
        text = text_of(result)
        assert "didn't count" not in text
        assert "may have counted" in text
