"""Gateway end to end, in-process: builder auth, checks, streaming, metering, failover."""

from __future__ import annotations

import json

from gateway.config import UpstreamConfig
from gateway.sse import SSEParser
from mocks.anthropic_mock import fingerprint
from tests.conftest import Env, msg_body, write_state


def events(raw: bytes) -> list[tuple[str | None, dict]]:
    return [(e.event, e.json()) for e in SSEParser().feed(raw)]


def tool_input(evs: list[tuple[str | None, dict]]) -> dict:
    parts = [d["delta"]["partial_json"] for n, d in evs if n == "content_block_delta" and d["delta"]["type"] == "input_json_delta"]
    return json.loads("".join(parts))


def test_rejects_missing_and_bad_token(env: Env) -> None:
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("hi"))
        assert r.status_code == 401
        assert r.json()["error"]["pathcreators_code"] == "no_token"
        assert r.headers["x-should-retry"] == "false"
        r = c.post("/v1/messages", json=msg_body("hi"), headers={"x-api-key": "pcb_wrong"})
        assert r.status_code == 401
        assert "creator login" in r.json()["error"]["message"]


def test_accepts_x_api_key_header_too(env: Env) -> None:
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("hello", stream=False), headers={"x-api-key": env.token})
        assert r.status_code == 200


def test_streams_tool_use_and_meters_without_content(env: Env) -> None:
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("MOCK:WRITE path=/tmp/x.txt content=secret-prompt-words"), headers=env.auth())
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        evs = events(r.content)
        names = [n for n, _ in evs]
        assert names[0] == "message_start" and names[-1] == "message_stop" and "ping" in names
        assert tool_input(evs) == {"file_path": "/tmp/x.txt", "content": "secret-prompt-words\n"}
    usage = [json.loads(line) for line in env.usage.read_text().splitlines()]
    assert usage[-1]["upstream"] == "key-a" and usage[-1]["output_tokens"] > 0 and usage[-1]["complete"]
    assert "secret-prompt-words" not in env.usage.read_text()  # GW-10


def test_upstream_never_sees_builder_token(env: Env) -> None:
    """GW-04: the client's Authorization / x-api-key are stripped and replaced by the pool key."""
    pool_key = fingerprint((env.secrets / "key_a").read_text().strip())
    builder = fingerprint(env.token)
    both = dict(env.auth(), **{"x-api-key": env.token})  # Claude Code sends the token in both headers
    with env.client(env.config()) as c:
        for stream in (False, True):
            r = c.post("/v1/messages", json=msg_body("hello", stream=stream), headers=both)
            assert r.status_code == 200
            seen = env.mock_a.state.mock.last["auth"]
            assert seen["x_api_key_sha256"] == pool_key and seen["x_api_key_sha256"] != builder
            assert seen["authorization_present"] is False and seen["authorization_sha256"] is None
        r = c.post("/v1/messages/count_tokens", json={"model": "claude-sonnet-x", "messages": []}, headers=both)
        assert env.mock_a.state.mock.last["auth"]["x_api_key_sha256"] == pool_key
    assert env.token not in (env.tmp / "a.jsonl").read_text()


def test_translation_upstream_gets_pool_key_not_builder_token(env: Env) -> None:
    with env.client(env.config(tiers=[["oss"]])) as c:
        assert c.post("/v1/messages", json=msg_body("hello"), headers=dict(env.auth(), **{"x-api-key": env.token})).status_code == 200
    seen = env.mock_oai.state.auth[-1]
    assert seen["authorization_sha256"] == fingerprint((env.secrets / "oai_key").read_text().strip())
    assert seen["authorization_sha256"] != fingerprint(env.token) and seen["x_api_key_sha256"] is None


