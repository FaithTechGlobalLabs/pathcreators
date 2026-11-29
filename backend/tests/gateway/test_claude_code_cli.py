"""The real Claude Code CLI through the real gateway process, against the fake Anthropic API.

The E06.S2 demo without Maya: Claude Code, configured only with the gateway URL and an
``apiKeyHelper`` that prints a builder token, streams answers and runs tools (Write, Bash,
Read, Edit) across a multi-turn session. Sealed off like the E02.S1 spike:

* a clean environment (no ``ANTHROPIC_*`` or cloud variables inherited), a throwaway
  ``HOME`` and ``CLAUDE_CONFIG_DIR``;
* ``HTTPS_PROXY``/``HTTP_PROXY`` point at an egress trap that logs and refuses anything not
  bound for 127.0.0.1, and the test requires it to stay empty: no outbound model traffic;
* only fake keys, generated per run. No real key is read or needed.

Known limit: the sealing relies on the clean environment and the proxy variables. A process
that ignored ``HTTPS_PROXY`` could still reach the network; running the CLI in its own network
namespace (``unshare -n`` / a container with ``--network none`` plus the loopback services)
would close that gap. Not done here (review note, accepted for now).

Skipped when ``claude`` is not installed (CI); set ``PC_CLAUDE_BIN`` to pick a binary, or
``PC_SKIP_CLAUDE_CLI=1`` to skip. Ports come from this story's block (59210-59239).
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
PORT_RANGE = range(59210, 59240)

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="the Claude Code CLI is not installed (or PC_SKIP_CLAUDE_CLI is set)",
)


def _free_ports(count: int) -> list[int]:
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
    raise RuntimeError("no free ports left in 59210-59239")


def _wait_for(port: int, proc: subprocess.Popen[bytes], log: Path) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"process on {port} exited:\n{log.read_text()[-2000:]}")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError(f"nothing listening on {port}")


@dataclass
class Stack:
    run: Path
    gateway_port: int
    trap_port: int
    token: str
    pool_key: str
    upstream_log: Path
    trap_log: Path
    gateway_log: Path

    def claude(self, box: str, prompt: str, *tools: str) -> subprocess.CompletedProcess[str]:
        assert CLAUDE is not None
        work = self.run / "work" / box
        work.mkdir(parents=True, exist_ok=True)
        trap = f"http://127.0.0.1:{self.trap_port}"
        env = {
            "HOME": str(self.run / "home"),
            "PATH": f"{Path(CLAUDE).resolve().parent}:/usr/local/bin:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CONFIG_DIR": str(self.run / "claude-config"),
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.gateway_port}",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
        args = [CLAUDE, "-p", prompt, "--output-format", "stream-json", "--verbose"]
        args += ["--include-partial-messages", "--allowedTools", *tools]
        return subprocess.run(  # noqa: S603 - our own argv, no shell
            args, cwd=work, env=env, capture_output=True, text=True, timeout=180, check=False
        )


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    run = tmp_path_factory.mktemp("claude-cli")
    for sub in ("home", "claude-config", "device", "secrets", "logs", "work"):
        (run / sub).mkdir()
    pool_key = "sk-ant-fake-" + secrets.token_hex(16)  # a fake upstream key, this run only
    token = "pcb_" + secrets.token_urlsafe(18)  # a stub builder token, this run only
    (run / "secrets" / "pool_key").write_text(pool_key)
    (run / "device" / "builder_token").write_text(token)
    helper = run / "device" / "token_helper.sh"
    helper.write_text(f"#!/bin/sh\ncat '{run / 'device' / 'builder_token'}'\n")
    helper.chmod(0o700)
    (run / "claude-config" / "settings.json").write_text(json.dumps({"apiKeyHelper": str(helper)}))

    gateway_port, upstream_port, trap_port = _free_ports(3)
    logs = run / "logs"
    stack = Stack(
        run=run,
        gateway_port=gateway_port,
        trap_port=trap_port,
        token=token,
        pool_key=pool_key,
        upstream_log=logs / "upstream.jsonl",
        trap_log=logs / "trap.jsonl",
        gateway_log=logs / "gateway.log",
    )
    py = [sys.executable, "-m"]
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC", "PATHCREATORS"))},
        "PATHCREATORS_SECRETS_DIR": str(run / "secrets"),
        "PATHCREATORS_ENVIRONMENT": "test",
        "PATHCREATORS_LOG_JSON": "true",
    }
    commands = {
        upstream_port: [
            *py,
            "tests.gateway.fakes.anthropic_upstream",
            "--port",
            str(upstream_port),
            "--key-file",
            str(run / "secrets" / "pool_key"),
            "--log",
            str(stack.upstream_log),
        ],
        trap_port: [
            *py,
            "tests.gateway.fakes.egress_trap",
            "--port",
            str(trap_port),
            "--log",
            str(stack.trap_log),
        ],
        gateway_port: [
            *py,
            "tests.gateway.fakes.demo_gateway",
            "--port",
            str(gateway_port),
            "--upstream-url",
            f"http://127.0.0.1:{upstream_port}",
            "--key-file",
            str(run / "secrets" / "pool_key"),
            "--token-file",
            str(run / "device" / "builder_token"),
        ],
    }
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for port, argv in commands.items():
            log = stack.gateway_log if port == gateway_port else logs / f"{port}.log"
            with log.open("wb") as out:
                proc = subprocess.Popen(  # noqa: S603
                    argv, cwd=BACKEND, env=env, stdout=out, stderr=subprocess.STDOUT
                )
            procs.append(proc)
            _wait_for(port, proc, log)
        yield stack
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def _stream_events(stdout: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]


def _upstream_requests(stack: Stack) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stack.upstream_log.read_text().splitlines()]


def _fingerprint(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode()).hexdigest()[:16]


def test_claude_code_streams_and_writes_a_file(stack: Stack) -> None:
    target = stack.run / "work" / "write" / "hello.txt"
    result = stack.claude("write", f"MOCK:WRITE path={target} content=hi from the gateway", "Write")
    assert result.returncode == 0, result.stderr[-2000:]
    assert target.read_text() == "hi from the gateway\n"
    events = _stream_events(result.stdout)
    deltas = [
        e
        for e in events
        if e.get("type") == "stream_event"
        and isinstance(e.get("event"), dict)
        and e["event"].get("type") == "content_block_delta"
    ]
    assert len(deltas) > 3, "the answer streamed in pieces"
    assert events[-1].get("type") == "result"
    assert events[-1].get("is_error") is False


def test_claude_code_runs_a_multi_step_build_task(stack: Stack) -> None:
    """Write, Bash, Read, Edit, Bash across six model turns (tool use + a longer session)."""
    work = stack.run / "work" / "build"
    result = stack.claude("build", f"MOCK:BUILD dir={work}", "Write", "Bash", "Read", "Edit")
    assert result.returncode == 0, result.stderr[-2000:]
    assert "Welcome to the build." in (work / "hello.py").read_text()
    assert "BUILD-TASK-COMPLETE" in result.stdout
    assert "BUILD-TASK-OK" in result.stdout  # the edited file really ran


def test_upstream_saw_only_the_pool_key_and_nothing_left_the_machine(stack: Stack) -> None:
    """GW-04 / NFR-01: the device sends its builder token; the upstream only ever sees the
    pool key; the device's config holds no upstream credential; no outbound traffic."""
    requests = _upstream_requests(stack)
    assert len(requests) >= 7
    assert {r["x_api_key_sha256"] for r in requests} == {_fingerprint(stack.pool_key)}
    assert not any(r["authorization_present"] for r in requests)
    assert any("anthropic-version" in r["headers"] for r in requests)

    device_files = [
        p for d in ("home", "claude-config", "device") for p in (stack.run / d).rglob("*")
    ]
    for path in device_files:
        if path.is_file():
            assert stack.pool_key not in path.read_text(errors="ignore"), path

    assert stack.trap_log.read_text() == "", "Claude Code tried to reach the internet"


def test_the_gateway_logged_metadata_but_no_prompt_or_answer(stack: Stack) -> None:
    """T5 with real Claude Code traffic: the prompts (MOCK:... directives, file contents,
    tool results) and the answers never reach the gateway's log."""
    log = stack.gateway_log.read_text()
    assert '"event": "gateway.request"' in log
    for content in ("MOCK:", "hi from the gateway", "BUILD-TASK", "Welcome to the build", "greet("):
        assert content not in log, content
    assert stack.token not in log
    assert stack.pool_key not in log
