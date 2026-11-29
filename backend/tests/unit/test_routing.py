"""Routing policy, pool ordering, version watch, cloud adapters' pure parts, pricing (E06.S7)."""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from decimal import Decimal
from typing import Any

import httpx2 as httpx
import pytest

from pathcreators.domain.pricing.prices import (
    DEFAULT_PRICE_BOOK,
    ModelPrice,
    PriceBook,
    canonical_model,
)
from pathcreators.domain.upstreams.spec import Capabilities, UpstreamSpec, UpstreamType
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    StaticCredentialResolver,
    UpstreamRequest,
    UpstreamStreamError,
    probe_model,
)
from pathcreators.gateway.providers.bedrock import (
    BedrockCredential,
    bedrock_body,
    bedrock_error,
    decode_stream,
)
from pathcreators.gateway.providers.cloud import betas_for
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import Clearance, RoutingPolicy
from pathcreators.gateway.providers.pool import Pool
from pathcreators.gateway.providers.routing import MemoryRoutingVersion, VersionWatch
from pathcreators.gateway.providers.vertex import vertex_error


def spec(name: str, kind: UpstreamType = UpstreamType.ANTHROPIC_API, **kw: Any) -> UpstreamSpec:
    return UpstreamSpec(name=name, type=kind, base_url=f"https://{name}.test", **kw)


OSS = spec(
    "oss-1",
    UpstreamType.OTHER_PROVIDER,
    capabilities=Capabilities(context_tokens=128_000),
    settings={"provider": "openai"},
)


def test_capability_levels() -> None:
    assert Capabilities().level() == "claude_code"
    assert Capabilities(tool_use=False).level() == "chat"
    assert Capabilities(context_tokens=32_000).level() == "chat"
    assert Capabilities(streaming=False).level() == "unsuitable"


def test_default_policy_keeps_other_providers_out() -> None:
    policy = RoutingPolicy()
    assert policy.admits(spec("kk"))
    assert policy.admits(spec("cc", UpstreamType.CLOUD_CLAUDE))
    assert "not allowed" in (policy.refusal(OSS) or "")


def test_other_providers_need_type_clearance_and_capability() -> None:
    allowed = frozenset(UpstreamType)
    assert "capability test" in (RoutingPolicy(allowed_types=allowed).refusal(OSS) or "")
    tested = Clearance(OSS.fingerprint(), frozenset({"oss-model"}))
    cleared = RoutingPolicy(allowed_types=allowed, cleared_providers={"oss-1": tested})
    assert cleared.admits(OSS)
    # Clearance is per model: only the model the test served.
    mapped = replace(OSS, model_map={"claude-a": "oss-model", "claude-b": "other-model"})
    still = RoutingPolicy(
        allowed_types=allowed,
        cleared_providers={"oss-1": Clearance(mapped.fingerprint(), frozenset({"oss-model"}))},
    )
    assert still.admits(mapped, "claude-a")
    assert "did not cover the model other-model" in (still.refusal(mapped, "claude-b") or "")
    # Stale: the upstream changed after the test, so the clearance no longer applies.
    changed = replace(OSS, base_url="https://elsewhere.test/v1")
    assert "current configuration" in (cleared.refusal(changed) or "")
    weak = spec("oss-2", UpstreamType.OTHER_PROVIDER, capabilities=Capabilities(tool_use=False))
    assert "can't run Claude Code" in (
        RoutingPolicy(
            allowed_types=allowed,
            cleared_providers={"oss-2": Clearance(weak.fingerprint(), frozenset({"m"}))},
        ).refusal(weak)
        or ""
    )


