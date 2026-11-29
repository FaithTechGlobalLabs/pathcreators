"""E06.S2.T2 end to end: a real builder token from the device flow (E06.S1) → the gateway with
its default, database-backed access pipeline → the fake Anthropic upstream.

A revoked token gets 401; a team rejected afterwards is refused. The access caches are set
to 0 s here so each step is visible at once; in production they all use the builder-token
verifier's 10 s (``test_access_caches_never_outlive_the_token_cache``).
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, approved_team, auth, clock, sign_in_creator
from tests.db.test_team_approval import manager_of
from tests.db.test_teams_api import DANIEL, People, ok, people, start_event_now
from tests.gateway.conftest import MemoryUsageSink, events, msg_body
from tests.gateway.fakes import anthropic_upstream

__all__ = ["auth", "clock", "people"]


@asynccontextmanager
async def gateway_on(
    app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[httpx.AsyncClient, MemoryUsageSink, Any]]:
    """The real gateway app with its default access pipeline, on the test database."""
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    get_settings.cache_clear()
    pool_key = "sk-fake-" + secrets.token_hex(12)
    fake = anthropic_upstream.create_app("anthropic-1", pool_key)
    credential_id = uuid.uuid4()
    usage = MemoryUsageSink()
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
        usage=usage,
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        http_client=lambda: httpx.AsyncClient(
            mounts={"http://anthropic.test": httpx.ASGITransport(app=fake)}
        ),
    )
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            yield client, usage, fake.state.fake


def claude_code_headers(token: str) -> dict[str, str]:
    """Claude Code sends the apiKeyHelper output as both headers."""
    return {"authorization": f"Bearer {token}", "x-api-key": token}


async def test_a_device_flow_token_works_until_revoked_or_the_team_is_rejected(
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
        first = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]

        async with gateway_on(app_database_url, monkeypatch) as (gateway, usage, upstream):
            body = msg_body("MOCK:WRITE path=/work/a.txt content=hi")
            r = await gateway.post("/v1/messages", json=body, headers=claude_code_headers(first))
            assert r.status_code == 200, r.text
            assert events(r.content)[-1][0] == "message_stop"
            assert str(usage.records[-1].team_id) == team_id
            assert str(usage.records[-1].event_id) == event_id
            assert len(upstream.requests) == 1

            # `creator logout` revokes the token: the gateway answers 401 at once.
            out = await terminal.client.post(
                "/api/creator/logout", headers={"Authorization": f"Bearer {first}"}
            )
            assert out.status_code == 204
            r = await gateway.post("/v1/messages", json=body, headers=claude_code_headers(first))
            assert r.status_code == 401
            assert r.json()["error"]["pathcreators_code"] == "bad_token"

            # Signed in again; then the event manager rejects the team.
            again = await sign_in_creator(terminal.client, daniel, team_id, clock)
            second = again["access_token"]
            r = await gateway.post("/v1/messages", json=body, headers=claude_code_headers(second))
            assert r.status_code == 200
            sam = await manager_of(auth, people, event_id)
            await ok(sam, "POST", f"/api/teams/{team_id}/reject", {"reason": "Not a real team."})
            r = await gateway.post("/v1/messages", json=body, headers=claude_code_headers(second))
            # Refused by the team check at once, or with 401 once the outbox subscriber has
            # revoked the team's tokens: either way, no upstream call.
            assert r.status_code in (401, 429), r.text
            if r.status_code == 429:
                assert r.json()["error"]["pathcreators_code"] == "team_rejected"
                assert r.headers["x-should-retry"] == "false"
            assert len(upstream.requests) == 2  # the two accepted requests only


async def test_access_caches_never_outlive_the_token_cache(
    monkeypatch: pytest.MonkeyPatch, isolated_settings: Any, app_database_url: str
) -> None:
    from pathcreators.db.session import Database
    from pathcreators.gateway.app import default_pipeline
    from pathcreators.settings import Settings

    (isolated_settings / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "7")
    get_settings.cache_clear()
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert database is not None
    try:
        pipeline = default_pipeline(Settings(), database)
        ttls = {step.name: _ttl(step) for step in pipeline.steps}
    finally:
        await database.dispose()
    assert ttls == {"token": 7.0, "builder": 7.0, "team": 7.0, "window": 7.0}


def _ttl(step: Any) -> float:
    target = next(v for k, v in vars(step).items() if k in ("verifier", "directory", "windows"))
    if hasattr(target, "_cache") and hasattr(target._cache, "_ttl"):
        return float(target._cache._ttl)
    return float(target._ttl)
