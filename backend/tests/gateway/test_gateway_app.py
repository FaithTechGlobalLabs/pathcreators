"""The gateway entrypoint with its default wiring (E06.S2.T2 structure)."""

from __future__ import annotations

import socket

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from pathcreators.db.settings import DatabaseSettings
from pathcreators.gateway.app import GatewayConfigError, check_gateway_deployment, create_app
from pathcreators.settings import Environment, Settings, get_settings
from tests.gateway.conftest import msg_body


async def test_defaults_without_database_fail_closed() -> None:
    """No DB, no Redis, no real token lookup yet: the gateway starts, answers health, and
    refuses every builder token with 401 (it never serves an unauthenticated request)."""
    app = create_app()
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            assert (await client.get("/healthz")).json() == {"status": "ok"}
            ready = (await client.get("/readyz")).json()
            assert ready == {"status": "ok", "redis": "not_configured"}
            r = await client.post(
                "/v1/messages", json=msg_body("hi"), headers={"x-api-key": "pcb_anything"}
            )
            assert r.status_code == 401
            assert r.json()["error"]["pathcreators_code"] == "bad_token"
            assert r.headers["x-request-id"]
            assert (await client.get("/docs")).status_code == 404
            assert (await client.get("/openapi.json")).status_code == 404


async def test_readyz_reports_an_unreachable_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_REDIS_URL", "redis://127.0.0.1:1/0")
    app = create_app(Settings())
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            assert (await client.get("/readyz")).json()["redis"] == "unavailable"


def test_staging_needs_redis() -> None:
    staging = Settings(environment=Environment.STAGING, trusted_proxy_cidrs="10.0.0.0/8")
    with pytest.raises(GatewayConfigError, match="redis_url"):
        check_gateway_deployment(staging)
    check_gateway_deployment(
        Settings(
            environment=Environment.STAGING,
            trusted_proxy_cidrs="10.0.0.0/8",
            redis_url=SecretStr("redis://redis:6379/0"),
        )
    )


def test_entrypoint_module_exists() -> None:
    """``docker/entrypoint.sh gateway`` starts ``pathcreators.gateway.app:create_app`` when the
    module exists, instead of the placeholder."""
    import importlib.util

    assert importlib.util.find_spec("pathcreators.gateway.app") is not None


async def test_the_gateway_process_serves_its_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    """With PATHCREATORS_METRICS_PORT set (the chart sets 9100 for every backend role), the
    gateway starts the metrics server, and Prometheus finds the gateway series there
    (monitoring.scrape includes gateway). Bound to 127.0.0.1 here, on this story's ports."""
    from pathcreators.observability import metrics, setup
    from tests.gateway.conftest import gateway

    port = next(p for p in range(59230, 59240) if _free(p))
    started: list[int] = []

    def local_only(p: int, addr: str = "0.0.0.0") -> bool:  # noqa: S104 - the default we replace
        started.append(p)
        return metrics.start_metrics_server(p, addr="127.0.0.1")

    monkeypatch.setattr(setup, "start_metrics_server", local_only)
    monkeypatch.setenv("PATHCREATORS_METRICS_PORT", str(port))
    async with gateway() as gw:
        r = await gw.post("/v1/messages", msg_body("hi", stream=False))
        assert r.status_code == 200
    assert started == [port]
    async with httpx.AsyncClient() as client:
        text = (await client.get(f"http://127.0.0.1:{port}/metrics", timeout=5)).text
    assert (
        'pathcreators_gateway_requests_total{gateway="ai",route="/v1/messages",status_class="2xx"}'
        in text
    )
    assert 'component="gateway"' in text  # the platform HTTP metrics, labelled gateway


def _free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def test_tokens_unchecked_locally_fail_closed_and_staging_refuses() -> None:
    from pathcreators.db.session import Database
    from pathcreators.gateway.access.stub import UnavailableLookups
    from pathcreators.gateway.app import default_pipeline

    local = default_pipeline(Settings(), None)  # no database: fail closed
    assert isinstance(local.steps[0].verifier, UnavailableLookups)  # type: ignore[attr-defined]
    staging = Settings(
        environment=Environment.STAGING,
        trusted_proxy_cidrs="10.0.0.0/8",
        redis_url=SecretStr("redis://redis:6379/0"),
    )
    with pytest.raises(GatewayConfigError, match="database_url"):
        default_pipeline(staging, None)
    # a database but no builder_token_pepper secret
    database = Database.from_settings(
        DatabaseSettings(database_url=SecretStr("postgresql+asyncpg://u:p@127.0.0.1:1/db"))
    )
    assert database is not None
    assert isinstance(default_pipeline(Settings(), database).steps[0].verifier, UnavailableLookups)  # type: ignore[attr-defined]
    with pytest.raises(GatewayConfigError, match="builder_token_pepper"):
        default_pipeline(staging, database)


async def test_client_config_tells_creator_where_the_gateway_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathcreators.app import create_app as create_api

    async def get() -> httpx.Response:
        app = create_api()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as client:
            return await client.get("/api/gateway/client-config")

    r = await get()  # local http address, nothing configured
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "gateway_not_configured"

    monkeypatch.setenv("PATHCREATORS_AUTH_PUBLIC_BASE_URL", "https://pathcreators.example.org")
    get_settings.cache_clear()
    r = await get()
    assert r.json() == {
        "base_url": "https://gateway.pathcreators.example.org",
        "attribution": "runs Claude Code",
    }

    monkeypatch.setenv("PATHCREATORS_GATEWAY_PUBLIC_URL", "http://127.0.0.1:59210/")
    get_settings.cache_clear()
    r = await get()
    assert r.json()["base_url"] == "http://127.0.0.1:59210"
    assert r.headers["cache-control"] == "no-store"