def test_tiers_from_policy_or_from_the_upstreams() -> None:
    a, b, c = spec("aa", tier=2), spec("bb", tier=1), spec("cc", UpstreamType.CLOUD_CLAUDE, tier=1)
    assert [[s.name for s in g] for g in RoutingPolicy().tier_groups([a, b, c])] == [
        ["bb", "cc"],
        ["aa"],
    ]
    policy = RoutingPolicy(tiers=(("aa",), ("cc", "ghost")))
    assert [[s.name for s in g] for g in policy.tier_groups([a, b, c])] == [["aa"], ["cc"]]
    assert "not in this event's routing tiers" in (policy.refusal(b) or "")


def test_fingerprint_changes_with_what_the_test_covered() -> None:
    base = spec("xx", model_map={"*": "m1"})
    assert (
        base.fingerprint() == spec("xx", model_map={"*": "m1"}, tier=4, enabled=False).fingerprint()
    )
    assert base.fingerprint() != spec("xx", model_map={"*": "m2"}).fingerprint()
    other = spec("xx", model_map={"*": "m1"}, settings={"aa": "bb"})
    assert base.fingerprint() != other.fingerprint()


async def test_pool_orders_by_policy_and_gates_on_context() -> None:
    async with httpx.AsyncClient() as client:
        ctx = AdapterContext(client=client, credentials=StaticCredentialResolver({}))
        small = spec("small", capabilities=Capabilities(context_tokens=10))
        pool = Pool([spec("aa"), spec("bb"), small], ctx, MemoryHealthStore())
        request = UpstreamRequest(
            path="/v1/messages", raw=b"x" * 400, body={"model": "claude-x"}, headers={}
        )
        groups = pool.candidates(request, RoutingPolicy(tiers=(("small", "bb"), ("aa",))))
        assert [[s.name for s in g] for g in groups] == [["bb"], ["aa"]]  # small: context too small


async def test_weighted_round_robin() -> None:
    async with httpx.AsyncClient() as client:
        ctx = AdapterContext(client=client, credentials=StaticCredentialResolver({}))
        pool = Pool([spec("aa", limits={"weight": 3}), spec("bb")], ctx, MemoryHealthStore())
        request = UpstreamRequest(path="/v1/messages", raw=b"{}", body={}, headers={})
        firsts = [(await pool._ordered(request))[0].name for _ in range(8)]
        assert firsts.count("aa") == 6


async def test_version_watch() -> None:
    now = [0.0]
    version = MemoryRoutingVersion()
    watch = VersionWatch(version, refresh_seconds=30, check_seconds=1, clock=lambda: now[0])
    assert await watch.stale()  # never loaded
    await watch.loaded()
    assert not await watch.stale()
    await version.bump()
    assert not await watch.stale()  # checked at most once a second
    now[0] = 1.5
    assert await watch.stale()
    await watch.loaded()
    now[0] = 40
    assert await watch.stale()  # too old, version or not
    no_redis = VersionWatch(None, refresh_seconds=30, clock=lambda: now[0])
    await no_redis.loaded()
    now[0] = 69
    assert not await no_redis.stale()
    now[0] = 71
    assert await no_redis.stale()


def test_canonical_cloud_model_ids_and_prices() -> None:
    assert (
        canonical_model("us.anthropic.claude-sonnet-4-5-20250929-v1:0")
        == "claude-sonnet-4-5-20250929"
    )
    assert (
        canonical_model("anthropic.claude-haiku-4-5-20251001-v1:0") == "claude-haiku-4-5-20251001"
    )
    assert canonical_model("claude-opus-4-6@20260101") == "claude-opus-4-6-20260101"
    assert canonical_model("llama-3.3-70b") == "llama-3.3-70b"
    assert (
        DEFAULT_PRICE_BOOK.price_for("claude-sonnet-4-5@20250929", "vertex-1").model
        == "claude-sonnet-4-5*"
    )
    surcharge = ModelPrice(
        model="claude-sonnet-4-5*",
        upstream="bedrock-*",
        input=Decimal("3.3"),
        output=Decimal("16.5"),
        cache_write=Decimal("4.125"),
        cache_read=Decimal("0.33"),
        ref="bedrock-regional",
    )
    book = PriceBook([*DEFAULT_PRICE_BOOK.prices, surcharge])
    model = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    assert book.price_for(model, "bedrock-1").ref == "bedrock-regional"  # per-upstream row wins
    assert book.price_for(model, "vertex-1").ref == "default"


