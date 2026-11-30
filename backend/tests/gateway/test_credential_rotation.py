"""Rotating an upstream credential while builders work (E12.S4, NFR-01, GW-04).

The real gateway app and the real ``StoreCredentialResolver`` over a fake store, in front of
the fake Anthropic API. The fake accepts only the keys a test tells it to, so "the old key was
revoked at the provider" is real here.

* The admin rotates; the routing version moves (the credentials API bumps it): the next
  request is signed with the new key, and no request is refused.
* The provider revokes the old key before the gateway noticed the rotation (no version bump):
  the refused request is retried once with the new key on the same upstream (one more
  attempt, on record), the builder gets a normal answer and the upstream is not marked
  unhealthy.
* A value is never retried as is: a key revoked without a rotation, a rotation to a bad key,
  or a revocation long after an earlier rotation each cost one call, and the upstream is
  tripped as before.
* The store failing while the gateway checks for a rotation never turns into a 500: the
  request fails over to the next upstream.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from pathcreators.domain.upstreams import StaticUpstreamSource
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import AdapterUnavailableError
from pathcreators.gateway.providers.credentials import StoreCredentialResolver
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.gateway.providers.routing import MemoryRoutingVersion
from pathcreators.settings import get_settings
from tests.gateway.conftest import MemoryUsageSink, msg_body
from tests.gateway.fakes.anthropic_upstream import FakeState, fingerprint
from tests.gateway.routing_support import make_world

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


class FakeStore:
    """The credential store's ``reveal``, over values a test can rotate."""

    def __init__(self, values: dict[uuid.UUID, str]) -> None:
        self.values = dict(values)
        self.reveals = 0
        self.down = False

    async def reveal(self, db: object, credential_id: uuid.UUID) -> SecretStr:
        self.reveals += 1
        if self.down:
            raise ConnectionError("the database blinked")
        return SecretStr(self.values[credential_id])


@asynccontextmanager
async def _no_session() -> AsyncIterator[None]:
    yield None


@dataclass
class Rig:
    client: httpx.AsyncClient
    token: str
    store: FakeStore
    fake: FakeState
    fallback: FakeState
    resolver: StoreCredentialResolver
    fallback_credential_id: uuid.UUID
    credential_id: uuid.UUID
    version: MemoryRoutingVersion
    health: MemoryHealthStore
    usage: MemoryUsageSink

    async def ask(self) -> httpx.Response:
        headers = {"authorization": f"Bearer {self.token}", "anthropic-version": "2023-06-01"}
        return await self.client.post(
            "/v1/messages", json=msg_body("hello", stream=False, tools=False), headers=headers
        )

    def rotate_in_store(self) -> str:
        new = "sk-fake-" + secrets.token_hex(12)
        self.store.values[self.credential_id] = new
        return new


@asynccontextmanager
async def rig(*, refresh_seconds: float = 30.0) -> AsyncIterator[Rig]:
    world = make_world()
    spec = world.specs["key-a"]
    fallback = replace(world.specs["key-b"], tier=2, enabled=True)
    assert spec.credential_id is not None
    assert fallback.credential_id is not None
    store = FakeStore(
        {c: world.credentials._secrets[c] for c in (spec.credential_id, fallback.credential_id)}
    )
    resolver = StoreCredentialResolver(store, _no_session, ttl_seconds=3600)  # type: ignore[arg-type]
    token = "pcb_" + secrets.token_urlsafe(18)
    stub = StubAccess.with_one_builder(token)
    version = MemoryRoutingVersion()
    health = MemoryHealthStore()
    usage = MemoryUsageSink()
    # Check the routing version on every request: with a 1 ms window, a request sent right
    # after a bump could land inside it and miss the bump (the setting must be above 0).
    os.environ["PATHCREATORS_GATEWAY_ROUTING_CHECK_SECONDS"] = "1e-9"
    os.environ["PATHCREATORS_GATEWAY_UPSTREAM_REFRESH_SECONDS"] = str(refresh_seconds)
    os.environ["PATHCREATORS_GATEWAY_HEALTH_PROBE_SECONDS"] = "0"
    get_settings.cache_clear()
    try:
        app = create_app(
            access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
            upstreams=StaticUpstreamSource([replace(spec, enabled=True), fallback]),
            credentials=resolver,
            policies=StaticPolicySource(RoutingPolicy()),
            usage=usage,
            health=health,
            http_client=world.http_client,
            routing_version=version,
        )
    finally:
        del os.environ["PATHCREATORS_GATEWAY_ROUTING_CHECK_SECONDS"]
        del os.environ["PATHCREATORS_GATEWAY_UPSTREAM_REFRESH_SECONDS"]
        del os.environ["PATHCREATORS_GATEWAY_HEALTH_PROBE_SECONDS"]
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway.test") as client:
            yield Rig(
                client=client,
                token=token,
                store=store,
                fake=world.anthropic["key-a"],
                fallback=world.anthropic["key-b"],
                resolver=resolver,
                fallback_credential_id=fallback.credential_id,
                credential_id=spec.credential_id,
                version=version,
                health=health,
                usage=usage,
            )


