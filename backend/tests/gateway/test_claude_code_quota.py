"""What the builder reads inside the real Claude Code CLI when the gateway refuses (E06.S3.T4,
GW-02, ADR-002 error matrix): team quota reached, spend cap, rate limited (with when to try
again), suspended, event closed, not open yet. Each appears at once, from one request, with
no retries; and a short rate limit with ``x-should-retry: true`` is waited out by Claude Code
itself and the prompt succeeds.

Sealed like ``test_claude_code_cli.py``: a clean environment, a throwaway HOME and
CLAUDE_CONFIG_DIR per builder, ``HTTP(S)_PROXY`` at an egress trap that must stay empty, and
only fake keys and tokens generated per run. Skipped without ``claude`` (or with
``PC_SKIP_CLAUDE_CLI=1``). Ports come from this story's block (59490-59499).
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx2 as httpx
import pytest

from tests.gateway.fakes.quota_gateway import SITUATIONS
from tests.gateway.test_claude_code_cli import _wait_for

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
PORT_RANGE = range(59490, 59500)

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="the Claude Code CLI is not installed (or PC_SKIP_CLAUDE_CLI is set)",
)


def _free_ports(count: int) -> list[int]:
    import socket

    found: list[int] = []
    for port in PORT_RANGE:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        found.append(port)
        if len(found) == count:
            return found
    raise RuntimeError("no free ports left in 59490-59499")


@dataclass
class Matrix:
    run: Path
    gateway: int
    retrying_gateway: int
    trap: int
    tokens: dict[str, str]
    trap_log: Path
    upstream_log: Path

    def claude(
        self, situation: str, prompt: str, *, gateway: int | None = None
    ) -> tuple[subprocess.CompletedProcess[str], float]:
        assert CLAUDE is not None
        home = self.run / "devices" / situation
        config = home / ".claude"
        config.mkdir(parents=True, exist_ok=True)
        helper = home / "token_helper.sh"
        helper.write_text(f"#!/bin/sh\nprintf '%s\\n' '{self.tokens[situation]}'\n")
        helper.chmod(0o700)
        (config / "settings.json").write_text(json.dumps({"apiKeyHelper": str(helper)}))
        trap = f"http://127.0.0.1:{self.trap}"
        env = {
            "HOME": str(home),
            "PATH": f"{Path(CLAUDE).resolve().parent}:/usr/local/bin:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CONFIG_DIR": str(config),
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{gateway or self.gateway}",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
        started = time.monotonic()
        result = subprocess.run(  # noqa: S603 - our own argv, no shell
            [CLAUDE, "-p", prompt, "--output-format", "stream-json", "--verbose"],
            cwd=home,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        return result, time.monotonic() - started


@pytest.fixture(scope="module")
def matrix(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Matrix]:
    run = tmp_path_factory.mktemp("claude-quota")
    (run / "logs").mkdir()
    key = "sk-ant-fake-" + secrets.token_hex(16)
    (run / "pool_key").write_text(key)
    tokens = {s: "pcb_" + secrets.token_urlsafe(18) for s in SITUATIONS}
    (run / "tokens.json").write_text(json.dumps(tokens))
    gateway, retrying, upstream, trap = _free_ports(4)
    m = Matrix(
        run=run,
        gateway=gateway,
        retrying_gateway=retrying,
        trap=trap,
        tokens=tokens,
        trap_log=run / "logs" / "trap.jsonl",
        upstream_log=run / "logs" / "upstream.jsonl",
    )
    base_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC", "PATHCREATORS"))},
        "PATHCREATORS_SECRETS_DIR": str(run / "no-secrets"),
        "PATHCREATORS_ENVIRONMENT": "test",
        "PATHCREATORS_LOG_JSON": "true",
    }
    py = [sys.executable, "-m"]
    gateway_args = [
        "--upstream-url", f"http://127.0.0.1:{upstream}",
        "--key-file", str(run / "pool_key"),
        "--tokens-file", str(run / "tokens.json"),
    ]  # fmt: skip
    commands = {
        upstream: ([*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(upstream),
                    "--key-file", str(run / "pool_key"), "--log", str(m.upstream_log)], {}),
        trap: ([*py, "tests.gateway.fakes.egress_trap", "--port", str(trap),
                "--log", str(m.trap_log)], {}),
        # Rate limits shown at once (the message under test) ...
        gateway: ([*py, "tests.gateway.fakes.quota_gateway", "--port", str(gateway),
                   *gateway_args], {"PATHCREATORS_QUOTA_RATE_LIMIT_CLIENT_RETRY": "false"}),
        # ... and the default: Claude Code waits them out.
        retrying: ([*py, "tests.gateway.fakes.quota_gateway", "--port", str(retrying),
                    *gateway_args], {}),
    }  # fmt: skip
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for port, (argv, extra) in commands.items():
            log = run / "logs" / f"{port}.log"
            with log.open("wb") as out:
                proc = subprocess.Popen(  # noqa: S603
                    argv, cwd=BACKEND, env={**base_env, **extra}, stdout=out,
                    stderr=subprocess.STDOUT,
                )  # fmt: skip
            procs.append(proc)
            _wait_for(port, proc, log)
        yield m
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def _result(stdout: str) -> dict[str, object]:
    events = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
    found = [e for e in events if e.get("type") == "result"]
    assert found, stdout[-2000:]
    result: dict[str, object] = found[-1]
    return result


def _gateway_requests(m: Matrix, port: int) -> int:
    log = (m.run / "logs" / f"{port}.log").read_text()
    return log.count('"event": "gateway.request"')


SHOWN = {
    "quota": "PathCreators: team quota reached. Your team has used all of its AI budget for "
    "Build Night Beirut",
    "spend_cap": "PathCreators: team quota reached. Your team has reached the spend cap",
    "rate": "PathCreators: your team is sending AI requests too fast (all builders together). "
    "Try again in 60 seconds.",
    "suspended": "PathCreators: your team's AI access is paused by the event team.",
    "closed": "PathCreators: event closed. The build window for Build Night Beirut has ended",
    "not_open": "PathCreators: the build window for Build Night Beirut has not opened yet.",
}


@pytest.mark.parametrize("situation", list(SHOWN))
def test_claude_code_shows_the_refusal_at_once(matrix: Matrix, situation: str) -> None:
    if situation == "rate":
        # Use up the team's one-request bucket, as a teammate's request would.
        warm = httpx.post(
            f"http://127.0.0.1:{matrix.gateway}/v1/messages",
            json={"model": "claude-sonnet-4-5", "max_tokens": 5, "stream": False,
                  "messages": [{"role": "user", "content": "hi"}]},
            headers={"x-api-key": matrix.tokens["rate"]},
            timeout=15,
        )  # fmt: skip
        assert warm.status_code == 200, warm.text
    before = _gateway_requests(matrix, matrix.gateway)
    result, seconds = matrix.claude(situation, "hello")
    outcome = _result(result.stdout)
    assert outcome.get("is_error") is True, result.stdout[-2000:]
    text = str(outcome.get("result", ""))
    assert "Request rejected (429)" in text, text
    assert SHOWN[situation] in text, text
    assert seconds < 30, f"took {seconds:.0f} s: Claude Code must not retry a refusal"
    assert _gateway_requests(matrix, matrix.gateway) - before == 1, "one request, no retries"


def test_claude_code_waits_out_a_short_rate_limit_by_itself(matrix: Matrix) -> None:
    """Default policy: rate limits carry retry-after and x-should-retry: true, so a burst is
    smoothed instead of failing the builder's turn."""
    gw = matrix.retrying_gateway
    warm = httpx.post(
        f"http://127.0.0.1:{gw}/v1/messages",
        json={"model": "claude-sonnet-4-5", "max_tokens": 5, "stream": False,
              "messages": [{"role": "user", "content": "hi"}]},
        headers={"x-api-key": matrix.tokens["smoothed"]},
        timeout=15,
    )  # fmt: skip
    assert warm.status_code == 200
    result, _ = matrix.claude("smoothed", "hello", gateway=gw)
    outcome = _result(result.stdout)
    assert outcome.get("is_error") is False, result.stdout[-2000:]
    assert "Mock upstream reply" in str(outcome.get("result", ""))
    log = (matrix.run / "logs" / f"{gw}.log").read_text()
    assert "denied:rate_limited" in log, "the first try was rate limited, then retried"


def test_a_healthy_team_is_served_and_nothing_left_the_machine(matrix: Matrix) -> None:
    result, _ = matrix.claude("ok", "hello")
    assert _result(result.stdout).get("is_error") is False, result.stdout[-2000:]
    assert matrix.trap_log.read_text() == "", "Claude Code tried to reach the internet"