def test_bedrock_credentials_and_body() -> None:
    assert BedrockCredential.parse(json.dumps({"api_key": "kk"}), "bb").api_key == "kk"
    cred = BedrockCredential.parse(
        json.dumps({"access_key_id": "A", "secret_access_key": "S"}), "bb"
    )
    assert (cred.access_key_id, cred.session_token) == ("A", None)
    assert "redacted" in repr(cred)
    for bad in ("not json", "{}", json.dumps({"access_key_id": "A"})):
        with pytest.raises(AdapterUnavailableError):
            BedrockCredential.parse(bad, "bb")
    body = bedrock_body({"model": "m", "stream": True, "max_tokens": 5, "messages": []}, ["b1"])
    assert body == {
        "max_tokens": 5,
        "messages": [],
        "anthropic_version": "bedrock-2023-05-31",
        "anthropic_beta": ["b1"],
    }


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (429, "ThrottlingException:http://x", (429, "rate_limit_error")),
        (403, "UnrecognizedClientException", (403, "authentication_error")),
        (404, "ResourceNotFoundException", (404, "not_found_error")),
        (408, "ModelTimeoutException", (504, "overloaded_error")),
        (503, "ServiceUnavailableException", (529, "overloaded_error")),
        (418, "", (418, "invalid_request_error")),
    ],
)
def test_bedrock_errors_map_to_statuses_the_pool_understands(
    status: int, kind: str, expected: tuple[int, str]
) -> None:
    mapped, body = bedrock_error(status, kind, b'{"message": "m"}')
    assert (mapped, body["error"]["type"]) == expected


def test_vertex_errors() -> None:
    status, body = vertex_error(429, b'{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}')
    assert (status, json.loads(body)["error"]["type"]) == (429, "rate_limit_error")
    status, body = vertex_error(403, b'[{"error": {"status": "PERMISSION_DENIED"}}]')
    assert json.loads(body)["error"]["type"] == "authentication_error"
    own = b'{"type": "error", "error": {"type": "invalid_request_error", "message": "m"}}'
    assert vertex_error(400, own) == (400, own)  # the model's own error passes


def test_betas_forwarding_modes() -> None:
    headers = {"anthropic-beta": "a, b,c"}
    assert betas_for(spec("xx", settings={"forward_betas": "all"}), headers) == ["a", "b", "c"]
    safe = {"anthropic-beta": "claude-code-20250219,interleaved-thinking-2025-05-14"}
    assert betas_for(spec("xx"), safe) == ["interleaved-thinking-2025-05-14"]  # default: safe
    assert betas_for(spec("xx", settings={"forward_betas": "none"}), headers) == []
    assert betas_for(spec("xx", settings={"forward_betas": "b,z"}), headers) == ["b"]


def test_probe_model() -> None:
    assert probe_model(spec("xx")) == "claude-haiku-4-5"
    assert probe_model(spec("xx", models=("claude-*", "claude-sonnet-4-5"))) == "claude-sonnet-4-5"
    assert probe_model(spec("xx", model_map={"*": "served"})) == "served"
    assert probe_model(spec("xx", settings={"probe_model": "p"})) == "p"


def _frame(headers: dict[str, str], payload: bytes, corrupt: bool = False) -> bytes:
    encoded = b""
    for name, value in headers.items():
        n, v = name.encode(), value.encode()
        encoded += len(n).to_bytes(1, "big") + n + b"\x07" + len(v).to_bytes(2, "big") + v
    total = 12 + len(encoded) + len(payload) + 4
    prelude = total.to_bytes(4, "big") + len(encoded).to_bytes(4, "big")
    message = prelude + binascii.crc32(prelude).to_bytes(4, "big") + encoded + payload
    crc = binascii.crc32(message) ^ (1 if corrupt else 0)
    return message + crc.to_bytes(4, "big")