def test_forwards_anthropic_and_claude_code_headers_only(env: Env) -> None:
    extra = {"anthropic-beta": "b1,b2", "x-claude-code-session-id": "s-1", "x-claude-code-request-class": "subagent",
             "x-claude-code-future-header": "f", "x-unrelated": "no", "cookie": "c=1"}
    with env.client(env.config()) as c:
        c.post("/v1/messages", json=msg_body("hello"), headers=dict(env.auth(), **extra))
    h = env.mock_a.state.mock.last["headers"]
    assert h["anthropic-beta"] == "b1,b2" and h["x-claude-code-session-id"] == "s-1"
    assert h["x-claude-code-request-class"] == "subagent" and h["x-claude-code-future-header"] == "f"
    assert "x-unrelated" not in h and "cookie" not in h


def test_query_string_reaches_upstream(env: Env) -> None:
    with env.client(env.config()) as c:
        assert c.post("/v1/messages?beta=true", json=msg_body("hello"), headers=env.auth()).status_code == 200
        assert env.mock_a.state.mock.last["query"] == "beta=true"
        c.post("/v1/messages/count_tokens?beta=true", json={"model": "claude-sonnet-x", "messages": []}, headers=env.auth())
        assert env.mock_a.state.mock.last["query"] == "beta=true"
        c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert env.mock_a.state.mock.last["query"] == ""


def test_asks_upstream_for_identity_encoding(env: Env) -> None:
    """A real server gzips when the client accepts it; the gateway must not ask for that."""
    env.mock_a.state.mock.gzip = "when_accepted"
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("MOCK:WRITE path=/tmp/g.txt content=gz"), headers=env.auth())
        assert r.status_code == 200 and "content-encoding" not in r.headers
        assert tool_input(events(r.content)) == {"file_path": "/tmp/g.txt", "content": "gz\n"}
    assert env.mock_a.state.mock.last["headers"]["accept-encoding"] == "identity"


def test_compressed_upstream_is_decoded_not_passed_raw(env: Env) -> None:
    """Even if an upstream compresses anyway, the builder gets plain SSE / JSON."""
    env.mock_a.state.mock.gzip = "always"
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("MOCK:WRITE path=/tmp/g.txt content=gz"), headers=env.auth())
        assert r.status_code == 200 and "content-encoding" not in r.headers
        evs = events(r.content)
        assert evs[-1][0] == "message_stop" and tool_input(evs) == {"file_path": "/tmp/g.txt", "content": "gz\n"}
        r = c.post("/v1/messages", json=msg_body("hello", stream=False), headers=env.auth())
        assert r.status_code == 200 and r.json()["type"] == "message"
    usage = [json.loads(line) for line in env.usage.read_text().splitlines()]
    assert usage[0]["complete"] and usage[0]["output_tokens"] > 0


def test_stream_without_message_stop_ends_with_error_event(env: Env) -> None:
    env.mock_a.state.mock.mode = "end_without_stop"
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        evs = events(r.content)
        assert r.status_code == 200 and "message_stop" not in [n for n, _ in evs]
        assert evs[-1][0] == "error" and evs[-1][1]["error"]["type"] == "overloaded_error"
        status = {u["id"]: u for u in c.get("/admin/pool").json()}
        assert status["key-a"]["healthy"] is False and status["key-a"]["served"] == 0
    usage = [json.loads(line) for line in env.usage.read_text().splitlines()]
    assert usage[-1]["outcome"] == "truncated" and "message_stop" in usage[-1]["detail"] and not usage[-1]["complete"]


def test_translated_stream_with_bad_json_ends_with_error_event(env: Env) -> None:
    env.mock_oai.state.mode = "bad_json"
    with env.client(env.config(tiers=[["oss"]])) as c:
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        evs = events(r.content)
        assert r.status_code == 200 and evs[0][0] == "message_start"
        assert evs[-1][0] == "error" and "message_stop" not in [n for n, _ in evs]
    usage = [json.loads(line) for line in env.usage.read_text().splitlines()]
    assert usage[-1]["outcome"] == "truncated" and "invalid JSON" in usage[-1]["detail"]


def test_translated_stream_ending_early_is_not_a_success(env: Env) -> None:
    env.mock_oai.state.mode = "end_without_done"
    with env.client(env.config(tiers=[["oss"]])) as c:
        evs = events(c.post("/v1/messages", json=msg_body("MOCK:WRITE path=/tmp/x content=y"), headers=env.auth()).content)
        assert evs[-1][0] == "error" and "message_stop" not in [n for n, _ in evs]
    assert json.loads(env.usage.read_text().splitlines()[-1])["outcome"] == "truncated"


