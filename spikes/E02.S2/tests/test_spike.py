import json
import logging
import threading
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session as connect

from mobbin_client import (FakeMobbinClient, NotConfigured, RealMobbinClient, load_credential,
                           parse_retry_after, secrets_dir)
from server import build_server

SECRET = "sk-test-NOT-A-REAL-KEY-7f3a"


async def call_raw(client=None, q="onboarding screens"):
    # FastMCP is accepted directly by the public in-memory helper (no private _mcp_server).
    async with connect(build_server(client)) as s:
        return await s.call_tool("search_inspiration", {"query": q})


async def call(client=None, q="onboarding screens"):
    res = await call_raw(client, q)
    assert not res.isError, res.content[0].text
    return json.loads(res.content[0].text)


@pytest.fixture
def key(tmp_path, monkeypatch):
    (tmp_path / "mobbin_api_key").write_text(SECRET)
    monkeypatch.setenv("PC_SECRETS_DIR", str(tmp_path))
    return SECRET


def mock(status, headers=None):
    return RealMobbinClient(transport=httpx.MockTransport(lambda r: httpx.Response(status, headers=headers)))


async def test_fake_results():
    out = await call(FakeMobbinClient())
    assert len(out["results"]) == 3 and "onboarding screens" in out["results"][0]["title"]


def test_missing_credential(tmp_path, monkeypatch):
    monkeypatch.setenv("PC_SECRETS_DIR", str(tmp_path))
    with pytest.raises(NotConfigured, match="not configured"):
        load_credential()
    with pytest.raises(NotConfigured):
        RealMobbinClient()


def test_secrets_dir_default_and_override(tmp_path, monkeypatch):
    monkeypatch.delenv("PC_SECRETS_DIR", raising=False)
    assert secrets_dir().name == ".secrets" and (secrets_dir().parent / "spikes").is_dir()
    monkeypatch.setenv("PC_SECRETS_DIR", str(tmp_path))
    assert secrets_dir() == tmp_path


async def test_server_starts_without_key_and_reports_not_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("PC_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("MOBBIN_MODE", "real")
    build_server()  # must not raise: the client is resolved lazily
    res = await call_raw()
    assert res.isError and "not configured" in res.content[0].text


async def test_request_body_and_auth(key):
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"screens": [{"id": "1", "title": "t", "app": {"name": "A"},
                                                        "image": {"url": "https://x/y.png", "url_expires_at": "2030-01-01T00:00:00Z"}}]})

    out = await call(RealMobbinClient(transport=httpx.MockTransport(handler)))
    assert seen["auth"] == f"Bearer {key}"
    assert seen["body"] == {"query": "onboarding screens", "platform": "ios", "limit": 5}  # no undocumented fields
    assert key not in json.dumps(out) and out["results"][0]["app"] == "A"


async def test_rate_limit_is_distinct_with_retry_after(key):
    res = await call_raw(mock(429, {"Retry-After": "17"}))
    text = res.content[0].text
    assert res.isError and "rate limit" in text and "17 s" in text and "retry_after_seconds=17" in text


async def test_rate_limit_without_retry_after(key):
    res = await call_raw(mock(429))
    assert res.isError and "about a minute" in res.content[0].text


@pytest.mark.parametrize("status,why", [(401, "invalid or revoked"), (403, "plan does not allow")])
async def test_auth_errors_are_distinct(key, status, why):
    res = await call_raw(mock(status))
    text = res.content[0].text
    assert res.isError and f"HTTP {status}" in text and why in text and "rate limit" not in text


async def test_other_upstream_failure_is_generic(key):
    res = await call_raw(mock(502))
    assert res.isError and "Mobbin request failed (HTTP 502)" in res.content[0].text


def test_parse_retry_after():
    assert parse_retry_after("30") == 30
    assert parse_retry_after(None) is None and parse_retry_after("soon") is None
    future = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=120), usegmt=True)
    assert 115 <= parse_retry_after(future) <= 121


# --- Leak test: real mode, real httpx transport, real logging, local failing stub (no network) ---

class _Stub(BaseHTTPRequestHandler):
    """Fails every request and reflects the Authorization header back, the worst case for a leak."""
    status = 500

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = json.dumps({"error": "boom", "echo": self.headers.get("Authorization", "")}).encode()
        self.send_response(self.status)
        if self.status == 429:
            self.send_header("Retry-After", "5")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):  # keep the stub's own access log out of caplog
        pass


@pytest.fixture
def stub():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()
    _Stub.status = 500


@pytest.mark.parametrize("status", [500, 429, 401, 403])
async def test_key_never_in_logs_or_results(key, stub, status, monkeypatch, caplog):
    _Stub.status = status
    monkeypatch.setenv("MOBBIN_MODE", "real")
    monkeypatch.setenv("MOBBIN_API_URL", f"http://127.0.0.1:{stub.server_address[1]}/v1/screens/search")
    caplog.set_level(logging.DEBUG)  # every logger, including httpx/httpcore/mcp
    res = await call_raw()
    assert res.isError
    assert any("HTTP Request: POST http://127.0.0.1" in r.getMessage() for r in caplog.records)  # logs were captured
    logged = "\n".join(caplog.text.splitlines() + [r.getMessage() for r in caplog.records])
    assert key not in logged
    assert key not in json.dumps(res.model_dump(mode="json"))