def _chunk(event: dict[str, Any], corrupt: bool = False) -> bytes:
    payload = json.dumps({"bytes": base64.b64encode(json.dumps(event).encode()).decode()}).encode()
    headers = {":event-type": "chunk", ":message-type": "event"}
    return _frame(headers, payload, corrupt)


async def _gen(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def test_bedrock_event_stream_decoding() -> None:
    stop = {"type": "message_stop", "amazon-bedrock-invocationMetrics": {"inputTokenCount": 1}}
    data = _chunk({"type": "message_start", "message": {}}) + _chunk(stop)
    out = b"".join([c async for c in decode_stream(_gen(data[:7], data[7:30], data[30:]))])
    assert out.startswith(b"event: message_start\n")
    assert b"amazon-bedrock" not in out
    assert out.endswith(b'data: {"type":"message_stop"}\n\n')
    with pytest.raises(UpstreamStreamError, match="before message_stop"):
        [c async for c in decode_stream(_gen(_chunk({"type": "ping"})))]
    exception = _frame(
        {":message-type": "exception", ":exception-type": "throttlingException"}, b"{}"
    )
    with pytest.raises(UpstreamStreamError, match="throttlingException"):
        [c async for c in decode_stream(_gen(exception))]
    with pytest.raises(UpstreamStreamError, match="frame"):
        [c async for c in decode_stream(_gen(_chunk({"type": "ping"}, corrupt=True)))]


# --- Review fixes ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    ["a/../b", "claude/x", "claude x", "claude\n", "claude\x00", "..", "x" * 200, ""],
)
def test_model_ids_are_strict(bad: str) -> None:
    from pathcreators.domain.upstreams.spec import valid_model_id

    assert not valid_model_id(bad)
    assert not RoutingPolicy(allowed_models=("*",)).allows(bad)  # no pattern admits it
    with pytest.raises(ValueError, match="model"):
        spec("xx", model_map={"*": bad})


def test_good_model_ids_pass() -> None:
    from pathcreators.domain.upstreams.spec import valid_model_id

    for good in (
        "claude-sonnet-4-5",
        "claude-sonnet-4-5@20250929",
        "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
        "claude-opus-5-5[1m]",
    ):
        assert valid_model_id(good)


def test_prices_follow_the_canonical_served_model_and_unknown_ids_pay_the_most() -> None:
    book = DEFAULT_PRICE_BOOK
    dearest = book.most_expensive()
    assert book.price_for("claude-haiku-4-5/../claude-opus", "any") == dearest
    assert book.price_for("claude-haiku-4-5\n", "any") == dearest
    assert (
        book.price_for("anthropic.claude-haiku-4-5-20251001-v1:0", "b").model == "claude-haiku-4-5*"
    )
    assert dearest.output >= max(p.output for p in book.prices)


async def test_metering_without_a_served_model_charges_the_most() -> None:
    from pathcreators.domain.pricing.service import StaticPriceSource
    from pathcreators.gateway.metering.sink import MeteringSink
    from pathcreators.gateway.proxy.usage import UsageRecord

    class Quiet:
        async def record(self, usage: UsageRecord) -> None:
            return None

    sink = MeteringSink(prices=StaticPriceSource(), downstream=Quiet())
    cheap = UsageRecord(route="/v1/messages", started_at=1.8e9, input_tokens=1000)
    cheap.requested_model, cheap.served_model = "claude-haiku-4-5", "claude-haiku-4-5"
    blank = UsageRecord(route="/v1/messages", started_at=1.8e9, input_tokens=1000)
    blank.requested_model = "claude-haiku-4-5"  # requested, but nothing says what was served
    await sink.record(cheap)
    await sink.record(blank)
    assert blank.cost_micros > cheap.cost_micros