def test_mid_stream_drop_is_not_counted_as_served(env: Env) -> None:
    env.mock_a.state.mock.mode = "drop_mid_stream"
    with env.client(env.config()) as c:
        evs = events(c.post("/v1/messages", json=msg_body("a reply long enough to span several chunks"), headers=env.auth()).content)
        assert evs[-1][0] == "error"
        status = {u["id"]: u for u in c.get("/admin/pool").json()}
        assert status["key-a"]["served"] == 0 and status["key-a"]["healthy"] is False


def test_model_not_found_fails_over_without_opening_circuit(env: Env) -> None:
    env.mock_a.state.mock.mode = "notfound404"
    with env.client(env.config()) as c:
        assert c.post("/v1/messages", json=msg_body("hello"), headers=env.auth()).status_code == 200
        status = {u["id"]: u for u in c.get("/admin/pool").json()}
        assert status["key-a"]["healthy"] is True and status["key-b"]["served"] == 1
        env.mock_b.state.mock.mode = "notfound404"
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 404 and r.json()["error"]["type"] == "not_found_error"  # nobody serves it: say so, don't 529
    usage = [json.loads(line) for line in env.usage.read_text().splitlines()]
    assert usage[0]["attempts"] == ["key-a:http 404 (model not served here)", "key-b:http 200"]


def test_subscription_is_not_an_upstream_type(env: Env) -> None:
    import pytest

    cfg = env.config()
    cfg.upstreams.append(UpstreamConfig(id="seat", type="subscription"))
    with pytest.raises(ValueError, match="unknown upstream type"):
        with env.client(cfg):
            pass


def test_checks_each_return_specific_message(env: Env) -> None:
    cases = [
        ({"builder": {"active": False}}, "builder_suspended"),
        ({"team": {"approved": False}}, "team_not_approved"),
        ({"team": {"suspended": True}}, "team_suspended"),
        ({"event": {"closed": True}}, "event_closed"),
        ({"event": {"window_start": "2099-01-01T00:00:00+00:00", "window_end": "2099-01-02T00:00:00+00:00"}}, "window_not_open"),
        ({"team": {"quota_tokens": 10, "used_tokens_baseline": 10}}, "quota_exhausted"),
    ]
    for overrides, code in cases:
        write_state(env.state, env.pepper, env.token, **overrides)
        with env.client(env.config()) as c:
            r = c.post("/v1/messages", json=msg_body("hi"), headers=env.auth())
            assert r.status_code == 429, code
            err = r.json()["error"]
            assert err["pathcreators_code"] == code and err["message"].startswith("PathCreators:")
            assert r.headers["x-should-retry"] == "false"


def test_quota_runs_out_after_usage(env: Env) -> None:
    write_state(env.state, env.pepper, env.token, team={"quota_tokens": 100})
    with env.client(env.config()) as c:
        assert c.post("/v1/messages", json=msg_body("hello"), headers=env.auth()).status_code == 200
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 429 and r.json()["error"]["pathcreators_code"] == "quota_exhausted"


def test_denial_status_configurable(env: Env) -> None:
    write_state(env.state, env.pepper, env.token, team={"quota_tokens": 1, "used_tokens_baseline": 5})
    with env.client(env.config(denial_status={"quota_exhausted": 403})) as c:
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 403 and r.json()["error"]["type"] == "permission_error" and r.headers["x-should-retry"] == "false"


def test_event_close_takes_effect_without_restart(env: Env) -> None:
    with env.client(env.config()) as c:
        assert c.post("/v1/messages", json=msg_body("hello"), headers=env.auth()).status_code == 200
        import os
        import time

        write_state(env.state, env.pepper, env.token, event={"closed": True})
        os.utime(env.state, (time.time() + 5, time.time() + 5))
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 429 and "event closed" in r.json()["error"]["message"]


