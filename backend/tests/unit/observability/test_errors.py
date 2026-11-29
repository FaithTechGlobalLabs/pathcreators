"""Sentry: off without a DSN; with one, a real exception reaches the (fake) ingest."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from pydantic import SecretStr

from pathcreators.api import observability as observability_api
from pathcreators.app import create_app
from pathcreators.observability.browser import (
    BROWSER_PLACEHOLDER_DSN,
    MAX_ENVELOPE_BYTES,
    Dsn,
    InvalidDsnError,
    InvalidEnvelopeError,
    rewrite_envelope,
)
from pathcreators.observability.errors import init_sentry
from pathcreators.observability.settings import ObservabilitySettings
from pathcreators.observability.setup import ObservabilityConfigError, install_observability
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError
from pathcreators.settings import Environment, Settings, get_settings

from .fake_sentry import FakeSentry, fake_sentry


def _disable_sentry() -> None:
    sentry_sdk.get_client().close(timeout=2)
    sentry_sdk.init()  # a disabled client: no DSN


@pytest.fixture(autouse=True)
def _reset_sentry() -> Iterator[None]:
    yield
    _disable_sentry()


@pytest.fixture
def ingest() -> Iterator[FakeSentry]:
    with fake_sentry() as server:
        yield server
        _disable_sentry()  # flush while the fake ingest still listens


def _client_with_dsn(
    monkeypatch: pytest.MonkeyPatch, dsn: str, *, debug: bool = True
) -> TestClient:
    monkeypatch.setenv("PATHCREATORS_SENTRY_DSN", dsn)
    monkeypatch.setenv("PATHCREATORS_OBSERVABILITY_DEBUG_ENDPOINTS", str(debug).lower())
    monkeypatch.setenv("PATHCREATORS_SENTRY_RELEASE", "abc123")
    get_settings.cache_clear()
    return TestClient(create_app(), raise_server_exceptions=False)


def test_sentry_is_off_without_a_dsn() -> None:
    assert init_sentry(ObservabilitySettings(), environment="test", component="api") is False
    client = TestClient(create_app())
    assert client.get("/api/observability/client-config").json() == {"sentry": {"enabled": False}}
    assert client.post("/api/observability/sentry-tunnel", content=b"{}\n").status_code == 404


def test_the_debug_endpoint_is_off_by_default() -> None:
    client = TestClient(create_app())
    assert client.post("/api/observability/debug/error").status_code == 404


def test_an_unhandled_exception_reaches_sentry(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    response = client.post(
        "/api/observability/debug/error",
        headers={"X-Request-ID": "req-123", "Cookie": "pc_session=s3cr3t"},
    )
    assert response.status_code == 500
    sentry_sdk.flush(timeout=5)
    assert ingest.received.wait(5)
    (event,) = ingest.events()
    exception = event["exception"]["values"][-1]
    assert exception["type"] == "RuntimeError"
    assert "raised on purpose" in exception["value"]
    assert event["environment"] == "test"
    assert event["release"] == "abc123"
    assert event["tags"]["component"] == "api"
    assert event["tags"]["request_id"] == "req-123"
    # Nothing secret leaves the process.
    raw = json.dumps(event)
    assert "s3cr3t" not in raw
    assert ingest.envelopes[0].path == "/api/42/envelope/"


def test_browser_envelopes_are_tunnelled_to_our_project_only(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    client = _client_with_dsn(monkeypatch, ingest.dsn(project=7))
    config = client.get("/api/observability/client-config").json()["sentry"]
    assert config["enabled"] is True
    assert config["dsn"] == BROWSER_PLACEHOLDER_DSN  # the real DSN never reaches the browser
    assert config["tunnel"] == "/api/observability/sentry-tunnel"
    assert config["release"] == "abc123"

    # What @sentry/browser sends: its header names the placeholder (or anything else).
    event = {"event_id": "a" * 32, "message": "TypeError in the web app", "platform": "javascript"}
    payload = json.dumps(event).encode()
    header = {"event_id": "a" * 32, "dsn": "https://attacker@evil.example/1"}
    item = {"type": "event", "length": len(payload)}
    body = b"\n".join([json.dumps(header).encode(), json.dumps(item).encode(), payload])
    response = client.post("/api/observability/sentry-tunnel", content=body)
    assert response.status_code == 200
    (envelope,) = ingest.envelopes
    assert envelope.path == "/api/7/envelope/"
    assert envelope.header["dsn"] == ingest.dsn(project=7)
    assert envelope.auth is not None
    assert "sentry_key=publickey" in envelope.auth
    assert envelope.events() == [event]


def test_the_tunnel_refuses_junk_and_oversized_bodies(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    assert client.post("/api/observability/sentry-tunnel", content=b"not json\n").status_code == 400
    big = b"{}\n" + b"x" * (MAX_ENVELOPE_BYTES + 1)
    assert client.post("/api/observability/sentry-tunnel", content=big).status_code == 413
    assert ingest.envelopes == []


def test_the_tunnel_reports_an_unreachable_sentry_as_502(monkeypatch: pytest.MonkeyPatch) -> None:
    with fake_sentry() as gone:
        dsn = gone.dsn()
    client = _client_with_dsn(monkeypatch, dsn)
    response = client.post("/api/observability/sentry-tunnel", content=_envelope("event"))
    assert response.status_code == 502


TUNNEL_EVENT_ID = "b" * 32


def _tunnelled(ingest: FakeSentry) -> list[Any]:
    """Envelopes that came through the tunnel (the SDK may send its own meanwhile)."""
    return [e for e in ingest.envelopes if e.header.get("event_id") == TUNNEL_EVENT_ID]


def _envelope(*types: str) -> bytes:
    lines = [json.dumps({"event_id": TUNNEL_EVENT_ID}).encode()]
    for item_type in types:
        payload = json.dumps({"type": item_type, "message": f"a {item_type}"}).encode()
        lines += [json.dumps({"type": item_type, "length": len(payload)}).encode(), payload]
    return b"\n".join(lines)


def test_the_tunnel_forwards_only_events_client_reports_and_sessions(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    body = _envelope("event", "transaction", "replay_video", "client_report", "session", "log")
    assert client.post("/api/observability/sentry-tunnel", content=body).status_code == 200
    (envelope,) = _tunnelled(ingest)
    assert [h["type"] for h, _ in envelope.items] == ["event", "client_report", "session"]

    only_junk = _envelope("transaction", "attachment")
    assert client.post("/api/observability/sentry-tunnel", content=only_junk).status_code == 200
    assert len(_tunnelled(ingest)) == 1  # nothing allowed: nothing forwarded


def test_the_tunnel_limits_each_ip(monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry) -> None:
    monkeypatch.setenv("PATHCREATORS_SENTRY_TUNNEL_LIMIT_PER_IP", "2")
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    codes = [
        client.post("/api/observability/sentry-tunnel", content=_envelope("event")).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]
    assert len(_tunnelled(ingest)) == 2


def test_the_tunnel_limits_everyone_together(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    monkeypatch.setenv("PATHCREATORS_SENTRY_TUNNEL_LIMIT_GLOBAL", "1")
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    first = client.post("/api/observability/sentry-tunnel", content=_envelope("event"))
    other_ip = TestClient(client.app, client=("203.0.113.9", 1234))
    second = other_ip.post("/api/observability/sentry-tunnel", content=_envelope("event"))
    assert (first.status_code, second.status_code) == (200, 429)


class _DownLimiter:
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        raise RateLimitUnavailableError("down")

    async def close(self) -> None:
        return None


def test_the_tunnel_fails_closed_when_the_limiter_is_down(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    client.app.state.auth = SimpleNamespace(limiter=_DownLimiter())  # type: ignore[attr-defined]
    response = client.post("/api/observability/sentry-tunnel", content=_envelope("event"))
    assert response.status_code == 503
    assert _tunnelled(ingest) == []


def test_the_tunnel_refuses_without_a_shared_limiter_outside_local(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    client.app.state.settings = Settings(environment=Environment.STAGING)  # type: ignore[attr-defined]
    response = client.post("/api/observability/sentry-tunnel", content=_envelope("event"))
    assert response.status_code == 503


def test_the_tunnel_sheds_load_when_every_forward_slot_is_busy(
    monkeypatch: pytest.MonkeyPatch, ingest: FakeSentry
) -> None:
    monkeypatch.setattr(observability_api, "SLOT_WAIT_SECONDS", 0.05)
    client = _client_with_dsn(monkeypatch, ingest.dsn())
    client.app.state.sentry_tunnel_slots = asyncio.Semaphore(0)  # type: ignore[attr-defined]
    response = client.post("/api/observability/sentry-tunnel", content=_envelope("event"))
    assert response.status_code == 503
    assert _tunnelled(ingest) == []


@pytest.mark.parametrize(
    "raw", ["", "not a url", "https://host/1", "https://key@host/project", "ftp://k@h/1"]
)
def test_bad_dsns_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidDsnError):
        Dsn.parse(raw)


def test_dsn_with_a_path_prefix() -> None:
    dsn = Dsn.parse("https://abc@sentry.example.org/sentry/12")
    assert dsn.envelope_url == "https://sentry.example.org/sentry/api/12/envelope/"


def test_rewrite_rejects_a_non_object_header() -> None:
    dsn = Dsn.parse("https://abc@sentry.example.org/1")
    with pytest.raises(InvalidEnvelopeError):
        rewrite_envelope(b"[1,2]\n", dsn)


def test_debug_endpoints_are_refused_in_production() -> None:
    from fastapi import FastAPI

    obs = ObservabilitySettings(observability_debug_endpoints=True, sentry_dsn=SecretStr(""))
    with pytest.raises(ObservabilityConfigError):
        install_observability(
            FastAPI(),
            Settings(environment=Environment.PRODUCTION),
            component="api",
            observability=obs,
        )