def test_cloud_settings_are_strict() -> None:
    from pathcreators.domain.upstreams.service import validate_adapter_settings

    def cloud(provider: str, base: str = "https://c.test", **settings: str) -> UpstreamSpec:
        return UpstreamSpec(
            name="cc",
            type=UpstreamType.CLOUD_CLAUDE,
            base_url=base,
            settings={"provider": provider, **settings},
        )

    validate_adapter_settings(cloud("bedrock", region="us-east-1"))
    validate_adapter_settings(cloud("vertex", region="us-east5", project="pc-test-1"))
    validate_adapter_settings(cloud("vertex", region="global", project="pc-test-1"))
    for bad in (
        cloud("bedrock", region="us-east-1/../x"),
        cloud(
            "bedrock", base="https://bedrock-runtime.eu-west-1.amazonaws.com", region="us-east-1"
        ),
        cloud("vertex", region="us-east5", project="../other"),
        cloud("vertex", region="us east5", project="pc-test-1"),
    ):
        with pytest.raises(ValueError, match=r"settings|base_url"):
            validate_adapter_settings(bad)


def test_anthropic_hosts_are_allowlisted() -> None:
    from pathcreators.gateway.providers.settings import anthropic_host_problem

    hosts = frozenset({"api.anthropic.com"})
    assert anthropic_host_problem("https://api.anthropic.com", hosts, local=False) is None
    assert "other_provider" in (
        anthropic_host_problem("https://llm.example.org", hosts, local=False) or ""
    )
    assert "https" in (anthropic_host_problem("http://api.anthropic.com", hosts, local=False) or "")
    assert anthropic_host_problem("http://127.0.0.1:9", hosts, local=True) is None
    assert anthropic_host_problem("http://key-a.test", hosts, local=True) is None
    assert anthropic_host_problem("http://key-a.test", hosts, local=False) is not None


def test_vertex_refuses_anything_but_a_service_account_key() -> None:
    from pathcreators.gateway.providers.vertex import VertexTokens

    for value in (
        json.dumps({"type": "authorized_user", "refresh_token": "r", "client_id": "c"}),
        json.dumps({"access_token": "ya29.x"}),
        "ya29.a-bare-token",
    ):
        with pytest.raises(AdapterUnavailableError, match="service-account"):
            VertexTokens("vx", value)


def test_bedrock_model_access_denied_is_model_level() -> None:
    status, body = bedrock_error(
        403,
        "AccessDeniedException",
        b'{"message": "You don\'t have access to the model with the specified model ID."}',
    )
    assert (status, body["error"]["type"]) == (404, "not_found_error")
    status, _ = bedrock_error(403, "AccessDeniedException", b'{"message": "Not authorized."}')
    assert status == 403


async def test_round_robin_spreads_a_tripped_members_share_evenly() -> None:
    async with httpx.AsyncClient() as client:
        ctx = AdapterContext(client=client, credentials=StaticCredentialResolver({}))
        health = MemoryHealthStore()
        pool = Pool([spec("aa"), spec("bb"), spec("cc")], ctx, health)
        await health.record_failure("aa", "http 500", 30)
        request = UpstreamRequest(path="/v1/messages", raw=b"{}", body={}, headers={})
        firsts = [(await pool._ordered(request))[0].name for _ in range(10)]
        assert firsts.count("bb") == firsts.count("cc") == 5


def test_estimate_counts_images_at_a_fixed_cost() -> None:
    from pathcreators.gateway.providers.base import IMAGE_TOKENS, estimate_tokens

    image = {"type": "image", "source": {"type": "base64", "data": "A" * 1_000_000}}
    body = {"messages": [{"role": "user", "content": [image, {"type": "text", "text": "hi"}]}]}
    raw = json.dumps(body).encode()
    request = UpstreamRequest(path="/v1/messages", raw=raw, body=body, headers={})
    assert estimate_tokens(request) < IMAGE_TOKENS + 100