def test_failover_on_primary_error(env: Env) -> None:
    env.mock_a.state.mock.mode = "error500"
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 200
        status = {u["id"]: u for u in c.get("/admin/pool").json()}
        assert status["key-a"]["healthy"] is False and status["key-b"]["served"] == 1
        # circuit open: next request goes straight to key-b, no new hit on key-a
        hits_a = env.mock_a.state.mock.requests
        c.post("/v1/messages", json=msg_body("again"), headers=env.auth())
        assert env.mock_a.state.mock.requests == hits_a
    usage = [json.loads(line) for line in env.usage.read_text().splitlines()]
    assert usage[0]["attempts"] == ["key-a:http 500", "key-b:http 200"]


def test_round_robin_inside_tier(env: Env) -> None:
    with env.client(env.config(tiers=[["key-a", "key-b"]])) as c:
        for _ in range(4):
            c.post("/v1/messages", json=msg_body("hello", stream=False), headers=env.auth())
        status = {u["id"]: u["served"] for u in c.get("/admin/pool").json()}
    assert status["key-a"] == 2 and status["key-b"] == 2


def test_all_upstreams_down_gives_retryable_529(env: Env) -> None:
    env.mock_a.state.mock.mode = "error500"
    env.mock_b.state.mock.mode = "overloaded"
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 529 and r.headers["x-should-retry"] == "true"


def test_missing_credential_fails_over_clearly(env: Env) -> None:
    (env.secrets / "key_a").unlink()
    with env.client(env.config()) as c:
        r = c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        assert r.status_code == 200
        status = {u["id"]: u for u in c.get("/admin/pool").json()}
        assert "secret 'key_a' not found" in status["key-a"]["last_error"]


def test_disallowed_model_mapped_to_default(env: Env) -> None:
    with env.client(env.config()) as c:
        c.post("/v1/messages", json=msg_body("hello", model="gpt-9"), headers=env.auth())
    entry = json.loads((env.tmp / "a.jsonl").read_text().splitlines()[-1])
    assert entry["model"] == "claude-sonnet-x"


def test_translation_upstream_streams_tool_call(env: Env) -> None:
    with env.client(env.config(tiers=[["oss"]])) as c:
        r = c.post("/v1/messages", json=msg_body("MOCK:WRITE path=/tmp/t.txt content=via translation"), headers=env.auth())
        assert r.status_code == 200
        evs = events(r.content)
        assert tool_input(evs) == {"file_path": "/tmp/t.txt", "content": "via translation\n"}
        assert [d for n, d in evs if n == "message_delta"][0]["delta"]["stop_reason"] == "tool_use"
    req = env.mock_oai.state.requests[-1]
    assert req["model"] == "mock-oss-coder" and req["tools"][0]["function"]["name"] == "Write"


def test_capability_gate_skips_tool_less_model(env: Env) -> None:
    with env.client(env.config(tiers=[["no-tools"], ["key-a"]])) as c:
        c.post("/v1/messages", json=msg_body("hello"), headers=env.auth())
        status = {u["id"]: u["served"] for u in c.get("/admin/pool").json()}
    assert status["no-tools"] == 0 and status["key-a"] == 1


def test_count_tokens_passthrough(env: Env) -> None:
    with env.client(env.config()) as c:
        r = c.post("/v1/messages/count_tokens", json={"model": "claude-sonnet-x", "messages": [{"role": "user", "content": "hi"}]}, headers=env.auth())
        assert r.status_code == 200 and r.json()["input_tokens"] > 0


def test_pc_status_for_statusline(env: Env) -> None:
    with env.client(env.config()) as c:
        r = c.get("/pc/status", headers=env.auth())
        d = r.json()
        assert d["state"] == "ok" and d["team"] == "Team Lumen" and d["budget_used_pct"] == 0 and d["window_seconds_left"] > 0
        write_state(env.state, env.pepper, env.token, event={"closed": True})
        import os
        import time

        os.utime(env.state, (time.time() + 5, time.time() + 5))
        assert c.get("/pc/status", headers=env.auth()).json()["state"] == "event_closed"