def _keys_seen(fake: FakeState) -> list[str | None]:
    return [r["x_api_key_sha256"] for r in fake.requests if r.get("path") == "/v1/messages"]


async def test_after_a_rotation_the_next_request_uses_the_new_key() -> None:
    async with rig() as r:
        old = r.fake.key
        assert (await r.ask()).status_code == 200
        new = r.rotate_in_store()
        await r.version.bump()  # what the credentials API does after the rotation commits
        r.fake.key = new  # the provider revokes the old key straight away
        for _ in range(3):
            answer = await r.ask()
            assert answer.status_code == 200, answer.text
        seen = _keys_seen(r.fake)
        assert seen == [fingerprint(old), fingerprint(new), fingerprint(new), fingerprint(new)]
        assert all(rec.outcome == "ok" for rec in r.usage.records)
        assert all(a.endswith(":ok") for rec in r.usage.records for a in rec.attempts)
        assert (await r.health.states(["key-a"]))["key-a"].failures == 0


async def test_a_request_racing_the_rotation_is_retried_with_the_new_key() -> None:
    async with rig() as r:
        old = r.fake.key
        assert (await r.ask()).status_code == 200
        new = r.rotate_in_store()
        r.fake.key = new  # revoked before the gateway heard of the rotation (no bump)
        answer = await r.ask()
        assert answer.status_code == 200, answer.text  # the builder notices nothing
        assert _keys_seen(r.fake) == [fingerprint(old), fingerprint(old), fingerprint(new)]
        assert r.usage.records[-1].outcome == "ok"
        assert r.usage.records[-1].upstream == "key-a"
        assert r.usage.records[-1].attempts == ["key-a:key_rotated", "key-a:ok"]
        assert _keys_seen(r.fallback) == []
        assert (await r.health.states(["key-a"]))["key-a"].failures == 0
        assert (await r.ask()).status_code == 200
        assert _keys_seen(r.fake)[-1] == fingerprint(new)  # and it keeps the new one


async def test_a_key_revoked_without_a_rotation_is_not_retried() -> None:
    async with rig() as r:
        assert (await r.ask()).status_code == 200
        r.fake.key = "sk-fake-" + secrets.token_hex(12)  # revoked; the store still has the old
        answer = await r.ask()
        assert answer.status_code == 200  # served by the fallback
        assert len(_keys_seen(r.fake)) == 2  # one refused call, no retry
        assert r.usage.records[-1].attempts == ["key-a:bad_key", "key-b:ok"]
        assert (await r.health.states(["key-a"]))["key-a"].failures == 1


async def test_a_rotation_to_a_bad_key_costs_one_call_not_two() -> None:
    async with rig() as r:
        assert (await r.ask()).status_code == 200
        r.rotate_in_store()  # the admin pasted a key the provider doesn't know
        await r.version.bump()
        answer = await r.ask()
        assert answer.status_code == 200
        assert len(_keys_seen(r.fake)) == 2  # the new (bad) value once, never again as is
        assert r.usage.records[-1].attempts == ["key-a:bad_key", "key-b:ok"]
        assert (await r.health.states(["key-a"]))["key-a"].failures == 1


