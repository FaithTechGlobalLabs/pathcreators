"""Upstreams as data, and the pool's routing rules (E06.S2.T3, GW-11 … GW-14, ADR-010)."""

from __future__ import annotations

import uuid
from typing import cast

import httpx2 as httpx
import pytest
from sqlalchemy import Table

from pathcreators.domain.upstreams import (
    UPSTREAM_TYPES,
    Capabilities,
    UnsupportedUpstreamTypeError,
    UpstreamSpec,
    UpstreamType,
    parse_upstream_type,
)
from pathcreators.domain.upstreams.models import Upstream
from pathcreators.domain.upstreams.spec import UpstreamSpecError
from pathcreators.gateway.providers.anthropic import AnthropicApiAdapter
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    StaticCredentialResolver,
)
from pathcreators.gateway.providers.bedrock import BedrockAdapter
from pathcreators.gateway.providers.health import MemoryHealthStore, cooldown_for
from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.gateway.providers.registry import UnbuiltAdapter, build_adapter, register_adapter
from pathcreators.gateway.providers.settings import GatewayProviderSettings
from pathcreators.gateway.providers.translation import OpenAICompatAdapter
from pathcreators.gateway.providers.vertex import VertexAdapter


def test_exactly_three_upstream_types() -> None:
    assert UPSTREAM_TYPES == ("anthropic_api", "cloud_claude", "other_provider")


@pytest.mark.parametrize("value", ["subscription", "Subscription", " claude_subscription "])
def test_subscription_is_not_an_upstream_type(value: str) -> None:
    """ADR-010: Claude subscription seats are removed. Not a type, not a config value."""
    with pytest.raises(UnsupportedUpstreamTypeError, match="ADR-010"):
        parse_upstream_type(value)
    with pytest.raises(UnsupportedUpstreamTypeError):
        UpstreamSpec(name="seat-1", type=value, base_url="https://x.test")  # type: ignore[arg-type]


def test_the_table_constraint_lists_only_the_three_types() -> None:
    table = cast(Table, Upstream.__table__)
    checks = [str(getattr(c, "sqltext", "")) for c in table.constraints]
    text = next(t for t in checks if t.startswith("type IN"))
    assert "subscription" not in text
    for t in UPSTREAM_TYPES:
        assert f"'{t}'" in text


def test_unknown_types_are_refused_too() -> None:
    with pytest.raises(UnsupportedUpstreamTypeError, match="unknown upstream type"):
        parse_upstream_type("bedrock_direct")


def test_adapters_register_only_for_upstream_types() -> None:
    with pytest.raises(TypeError):
        register_adapter("subscription", UnbuiltAdapter)  # type: ignore[arg-type]


async def test_build_adapter_per_type() -> None:
    async with httpx.AsyncClient() as client:
        ctx = AdapterContext(client=client, credentials=StaticCredentialResolver({}))
        spec = UpstreamSpec(name="ka", type=UpstreamType.ANTHROPIC_API, base_url="https://a.test")
        assert isinstance(build_adapter(spec, ctx), AnthropicApiAdapter)
        for provider, adapter_type in (("bedrock", BedrockAdapter), ("vertex", VertexAdapter)):
            cloud = UpstreamSpec(
                name="c1",
                type=UpstreamType.CLOUD_CLAUDE,
                base_url="https://c.test",
                settings={"provider": provider},
            )
            assert isinstance(build_adapter(cloud, ctx), adapter_type)
        other = UpstreamSpec(name="o1", type=UpstreamType.OTHER_PROVIDER, base_url="https://o.test")
        assert isinstance(build_adapter(other, ctx), OpenAICompatAdapter)
        unnamed = UpstreamSpec(name="c2", type=UpstreamType.CLOUD_CLAUDE, base_url="https://c.test")
        with pytest.raises(AdapterUnavailableError, match=r"settings\.provider"):
            await build_adapter(unnamed, ctx).send(None)  # type: ignore[arg-type]


def test_spec_validation() -> None:
    # Plain words for the admin, with the field they are about (#42).
    with pytest.raises(UpstreamSpecError, match="lower-case letters, digits") as named:
        UpstreamSpec(name="Bad Name", type=UpstreamType.ANTHROPIC_API, base_url="https://a.test")
    assert named.value.field == "name"
    assert "short lower-case id" not in str(named.value)
    with pytest.raises(UpstreamSpecError, match="https://") as address:
        UpstreamSpec(name="ab", type=UpstreamType.ANTHROPIC_API, base_url="ftp://a.test")
    assert address.value.field == "base_url"
    with pytest.raises(ValueError, match="tier"):
        UpstreamSpec(name="ab", type=UpstreamType.ANTHROPIC_API, base_url="https://a", tier=0)
    with pytest.raises(ValueError, match="unknown capability"):
        Capabilities.from_dict({"telepathy": True})


