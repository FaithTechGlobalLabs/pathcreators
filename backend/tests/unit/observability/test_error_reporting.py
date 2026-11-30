"""E14.S6 R-37 / R-38: errors the code catches and logs reach Sentry, without secrets.

The job runner, outbox dispatcher, close steps and webhook receiver catch their exceptions
and ``log.exception``. sentry-sdk 3 doesn't turn error logs into events by default, so before
R-37 a worker failure never reached Sentry. Breadcrumbs (log lines, outgoing requests) ride
along with every event, and a chat webhook's address is itself a secret (R-38).
"""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import httpx2 as httpx
import pytest
import sentry_sdk
import structlog
from pydantic import SecretStr

from pathcreators.observability.errors import REDACTED, _scrub_breadcrumb, init_sentry, scrub_text
from pathcreators.observability.logging import configure_logging
from pathcreators.observability.settings import ObservabilitySettings

from .fake_sentry import FakeSentry, fake_sentry


@pytest.fixture
def ingest() -> Iterator[FakeSentry]:
    configure_logging("INFO", json=True)
    with fake_sentry() as server:
        settings = ObservabilitySettings(sentry_dsn=SecretStr(server.dsn()))
        assert init_sentry(settings, environment="test", component="worker")
        yield server
        sentry_sdk.get_client().close(timeout=2)
    sentry_sdk.init()  # a disabled client again
    configure_logging("INFO")


def _sent(server: FakeSentry) -> list[dict[str, Any]]:
    sentry_sdk.flush(timeout=5)
    assert server.received.wait(5), "nothing reached the fake Sentry"
    return server.events()


def test_an_error_the_worker_catches_and_logs_reaches_sentry(ingest: FakeSentry) -> None:
    log = structlog.get_logger("pathcreators.orchestrator.framework.runner")
    try:
        raise RuntimeError("provisioning step blew up")
    except RuntimeError as exc:
        log.exception("jobs.failed", job_name="provision", error=type(exc).__name__)

    (event,) = _sent(ingest)
    exception = event["exception"]["values"][-1]
    assert exception["type"] == "RuntimeError"
    assert exception["value"] == "provisioning step blew up"
    assert event["level"] == "error"
    assert event["tags"]["component"] == "worker"
    # Grouped by the event name, not by a dict repr that carries a timestamp.
    assert event["logentry"]["message"] == "jobs.failed"
    assert event["extra"]["log"] == {"job_name": "provision", "error": "RuntimeError"}


def test_a_logged_error_without_an_exception_reaches_sentry(ingest: FakeSentry) -> None:
    structlog.get_logger("pathcreators.outbox").warning("outbox.retry", attempt=2)
    structlog.get_logger("pathcreators.outbox").error("outbox.event_failed", attempts=8)

    (event,) = _sent(ingest)  # the warning is only a breadcrumb on it
    assert event["logentry"]["message"] == "outbox.event_failed"
    crumbs = [c.get("message") for c in event["breadcrumbs"]["values"]]
    assert any("outbox.retry" in (c or "") for c in crumbs)


@pytest.fixture
def chat_webhook() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(204)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_breadcrumbs_never_carry_a_webhook_secret(ingest: FakeSentry, chat_webhook: str) -> None:
    key = secrets.token_hex(12)
    url = f"{chat_webhook}/services/T000/B000/{key}?token={key}"
    log = structlog.get_logger("pathcreators.alerts.delivery")
    # Every way the address could reach a breadcrumb: the HTTP client's own request log
    # (even if someone turns it back up), an outgoing-request breadcrumb, our own log fields.
    logging.getLogger("httpx2").setLevel(logging.INFO)
    httpx.post(url, json={"text": "alert"})
    sentry_sdk.add_breadcrumb(category="httplib", type="http", data={"url": url, "method": "POST"})
    log.info("alerts.posting", target=f"https://hooks.slack.com/services/T000/B000/{key}")
    log.error("alerts.delivery_failed", detail=f"Bearer {key}")

    (event,) = _sent(ingest)
    raw = json.dumps(event)
    assert key not in raw
    http = [c for c in event["breadcrumbs"]["values"] if c.get("category") == "httplib"]
    assert http
    # (The gateway's own scrubber, if a gateway test installed it, drops the data entirely.)
    assert {c.get("data", {}).get("url") for c in http} <= {None, f"{chat_webhook}/{REDACTED}"}


def test_an_outgoing_request_breadcrumb_keeps_only_the_origin() -> None:
    crumb = _scrub_breadcrumb(
        {
            "category": "httplib",
            "type": "http",
            "data": {"url": "https://hooks.slack.com:8443/services/T/B/K", "http.query": "a=b"},
            "message": "HTTP Request: POST https://discord.com/api/webhooks/1/K",
        },
        {},
    )
    assert crumb is not None
    assert crumb["data"] == {
        "url": f"https://hooks.slack.com:8443/{REDACTED}",
        "http.query": REDACTED,
    }
    assert "/K" not in crumb["message"]


def test_the_http_client_loggers_stay_quiet_by_default() -> None:
    configure_logging("DEBUG")
    try:
        assert logging.getLogger("httpx2").getEffectiveLevel() == logging.WARNING
        assert logging.getLogger("httpcore").getEffectiveLevel() == logging.WARNING
    finally:
        configure_logging("INFO")


_PASSWORD = secrets.token_hex(8)  # generated: never a literal secret in the repo
_TOKENS = {
    **{p: f"{p}_" + secrets.token_hex(18) for p in ("ghs", "ghp", "gho", "ghu")},
    "pat": "github_pat_" + secrets.token_hex(20),
    "do": "dop_v1_" + secrets.token_hex(32),
}


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("token pcb_0123456789abcdef in use", "pcb_0123456789abcdef"),
        ("key sk-ant-api03-abcdefghijk", "sk-ant-api03-abcdefghijk"),
        ("Authorization: Bearer eyJhbGciOi.abc.def", "eyJhbGciOi.abc.def"),
        ("posting to https://hooks.slack.com/services/T/B/XYZ123", "XYZ123"),
        ("posting to https://discord.com/api/webhooks/1/abcSECRET", "abcSECRET"),
        (f"postgresql://doadmin:{_PASSWORD}@db.internal:25060/x", _PASSWORD),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----", "MIIB"),
        (f"cloning with {_TOKENS['ghs']}", _TOKENS["ghs"]),
        (f"token {_TOKENS['ghp']} expired", _TOKENS["ghp"]),
        (f"oauth {_TOKENS['gho']}", _TOKENS["gho"]),
        (f"user {_TOKENS['ghu']}", _TOKENS["ghu"]),
        (f"pat {_TOKENS['pat']}", _TOKENS["pat"]),
        (f"doctl auth {_TOKENS['do']}", _TOKENS["do"]),
    ],
    ids=[
        "builder-token",
        "anthropic-key",
        "bearer",
        "slack",
        "discord",
        "dsn-password",
        "private-key",
        "github-app",
        "github-pat",
        "github-oauth",
        "github-user",
        "github-fine-grained",
        "digitalocean",
    ],
)
def test_secret_shapes_are_redacted(text: str, secret: str) -> None:
    scrubbed = scrub_text(text)
    assert secret not in scrubbed
    assert REDACTED in scrubbed


def test_ordinary_text_is_left_alone() -> None:
    text = "jobs.failed job_name=provision error=RuntimeError https://api.github.com/repos"
    assert scrub_text(text) == text
