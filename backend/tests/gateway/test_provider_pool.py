"""The provider pool end to end, in process (E06.S7 T2-T5, GW-12 … GW-15).

Every upstream type behind the real gateway app: cloud Claude on Bedrock (SigV4 checked by the
fake) and Vertex (google-auth token minted by the fake's token endpoint), an OpenAI-compatible
provider through translation, the Anthropic key pool. Then fault injection: each kind of
failure on the primary, before the first byte, fails over invisibly; after it, the stream
ends with a retryable error and the next request lands on the fallback.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from pathcreators.domain.pricing.prices import DEFAULT_PRICE_BOOK
from pathcreators.gateway.providers.prober import probe_once
from tests.gateway.conftest import events, msg_body, tool_input
from tests.gateway.routing_support import BEDROCK_MODEL, OSS_MODEL, VERTEX_MODEL, fleet

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _write_prompt(path: str = "/tmp/x.txt") -> dict[str, Any]:  # noqa: S108 - a path in a prompt
    return msg_body(f"MOCK:WRITE path={path} content=hi")


@pytest.mark.parametrize(
    ("upstream", "served"),
    [("bedrock-1", BEDROCK_MODEL), ("vertex-1", VERTEX_MODEL), ("oss-1", OSS_MODEL)],
)
async def test_each_upstream_type_streams_a_tool_call(upstream: str, served: str) -> None:
    async with fleet((upstream,)) as f:
        r = await f.post(_write_prompt())
        assert r.status_code == 200, r.text
        evs = events(r.content)
        names = [n for n, _ in evs]
        assert names[0] == "message_start"
        assert names[-1] == "message_stop"
        assert tool_input(evs) == {"file_path": "/tmp/x.txt", "content": "hi\n"}  # noqa: S108
        record = f.usage.records[-1]
        assert (record.upstream, record.served_model, record.outcome) == (upstream, served, "ok")
        assert record.output_tokens > 0
        # The builder never sees cloud specifics: no Bedrock metrics in the events.
        assert b"amazon-bedrock" not in r.content


@pytest.mark.parametrize("upstream", ["bedrock-1", "vertex-1", "oss-1"])
async def test_each_upstream_type_answers_without_streaming(upstream: str) -> None:
    async with fleet((upstream,)) as f:
        r = await f.post(msg_body("hello there", stream=False, tools=False))
        assert r.status_code == 200, r.text
        message = r.json()
        assert message["type"] == "message"
        assert message["content"][0]["type"] == "text"
        assert f.usage.records[-1].input_tokens > 0


@pytest.mark.parametrize("upstream", ["key-a", "bedrock-1", "vertex-1", "oss-1"])
async def test_count_tokens_works_on_every_type(upstream: str) -> None:
    async with fleet((upstream,)) as f:
        r = await f.post(msg_body("count me", stream=False), "/v1/messages/count_tokens")
        assert r.status_code == 200, r.text
        assert r.json()["input_tokens"] > 0


async def test_bedrock_wire_format_and_signature() -> None:
    async with fleet(("bedrock-1",)) as f:
        betas = "claude-code-20250219,fine-grained-tool-streaming-2025-05-14"
        headers = {**f.auth(), "anthropic-beta": betas}
        r = await f.client.post("/v1/messages", json=_write_prompt(), headers=headers)
        assert r.status_code == 200
        seen = f.bedrock.state.last
        assert seen["signed"] is True  # SigV4 recomputed by the fake with the same secret
        assert seen["action"] == "invoke-with-response-stream"
        assert seen["model"] == BEDROCK_MODEL
        assert "%3A" in seen["raw_path"]  # the model id is URL-encoded in the path
        assert "model" not in seen["body_keys"]
        assert "stream" not in seen["body_keys"]
        # Only the documented cloud betas pass by default (confirm at go-live).
        assert seen["anthropic_beta"] == ["fine-grained-tool-streaming-2025-05-14"]
        assert json.loads(f.bedrock.state.bodies[-1])["anthropic_version"] == "bedrock-2023-05-31"


async def test_bedrock_api_key_credential_uses_a_bearer_token() -> None:
    async with fleet(("bedrock-1",)) as f:
        f.bedrock.api_key = "bedrock-api-key-" + "x" * 8
        cred_id = f.specs["bedrock-1"].credential_id
        assert cred_id is not None
        resolver = f.app.state.proxy.upstreams._ctx.credentials
        resolver._secrets[cred_id] = json.dumps({"api_key": f.bedrock.api_key})
        r = await f.post(_write_prompt())
        assert r.status_code == 200, r.text
        assert f.bedrock.state.last["signed"] is True


async def test_vertex_mints_a_token_once_and_uses_the_vertex_shape() -> None:
    async with fleet(("vertex-1",)) as f:
        for _ in range(2):
            assert (await f.post(_write_prompt())).status_code == 200
        assert f.vertex.grants == 1  # google-auth caches the token until it expires
        seen = f.vertex.state.last
        assert seen["authorized"] is True
        assert (seen["model"], seen["action"]) == (VERTEX_MODEL, "streamRawPredict")
        assert (seen["project"], seen["region"]) == ("pc-test", "us-east5")
        assert "model" not in seen["body_keys"]
        assert "anthropic_version" in seen["body_keys"]


async def test_translation_clamps_max_tokens_and_maps_usage() -> None:
    async with fleet(("oss-1",)) as f:
        body = {**_write_prompt(), "max_tokens": 64000}
        assert (await f.post(body)).status_code == 200
        assert f.oss.last["max_tokens"] == 8192  # capabilities.max_output_tokens
        assert f.oss.last["tools"] == ["Write"]
        record = f.usage.records[-1]
        # prompt_tokens 120 with 20 cached → 100 input + 20 cache read, like Claude's fields.
        assert (record.input_tokens, record.cache_read_input_tokens) == (100, 20)
        assert record.output_tokens == 15


async def test_cloud_usage_is_priced_as_its_claude_model() -> None:
    """T5: a Bedrock or Vertex model id maps to the Claude price row, not the fallback."""
    for served in (BEDROCK_MODEL, VERTEX_MODEL):
        price = DEFAULT_PRICE_BOOK.price_for(served, "bedrock-1")
        assert price.model == "claude-sonnet-4-5*"
    assert DEFAULT_PRICE_BOOK.is_fallback(DEFAULT_PRICE_BOOK.price_for(OSS_MODEL, "oss-1"))


# --- Fault injection -------------------------------------------------------------------------


FAULTS = {
    "key-a": ("anthropic", ["error500", "error429", "overloaded", "bad_key"]),
    "bedrock-1": ("bedrock", ["throttle", "error500", "unavailable", "denied"]),
    "vertex-1": ("vertex", ["exhausted", "unavailable", "denied"]),
    "oss-1": ("oss", ["error429", "error500"]),
}
CASES = [(name, mode) for name, (_, modes) in FAULTS.items() for mode in modes]


def _set_mode(f: Any, name: str, mode: str) -> None:
    kind = FAULTS[name][0]
    if kind == "anthropic":
        f.anthropic[name].mode = mode
    elif kind == "bedrock":
        f.bedrock.mode = mode
    elif kind == "vertex":
        f.vertex.mode = mode
    else:
        f.oss.mode = mode


@pytest.mark.parametrize(("primary", "mode"), CASES)
async def test_a_failing_primary_of_any_type_fails_over_invisibly(primary: str, mode: str) -> None:
    fallback = "key-b"
    async with fleet((primary,), (fallback,)) as f:
        _set_mode(f, primary, mode)
        r = await f.post(_write_prompt())
        assert r.status_code == 200, r.text
        assert [n for n, _ in events(r.content)][-1] == "message_stop"
        record = f.usage.records[-1]
        assert record.upstream == fallback
        assert record.attempts[0].startswith(f"{primary}:")
        # The circuit opened: the next request skips the primary without trying it.
        await f.post(_write_prompt())
        assert f.usage.records[-1].attempts == [f"{fallback}:ok"]


@pytest.mark.parametrize("primary", ["bedrock-1", "oss-1", "key-a"])
async def test_a_stream_cut_after_the_first_byte_ends_cleanly_and_the_next_request_fails_over(
    primary: str,
) -> None:
    modes = {
        "bedrock-1": "exception_mid_stream",
        "oss-1": "end_without_done",
        "key-a": "end_without_stop",
    }
    async with fleet((primary,), ("key-b",)) as f:
        _set_mode(f, primary, modes[primary])
        if primary == "key-a":
            f.anthropic["key-a"].mode = "end_without_stop"
        r = await f.post(_write_prompt())
        evs = events(r.content)
        assert evs[-1][0] == "error"
        assert evs[-1][1]["error"]["type"] == "overloaded_error"  # Claude Code retries this
        assert f.usage.records[-1].outcome == "truncated"
        r = await f.post(_write_prompt())
        assert [n for n, _ in events(r.content)][-1] == "message_stop"
        assert f.usage.records[-1].upstream == "key-b"


async def test_broken_translated_streams_are_never_passed_on_as_complete() -> None:
    async with fleet(("oss-1",), ("key-b",)) as f:
        for mode in ("bad_json", "interleaved"):
            f.oss.mode = mode
            f.health._states.clear()
            r = await f.post(_write_prompt())
            evs = events(r.content)
            assert "message_stop" not in [n for n, _ in evs], mode


async def test_disabling_the_primary_mid_session_moves_the_next_answer_to_the_fallback() -> None:
    """The demo, in process: requests 1-2 on the primary; the admin disables it; request 3 is
    answered by the fallback, with nothing for the builder to notice."""
    async with fleet(("key-a",), ("bedrock-1",)) as f:
        for _ in range(2):
            assert (await f.post(_write_prompt())).status_code == 200
        await f.disable("key-a")
        r = await f.post(_write_prompt())
        assert r.status_code == 200
        assert [n for n, _ in events(r.content)][-1] == "message_stop"
        assert f.served() == ["key-a", "key-a", "bedrock-1"]
        assert f.usage.records[-1].attempts == ["bedrock-1:ok"]  # the primary isn't even tried


async def test_load_spreads_across_a_tier_and_skips_unhealthy_members() -> None:
    async with fleet(("key-a", "key-b"), ("bedrock-1",)) as f:
        for _ in range(4):
            await f.post(_write_prompt())
        assert sorted(f.served()) == ["key-a", "key-a", "key-b", "key-b"]
        f.anthropic["key-a"].mode = "error500"
        for _ in range(4):
            await f.post(_write_prompt())
        later = f.served()[4:]
        assert set(later) == {"key-b"}  # key-a tripped; the tier's healthy member takes it all
        assert "bedrock-1" not in later  # no need for the next tier


async def test_weights_spread_load_unevenly() -> None:
    async with fleet() as f:
        from dataclasses import replace

        heavy = replace(f.specs["key-a"], limits={"weight": 3})
        f.specs["key-a"] = heavy
        await f.use(("key-a", "key-b"))
        for _ in range(8):
            await f.post(_write_prompt())
        assert f.served().count("key-a") == 6


async def test_policy_tiers_and_types_decide_who_serves() -> None:
    async with fleet(("key-a",), ("oss-1",)) as f:
        from pathcreators.domain.upstreams.spec import UpstreamType

        # Other providers not allowed for the event: the oss tier is skipped entirely.
        f.anthropic["key-a"].mode = "error500"
        policy = f.policies.policy
        f.policies.policy = type(policy)(
            tiers=policy.tiers,
            allowed_types=frozenset({UpstreamType.ANTHROPIC_API}),
            cleared_providers=policy.cleared_providers,
        )
        r = await f.post(_write_prompt())
        assert r.status_code == 429  # capacity busy: nothing else may serve this event
        assert f.oss.requests == []


async def test_uncleared_other_provider_never_serves() -> None:
    async with fleet(("oss-1",)) as f:
        policy = f.policies.policy
        f.policies.policy = type(policy)(
            tiers=policy.tiers, allowed_types=policy.allowed_types, cleared_providers={}
        )
        r = await f.post(_write_prompt())
        assert r.status_code == 429
        assert f.oss.requests == []


async def test_the_prober_closes_recovered_circuits_and_trips_dead_upstreams() -> None:
    async with fleet(("key-a",), ("bedrock-1",), ("vertex-1",), ("oss-1",)) as f:
        pool = await f.app.state.proxy.upstreams.pool()
        assert await probe_once(pool, 30) == {
            "key-a": "ok",
            "bedrock-1": "ok",
            "vertex-1": "ok",
            "oss-1": "ok",
        }
        f.bedrock.mode = "unavailable"
        f.health._probes.clear()
        results = await probe_once(pool, 30)
        assert results["bedrock-1"].startswith("failed")
        state = (await f.health.states(["bedrock-1"]))["bedrock-1"]
        assert state.failures == 1
        # Recovered and cooled down: the probe closes the circuit without builder traffic.
        f.bedrock.mode = "ok"
        f.health._states["bedrock-1"] = type(state)(failures=1, open_until=0.0)
        f.health._probes.clear()
        assert (await probe_once(pool, 30))["bedrock-1"] == "ok"
        assert (await f.health.states(["bedrock-1"]))["bedrock-1"].closed()


async def test_no_cloud_or_provider_secret_reaches_the_builder_or_the_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async with fleet(("bedrock-1",), ("vertex-1",), ("oss-1",)) as f:
        r = await f.post(_write_prompt())
        body = r.text
        for secret in f.secrets_seen:
            assert secret not in body
            for part in json.loads(secret).values() if secret.startswith("{") else [secret]:
                if isinstance(part, str) and len(part) > 12:
                    assert part not in body
                    assert part not in capsys.readouterr().out


# --- Review fixes ----------------------------------------------------------------------------


async def test_a_bedrock_exception_in_the_first_frame_fails_over() -> None:
    """The first frame is an exception (throttling): nothing reached the builder yet, so the
    request moves to the fallback instead of ending in a 500."""
    async with fleet(("bedrock-1",), ("key-b",)) as f:
        f.bedrock.mode = "exception_first"
        r = await f.post(_write_prompt())
        assert r.status_code == 200, r.text
        assert [n for n, _ in events(r.content)][-1] == "message_stop"
        record = f.usage.records[-1]
        assert record.upstream == "key-b"
        assert record.attempts == ["bedrock-1:invalid_response", "key-b:ok"]
        assert (await f.health.states(["bedrock-1"]))["bedrock-1"].failures == 1


@pytest.mark.parametrize(
    "model",
    [
        "claude-sonnet-4-5/../../locations/x/publishers/evil/models/y",
        "claude-sonnet-4-5:streamRawPredict?alt=x",
        "claude sonnet",
        "claude-sonnet-4-5\n",
        "claude-..-x",
    ],
)
async def test_a_model_id_that_could_walk_a_url_is_refused_before_any_upstream(model: str) -> None:
    async with fleet(("vertex-1",)) as f:
        r = await f.post({**_write_prompt(), "model": model})
        assert r.status_code == 400
        assert r.json()["error"]["pathcreators_code"] == "invalid_model"
        assert f.vertex.state.requests == []
        assert f.usage.records[-1].outcome == "refused:invalid_model"


async def test_vertex_quotes_the_model_in_the_url() -> None:
    async with fleet(("vertex-1",)) as f:
        assert (await f.post(_write_prompt())).status_code == 200
        assert f.vertex.state.last["model"] == VERTEX_MODEL  # the @ stays as is


async def test_images_are_counted_at_a_fixed_cost_and_oversized_requests_get_a_clear_400() -> None:
    from dataclasses import replace

    from pathcreators.domain.upstreams.spec import Capabilities

    async with fleet() as f:
        small = replace(f.specs["key-a"], capabilities=Capabilities(context_tokens=20_000))
        f.specs["key-a"] = small
        await f.use(("key-a",))
        image = {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": "A" * 400_000},
        }
        body = _write_prompt()
        body["messages"][0]["content"].append(image)  # 400 KB of base64: ~1,600 tokens
        assert (await f.post(body)).status_code == 200
        long_text = {"type": "text", "text": "word " * 40_000}  # ~50,000 tokens
        body["messages"][0]["content"].append(long_text)
        r = await f.post(body)
        assert r.status_code == 400
        assert r.json()["error"]["pathcreators_code"] == "too_large_for_models"
        assert r.headers["x-should-retry"] == "false"


async def test_translated_usage_is_estimated_when_the_provider_reports_none() -> None:
    async with fleet(("oss-1",)) as f:
        f.oss.mode = "no_usage"
        for stream in (True, False):
            r = await f.post(msg_body("hello there", stream=stream, tools=False))
            assert r.status_code == 200
            record = f.usage.records[-1]
            assert record.output_estimated is True
            assert record.input_tokens > 0
            assert record.output_tokens > 0


async def test_max_tokens_in_the_middle_of_a_tool_call_ends_cleanly() -> None:
    async with fleet(("oss-1",), ("key-b",)) as f:
        f.oss.mode = "length_mid_tool"
        r = await f.post(_write_prompt())
        evs = events(r.content)
        assert [n for n, _ in evs][-1] == "message_stop"
        delta = next(d for n, d in evs if n == "message_delta")
        assert delta["delta"]["stop_reason"] == "max_tokens"
        record = f.usage.records[-1]
        assert (record.upstream, record.outcome) == ("oss-1", "ok")
        assert (await f.health.states(["oss-1"]))["oss-1"].closed()  # not the provider's fault


async def test_vertex_tokens_survive_a_pool_rebuild() -> None:
    async with fleet(("vertex-1",)) as f:
        assert (await f.post(_write_prompt())).status_code == 200
        await f.use(("vertex-1",))  # an admin's change: the pool and its adapters are rebuilt
        assert (await f.post(_write_prompt())).status_code == 200
        assert f.vertex.grants == 1
