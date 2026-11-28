"""Failover with real processes and real sockets (GW-14): kill the primary upstream.

Starts two mock upstreams and the gateway with uvicorn on 127.0.0.1:58650-58652.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from gateway.sse import SSEParser
from tests.conftest import msg_body, write_state

SPIKE = Path(__file__).resolve().parent.parent
P_PRIMARY, P_FALLBACK, P_GW = 58650, 58651, 58652


def _wait(port: int) -> None:
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{port}/", timeout=0.5)
            return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError(f"port {port} never came up")


@pytest.fixture
def live(tmp_path: Path):  # noqa: ANN201
    sec = tmp_path / "secrets"
    sec.mkdir()
    pepper, token = secrets.token_hex(8), "pcb_" + secrets.token_hex(8)
    (sec / "builder_token_pepper").write_text(pepper)
    for n in ("k1", "k2"):
        (sec / n).write_text(secrets.token_hex(8))
    write_state(tmp_path / "state.json", pepper, token)
    cfg = tmp_path / "gw.yaml"
    cfg.write_text(
        f"""
secrets_dir: {sec}
state_file: {tmp_path / 'state.json'}
usage_log: {tmp_path / 'usage.jsonl'}
policy: {{tiers: [[primary], [fallback]], allowed_models: ["*"], cooldown_seconds: 60}}
upstreams:
  - {{id: primary, type: anthropic, base_url: "http://127.0.0.1:{P_PRIMARY}", credential_ref: k1}}
  - {{id: fallback, type: anthropic, base_url: "http://127.0.0.1:{P_FALLBACK}", credential_ref: k2}}
"""
    )
    py = sys.executable
    procs = {
        "primary": subprocess.Popen([py, "-m", "mocks.anthropic_mock", "--port", str(P_PRIMARY), "--name", "primary", "--key-file", str(sec / "k1"), "--chunk-delay", "0.3"], cwd=SPIKE),
        "fallback": subprocess.Popen([py, "-m", "mocks.anthropic_mock", "--port", str(P_FALLBACK), "--name", "fallback", "--key-file", str(sec / "k2"), "--chunk-delay", "0.05"], cwd=SPIKE),
        "gw": subprocess.Popen([py, "-m", "uvicorn", "gateway.app:app", "--host", "127.0.0.1", "--port", str(P_GW), "--log-level", "warning"],
                               cwd=SPIKE, env=dict(os.environ, PC_GATEWAY_CONFIG=str(cfg))),
    }
    for p in (P_PRIMARY, P_FALLBACK, P_GW):
        _wait(p)
    yield procs, token, tmp_path
    for p in procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
            p.wait(5)


def _events(raw: bytes) -> list[str | None]:
    return [e.event for e in SSEParser().feed(raw)]


def test_primary_killed_before_request_fails_over_invisibly(live) -> None:  # noqa: ANN001
    procs, token, tmp = live
    procs["primary"].kill()
    procs["primary"].wait()
    r = httpx.post(f"http://127.0.0.1:{P_GW}/v1/messages", json=msg_body("hello"), headers={"x-api-key": token}, timeout=30)
    assert r.status_code == 200
    assert _events(r.content)[-1] == "message_stop"
    usage = [u for u in map(json.loads, (tmp / "usage.jsonl").read_text().splitlines()) if u["path"] == "/v1/messages"]
    assert usage[-1]["upstream"] == "fallback" and usage[-1]["attempts"][0].startswith("primary:transport")


def test_primary_killed_mid_stream_then_next_request_on_fallback(live) -> None:  # noqa: ANN001
    procs, token, tmp = live
    url = f"http://127.0.0.1:{P_GW}/v1/messages"
    body = msg_body("MOCK:WRITE path=/tmp/never.txt content=" + "x" * 200)
    chunks = []
    with httpx.stream("POST", url, json=body, headers={"x-api-key": token}, timeout=30) as r:
        assert r.status_code == 200
        for i, chunk in enumerate(r.iter_raw()):
            chunks.append(chunk)
            if i == 2:
                procs["primary"].kill()  # switch the primary off mid-response
    evs = _events(b"".join(chunks))
    assert evs[-1] == "error"  # the API's own mid-stream error: Claude Code retries it
    r2 = httpx.post(url, json=msg_body("hello again"), headers={"x-api-key": token}, timeout=30)
    assert r2.status_code == 200 and _events(r2.content)[-1] == "message_stop"
    usage = [u for u in map(json.loads, (tmp / "usage.jsonl").read_text().splitlines()) if u["path"] == "/v1/messages"]
    assert usage[0]["outcome"].startswith("upstream_dropped_mid_stream")
    assert usage[1]["upstream"] == "fallback"