def test_models_offered_and_mapping() -> None:
    spec = UpstreamSpec(
        name="vx",
        type=UpstreamType.CLOUD_CLAUDE,
        base_url="https://v.test",
        credential_id=uuid.uuid4(),
        models=("claude-sonnet-*",),
        model_map={"claude-sonnet-4-5": "claude-sonnet-4-5@20250929", "*": "claude-default"},
    )
    assert spec.offers("claude-sonnet-4-5")
    assert not spec.offers("claude-opus-5")
    assert spec.served_model("claude-sonnet-4-5") == "claude-sonnet-4-5@20250929"
    assert spec.served_model("claude-sonnet-4") == "claude-default"


def test_model_policy() -> None:
    policy = RoutingPolicy(allowed_models=("claude-*",))
    assert policy.resolve_model("claude-sonnet-4-5").model == "claude-sonnet-4-5"
    assert policy.resolve_model("gpt-5").model is None
    assert policy.resolve_model("").model is None
    mapped = RoutingPolicy(allowed_models=("claude-sonnet-*",), default_model="claude-sonnet-4-5")
    decision = mapped.resolve_model("claude-opus-9")
    assert decision.model == "claude-sonnet-4-5"
    assert decision.mapped_from == "claude-opus-9"


def test_policy_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_GATEWAY_ALLOWED_MODELS", "claude-sonnet-*, claude-haiku-*")
    monkeypatch.setenv("PATHCREATORS_GATEWAY_DEFAULT_MODEL", "claude-sonnet-4-5")
    policy = GatewayProviderSettings().policy()
    assert policy.allowed_models == ("claude-sonnet-*", "claude-haiku-*")
    assert policy.default_model == "claude-sonnet-4-5"


async def test_circuit_breaker_backs_off_and_closes_on_success() -> None:
    now = [1000.0]
    store = MemoryHealthStore(clock=lambda: now[0])
    await store.record_failure("a", "http 529", 30)
    state = (await store.states(["a"]))["a"]
    assert state.open_until == 1030
    assert not state.healthy(now[0])
    await store.record_failure("a", "http 529", 30)
    assert (await store.states(["a"]))["a"].open_until == 1060
    assert cooldown_for(10, 30) == 240  # capped at 8x
    now[0] = 2000
    cooled = (await store.states(["a"]))["a"]
    assert cooled.half_open(now[0])  # cooled down, but not yet proven
    assert not cooled.healthy(now[0])
    assert await store.try_probe("a", 30)  # one probe...
    assert not await store.try_probe("a", 30)  # ...per cooldown
    await store.record_success("a")
    state = (await store.states(["a"]))["a"]
    assert state.failures == 0
    assert state.served == 1
    assert await store.next_index("t") == 0
    assert await store.next_index("t") == 1


async def test_credential_cache_expires_forgets_and_purges() -> None:
    from collections.abc import AsyncIterator
    from contextlib import asynccontextmanager

    from pydantic import SecretStr

    from pathcreators.gateway.providers.credentials import StoreCredentialResolver

    reads: list[uuid.UUID] = []

    class Store:
        async def reveal(self, db: object, credential_id: uuid.UUID) -> SecretStr:
            reads.append(credential_id)
            return SecretStr(f"value-{len(reads)}")

    @asynccontextmanager
    async def session() -> AsyncIterator[object]:
        yield object()

    now = [0.0]
    resolver = StoreCredentialResolver(
        Store(),  # type: ignore[arg-type]
        session,  # type: ignore[arg-type]
        ttl_seconds=60,
        clock=lambda: now[0],
    )
    a, b = uuid.uuid4(), uuid.uuid4()
    assert await resolver.secret_for(a) == "value-1"
    assert await resolver.secret_for(a) == "value-1"  # cached
    resolver.forget(a)  # the upstream refused it
    assert await resolver.secret_for(a) == "value-2"
    now[0] = 61
    assert await resolver.secret_for(b) == "value-3"
    assert a not in resolver._cache  # expired entries are purged, not kept for ever
