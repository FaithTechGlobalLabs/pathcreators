"""E06.S2.T5 / GW-10 / NFR-11: no prompt or response content in logs, metrics or Sentry.

A sentinel string goes into every place content lives: the system prompt, user text, a tool
result, the streamed answer (the fake upstream echoes the prompt back), an upstream error
body, a malformed request body and the text of an exception raised inside the gateway. Every
path runs: streamed and buffered success, truncated stream, upstream dropped mid-stream,
upstream 400, invalid JSON, an internal crash and a failing usage sink. Then the sentinel
must appear nowhere in the captured log output (structlog JSON and stdlib records), the
Prometheus exposition, or the events a real Sentry SDK sent to a fake Sentry ingest.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx2 as httpx
import pytest
import sentry_sdk
from prometheus_client import REGISTRY, generate_latest
from pydantic import SecretStr

from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.gateway.proxy.privacy import scrub_event
from pathcreators.observability.errors import init_sentry
from pathcreators.observability.settings import ObservabilitySettings
from pathcreators.settings import get_settings
from tests.gateway.conftest import events, gateway, msg_body
from tests.unit.observability.fake_sentry import FakeSentry, fake_sentry

SENTINEL = f"PC SENTINEL {secrets.token_hex(8)} do not log"


def _body_with_sentinel(*, stream: bool = True) -> dict[str, Any]:
    body = msg_body(f"please build {SENTINEL}", stream=stream)
    body["system"] = [{"type": "text", "text": f"system prompt {SENTINEL}"}]
    body["messages"] += [
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "toolu_1", "name": "Write", "input": {}}],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": f"out {SENTINEL}"},
                {"type": "text", "text": f"and now {SENTINEL}"},
            ],
        },
    ]
    return body


class BrokenPolicies:
    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy:
        raise ValueError(f"policy lookup failed for {SENTINEL}")


class BrokenUsage:
    async def record(self, usage: object) -> None:
        raise RuntimeError(f"usage store refused {SENTINEL}")


@pytest.fixture
def ingest() -> Iterator[FakeSentry]:
    """A fake Sentry ingest, and the real SDK pointed at it (the platform's ``init_sentry``,
    with its own ``before_send``; the gateway adds its scrubber on top)."""
    with fake_sentry() as server:
        assert init_sentry(
            ObservabilitySettings(sentry_dsn=SecretStr(server.dsn())),
            environment="test",
            component="gateway",
        )
        yield server
        sentry_sdk.get_client().close(timeout=2)
        sentry_sdk.init()  # a disabled client for the other tests


def _upstream_error(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        400,
        json={"type": "error", "error": {"type": "invalid_request_error", "message": SENTINEL}},
    )


async def _dropping_stream(request: httpx.Request) -> httpx.Response:
    async def body() -> AsyncIterator[bytes]:
        yield f'event: content_block_delta\ndata: {{"text": "{SENTINEL}"}}\n\n'.encode()
        raise httpx.RemoteProtocolError(f"peer closed while sending {SENTINEL}")

    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())


async def test_sentinel_never_reaches_logs_metrics_or_sentry(
    ingest: FakeSentry,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PATHCREATORS_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("PATHCREATORS_LOG_JSON", "true")
    get_settings.cache_clear()
    caplog.set_level(logging.DEBUG)
    responses: list[httpx.Response] = []

    # Success, streamed and buffered; the fake upstream echoes the prompt in its answer.
    async with gateway() as gw:
        r = await gw.post("/v1/messages", _body_with_sentinel())
        streamed = "".join(
            d["delta"].get("text", "") for n, d in events(r.content) if n == "content_block_delta"
        )
        assert SENTINEL in streamed  # the builder does get the content back
        responses.append(r)
        responses.append(await gw.post("/v1/messages", _body_with_sentinel(stream=False)))
        responses.append(await gw.post("/v1/messages/count_tokens", _body_with_sentinel()))
        # truncated stream
        gw.fakes["key-a"].mode = "end_without_stop"
        r = await gw.post("/v1/messages", _body_with_sentinel())
        assert events(r.content)[-1][0] == "error"
        # malformed body with the sentinel in it
        r = await gw.client.post(
            "/v1/messages", content=f'{{"oops": "{SENTINEL}"'.encode(), headers=gw.auth()
        )
        assert r.status_code == 400
        assert SENTINEL not in r.text

    # Upstream drops mid-stream (its exception text carries the sentinel); upstream 400.
    mounts = {
        "http://key-a.test": httpx.MockTransport(_dropping_stream),
        "http://key-b.test": httpx.MockTransport(_upstream_error),
    }
    async with gateway(extra_mounts=mounts) as gw:
        r = await gw.post("/v1/messages", _body_with_sentinel())
        assert events(r.content)[-1][0] == "error"
        r = await gw.post("/v1/messages", _body_with_sentinel())
        assert r.status_code == 400  # key-a's circuit is open; key-b's 400 is passed through

    # An exception inside the gateway whose text carries the sentinel.
    async with gateway() as gw:
        gw.app.state.proxy.policies = BrokenPolicies()
        r = await gw.post("/v1/messages", _body_with_sentinel())
        assert r.status_code == 500
        assert r.json()["error"]["pathcreators_code"] == "internal"
        gw.app.state.proxy.policies = _AllowAll()
        gw.app.state.proxy.usage = BrokenUsage()
        r = await gw.post("/v1/messages", _body_with_sentinel())
        assert r.status_code == 200  # a broken usage store never breaks the builder
        assert events(r.content)[-1][0] == "message_stop"

    sentry_sdk.flush(timeout=5)
    assert ingest.received.wait(5), "the internal errors should have been reported"
    sent = ingest.events()
    logs = capsys.readouterr().err + "\n".join(r.getMessage() for r in caplog.records)
    assert "gateway.request" in logs  # the metadata line is there...
    assert SENTINEL not in logs  # ...but no content
    assert "PC SENTINEL" not in logs
    metrics = generate_latest(REGISTRY).decode()
    assert "pathcreators_gateway_requests_total" in metrics
    assert "PC SENTINEL" not in metrics
    raw_events = str(sent) + "".join(
        p.decode(errors="replace") for env in ingest.envelopes for _, p in env.items
    )
    assert "PC SENTINEL" not in raw_events
    assert any("GatewayInternalError" in str(e.get("exception")) for e in sent), (
        "the crash reached Sentry, as a GatewayInternalError"
    )


class _AllowAll:
    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy:
        return RoutingPolicy()


def test_scrubber_drops_bodies_headers_breadcrumbs_and_locals() -> None:
    event: dict[str, Any] = {
        "request": {
            "data": SENTINEL,
            "query_string": "q=" + SENTINEL,
            "cookies": {"s": "1"},
            "headers": {"Authorization": "Bearer x", "X-Api-Key": "k", "User-Agent": "claude"},
        },
        "extra": {"body": SENTINEL},
        "breadcrumbs": {"values": [{"message": "http", "data": {"body": SENTINEL}}]},
        "exception": {
            "values": [{"stacktrace": {"frames": [{"function": "f", "vars": {"b": SENTINEL}}]}}]
        },
    }
    cleaned = scrub_event(event)
    assert SENTINEL not in str(cleaned)
    assert cleaned["request"]["headers"] == {"User-Agent": "claude"}