async def test_a_revocation_after_an_earlier_rotation_is_not_retried() -> None:
    async with rig() as r:
        new = r.rotate_in_store()
        await r.version.bump()
        r.fake.key = new
        assert (await r.ask()).status_code == 200
        r.fake.key = "sk-fake-" + secrets.token_hex(12)  # later revoked at the provider
        answer = await r.ask()
        assert answer.status_code == 200
        assert _keys_seen(r.fake) == [fingerprint(new), fingerprint(new)]
        assert r.usage.records[-1].attempts == ["key-a:bad_key", "key-b:ok"]


async def test_a_store_failure_while_checking_for_a_rotation_fails_over() -> None:
    async with rig() as r:
        assert (await r.ask()).status_code == 200  # key-a's value is cached
        await r.resolver.secret_for(r.fallback_credential_id)  # and key-b's
        r.fake.key = "sk-fake-" + secrets.token_hex(12)  # key-a revoked
        r.store.down = True  # re-opening key-a's value fails
        answer = await r.ask()
        assert answer.status_code == 200, answer.text  # key-b served it
        assert len(_keys_seen(r.fake)) == 2  # refused once, not retried
        assert r.usage.records[-1].attempts == ["key-a:bad_key", "key-b:ok"]
        assert (await r.health.states(["key-a"]))["key-a"].failures == 1


async def test_a_store_failure_opening_a_key_is_never_a_500() -> None:
    async with rig() as r:
        r.store.down = True
        answer = await r.ask()
        assert answer.status_code != 500, answer.text
        assert r.usage.records[-1].outcome != "internal_error"


async def test_a_store_outage_with_nothing_cached_never_opens_a_circuit() -> None:
    """E14.S6 R-24: a database blink used to count as a failure of every upstream, and the
    shared cooldown escalated to minutes on every replica. It is our failure, not theirs."""
    async with rig() as r:
        r.store.down = True
        for _ in range(3):
            answer = await r.ask()
            assert answer.status_code != 500, answer.text
        assert r.usage.records[-1].attempts == ["key-a:unavailable", "key-b:unavailable"]
        states = await r.health.states(["key-a", "key-b"])
        assert (states["key-a"].failures, states["key-b"].failures) == (0, 0)
        r.store.down = False
        assert (await r.ask()).status_code == 200, "AI is back the moment Postgres is"


async def test_a_store_outage_keeps_serving_the_last_good_key() -> None:
    async with rig() as r:
        assert (await r.ask()).status_code == 200
        r.resolver.forget_all()  # as a version bump does: the cache is empty
        r.store.down = True
        answer = await r.ask()
        assert answer.status_code == 200, answer.text
        assert r.usage.records[-1].attempts == ["key-a:ok"]
        assert _keys_seen(r.fake)[-1] == fingerprint(r.fake.key)


async def test_a_periodic_reload_keeps_the_credential_cache() -> None:
    """Only a version bump (a rotation) clears the cache; the timed reload doesn't, so a blip
    right after it finds the keys still in memory."""
    async with rig(refresh_seconds=0.05) as r:
        assert (await r.ask()).status_code == 200
        reveals = r.store.reveals
        await asyncio.sleep(0.1)  # past the refresh interval: the pool reloads
        r.store.down = True
        assert (await r.ask()).status_code == 200
        assert r.store.reveals == reveals, "served from the cache, no store read"
        await r.version.bump()
        r.store.down = False
        assert (await r.ask()).status_code == 200
        assert r.store.reveals > reveals, "a bump still re-opens every key"


async def test_a_store_outage_logs_one_error_a_minute_not_one_per_request(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every request on every key fails the same way during an outage; only the first in a
    minute is an error (and so a Sentry event), the rest are warnings."""
    now = [0.0]
    store = FakeStore({uuid.uuid4(): "x", uuid.uuid4(): "y"})
    store.down = True
    resolver = StoreCredentialResolver(store, _no_session, clock=lambda: now[0])  # type: ignore[arg-type]
    caplog.set_level(logging.WARNING, logger="pathcreators.gateway.providers.credentials")
    for _ in range(5):
        for credential_id in store.values:
            with pytest.raises(AdapterUnavailableError):
                await resolver.secret_for(credential_id)
    now[0] = 61
    with pytest.raises(AdapterUnavailableError):
        await resolver.secret_for(next(iter(store.values)))
    levels = [
        r.levelname.lower()
        for r in caplog.records
        if "gateway.credential_store_failed" in r.getMessage()
    ]
    assert levels == ["error"] + ["warning"] * 9 + ["error"]
