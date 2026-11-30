"""The E10.S1 demo with the real Claude Code CLI (E10.S1.T1-T5): ask for checkout-screen
inspiration and see the results; exhaust the design quota and see a clear message.

On free ports, as processes: the real gateway app (``demo_gateway.py``) with the design
gateway's real Mobbin client pointed at the fake Mobbin (a key generated for this run), the
fake Anthropic API scripted to call the MCP tool (``MOCK:MCP``), and an egress trap that
must stay empty. Claude Code is registered with the design gateway the way ``creator setup``
does it: ``claude mcp add-json`` (user scope) with ``type: http`` and the **built** ``creator``'s
``mcp-headers`` as the ``headersHelper`` (``creator token`` as the ``apiKeyHelper``). So the demo
proves the chain Claude Code → ``creator mcp-headers`` (which checks that Claude Code is
connecting to the design gateway) → the token from Creator's store → the gateway. The token is
never in Claude Code's config.

Sealed like ``tests/gateway/test_claude_code_cli.py``: a clean environment and a throwaway
HOME / CLAUDE_CONFIG_DIR per device, proxies at the trap, only fake keys and tokens. Skipped
without ``claude`` (or with ``PC_SKIP_CLAUDE_CLI=1``).
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests import creator_folders
from tests.ports import free_ports, wait_for_port

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
GO = shutil.which("go")
SERVER = "pathcreators"
TOOL = f"mcp__{SERVER}__search_screens"

pytestmark = pytest.mark.skipif(
    CLAUDE is None or GO is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="the Claude Code CLI or Go is not installed (or PC_SKIP_CLAUDE_CLI is set)",
)


@dataclass
class Demo:
    run: Path
    creator: Path
    gateway: int
    trap: int
    tokens: dict[str, str]
    mobbin_log: Path
    trap_log: Path

    def env(self, device: str) -> dict[str, str]:
        assert CLAUDE is not None
        home = self.run / "devices" / device
        trap = f"http://127.0.0.1:{self.trap}"
        return {
            "HOME": str(home),
            "PATH": f"{Path(CLAUDE).resolve().parent}:/usr/local/bin:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CONFIG_DIR": str(home / ".claude"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "PATHCREATORS_URL": self.server,
            "CREATOR_CREDENTIAL_STORE": "file",  # never the developer's real keyring
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.gateway}",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            # The scripted model calls the tool directly; a real model first loads a deferred
            # MCP tool with ToolSearch, which the mock doesn't play.
            "ENABLE_TOOL_SEARCH": "false",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }

    @property
    def server(self) -> str:
        return f"http://127.0.0.1:{self.gateway}"  # PathCreators' address (only for Creator)

    @property
    def design_url(self) -> str:
        return f"http://127.0.0.1:{self.gateway}/design/mcp"

    def creator_cmd(self, device: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        home = self.run / "devices" / device
        return subprocess.run(  # noqa: S603 - our own argv, no shell
            [str(self.creator), *args], cwd=home, env={**self.env(device), **env},
            capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip

    def device(self, name: str) -> None:
        """A builder's computer after sign-in and ``creator setup``: Creator holds the token
        (its file store, as ``creator login`` leaves it); Claude Code runs ``creator token``
        and ``creator mcp-headers``."""
        assert CLAUDE is not None
        home = self.run / "devices" / name
        config = home / ".claude"
        config.mkdir(parents=True, exist_ok=True)
        store = creator_folders.config_dir(home)
        store.mkdir(parents=True, mode=0o700)
        credential = {
            "server": self.server,
            "token": self.tokens[name],
            "expires_at": "2099-01-01T00:00:00Z",
            "access_ends_at": "2099-01-01T00:00:00Z",
            "signed_in_at": "2026-01-01T00:00:00Z",
            "builder": "Maya",
            "team_id": str(uuid.uuid4()),
            "team": "Lamplight",
            "event_id": str(uuid.uuid4()),
            "event": "Build Night Beirut",
        }
        (store / "credentials.json").write_text(json.dumps({self.server: json.dumps(credential)}))
        (store / "credentials.json").chmod(0o600)
        # The gateway as setup would have it from the server (here: the local override).
        overridden = self.creator_cmd(name, "config", "gateway", self.server)
        assert overridden.returncode == 0, overridden.stdout + overridden.stderr
        # The helper only hands the token to the design gateway Claude Code names.
        ok = self.creator_cmd(name, "mcp-headers", CLAUDE_CODE_MCP_SERVER_URL=self.design_url)
        assert ok.returncode == 0, ok.stderr
        assert json.loads(ok.stdout) == {"Authorization": f"Bearer {self.tokens[name]}"}
        other = self.creator_cmd(
            name, "mcp-headers", CLAUDE_CODE_MCP_SERVER_URL="https://evil.example/mcp"
        )
        assert other.returncode == 1, other.stdout
        assert self.tokens[name] not in other.stdout + other.stderr
        (config / "settings.json").write_text(json.dumps({"apiKeyHelper": f"{self.creator} token"}))
        server = {
            "type": "http",
            "url": self.design_url,
            "headersHelper": f"{self.creator} mcp-headers",
        }
        added = subprocess.run(  # noqa: S603 - our own argv, no shell
            [CLAUDE, "mcp", "add-json", "--scope", "user", SERVER, json.dumps(server)],
            cwd=home, env=self.env(name), capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip
        assert added.returncode == 0, added.stdout + added.stderr
        stored = (config / ".claude.json").read_text()
        assert self.tokens[name] not in stored, "the token is not stored in Claude Code's config"

    def claude(self, device: str, prompt: str) -> subprocess.CompletedProcess[str]:
        assert CLAUDE is not None
        home = self.run / "devices" / device
        return subprocess.run(  # noqa: S603 - our own argv, no shell
            [CLAUDE, "-p", prompt, "--output-format", "stream-json", "--verbose",
             "--allowedTools", TOOL],
            cwd=home, env=self.env(device), capture_output=True, text=True, timeout=180,
            check=False,
        )  # fmt: skip

    def mcp_list(self, device: str) -> str:
        assert CLAUDE is not None
        home = self.run / "devices" / device
        listed = subprocess.run(  # noqa: S603
            [CLAUDE, "mcp", "list"], cwd=home, env=self.env(device), capture_output=True,
            text=True, timeout=90, check=False,
        )  # fmt: skip
        return listed.stdout + listed.stderr


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("claude-design")
    for sub in ("logs", "secrets", "devices"):
        (run / sub).mkdir()
    creator = run / "creator"
    subprocess.run(  # noqa: S603 - our own argv, no shell
        [GO or "go", "build", "-o", str(creator), "."], cwd=REPO / "cli", check=True, timeout=300
    )
    pool_key = "sk-ant-fake-" + secrets.token_hex(16)
    (run / "pool_key").write_text(pool_key)
    tokens = {name: "pcb_" + secrets.token_urlsafe(18) for name in ("maya", "quota")}
    (run / "tokens.json").write_text(json.dumps(tokens))
    gateway, upstream, mobbin, trap = free_ports(4)
    d = Demo(
        run=run,
        creator=creator,
        gateway=gateway,
        trap=trap,
        tokens=tokens,
        mobbin_log=run / "logs" / "mobbin.jsonl",
        trap_log=run / "logs" / "trap.jsonl",
    )
    base_env = {
        **{
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("ANTHROPIC", "PATHCREATORS", "MOBBIN"))
        },
        "PATHCREATORS_ENVIRONMENT": "test",
        "PATHCREATORS_LOG_JSON": "true",
    }
    py = [sys.executable, "-m"]
    commands: dict[int, tuple[list[str], dict[str, str]]] = {
        upstream: ([*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(upstream),
                    "--key-file", str(run / "pool_key"),
                    "--log", str(run / "logs" / "upstream.jsonl")], {}),
        trap: ([*py, "tests.gateway.fakes.egress_trap", "--port", str(trap),
                "--log", str(d.trap_log)], {}),
        mobbin: ([*py, "tests.fakes.mobbin", "--port", str(mobbin),
                  "--secrets-dir", str(run / "secrets"), "--log", str(d.mobbin_log)], {}),
        gateway: ([*py, "tests.design_gateway.demo_gateway", "--port", str(gateway),
                   "--upstream-url", f"http://127.0.0.1:{upstream}",
                   "--key-file", str(run / "pool_key"),
                   "--tokens-file", str(run / "tokens.json"), "--design-quota", "1"],
                  {"PATHCREATORS_SECRETS_DIR": str(run / "secrets"),
                   "PATHCREATORS_MOBBIN_MODE": "real",
                   "PATHCREATORS_MOBBIN_API_URL": f"http://127.0.0.1:{mobbin}"}),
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
            wait_for_port(port, proc, log, timeout=30)
        for name in tokens:
            d.device(name)
        yield d
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def _events(stdout: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]


def _tool_results(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found = []
    for event in events:
        if event.get("type") != "user":
            continue
        for block in event.get("message", {}).get("content", []):
            if isinstance(block, dict) and block.get("type") == "tool_result":
                found.append(block)
    return found


def _text(block: dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if b.get("type") == "text")


def _result(events: list[dict[str, Any]]) -> dict[str, Any]:
    (result,) = [e for e in events if e.get("type") == "result"][-1:]
    return result


def test_claude_code_connects_to_the_design_gateway(demo: Demo) -> None:
    listed = demo.mcp_list("maya")
    assert SERVER in listed, listed
    assert "Connected" in listed, listed


def test_maya_asks_for_checkout_inspiration_and_sees_results(demo: Demo) -> None:
    run = demo.claude("maya", f"Show me checkout inspiration. MOCK:MCP tool={TOOL} query=checkout")
    events = _events(run.stdout)
    init = next(e for e in events if e.get("type") == "system" and e.get("subtype") == "init")
    servers = {s["name"]: s["status"] for s in init.get("mcp_servers", [])}
    assert servers.get(SERVER) == "connected", init.get("mcp_servers")
    assert TOOL in init.get("tools", [])
    (block,) = _tool_results(events)
    assert not block.get("is_error"), block
    text = _text(block)
    assert text.startswith('Mobbin screens for "checkout" (web, 6 results)'), text
    assert "Checkout screen 1" in text
    images = [b for b in block.get("content", []) if isinstance(b, dict) and b["type"] == "image"]
    assert images, "Claude sees the first screens"
    answer = _result(events)
    assert answer.get("is_error") is False, answer
    assert "Checkout screen 1" in str(answer.get("result")), answer
    searches = [json.loads(line) for line in demo.mobbin_log.read_text().splitlines()]
    assert any(s["path"] == "/v1/screens/search" and s["key_sha256"] for s in searches)


def test_the_design_quota_runs_out_with_a_clear_message(demo: Demo) -> None:
    prompt = f"Find a checkout screen. MOCK:MCP tool={TOOL} query=checkout"
    first = _events(demo.claude("quota", prompt).stdout)
    assert not _tool_results(first)[0].get("is_error")
    second = _events(demo.claude("quota", prompt).stdout)
    (block,) = _tool_results(second)
    assert block.get("is_error") is True, block
    message = _text(block)
    assert "PathCreators: design quota reached. Your team has used all 1 of its design" in message
    assert "ask an organiser at the help desk" in message
    assert "design quota reached" in str(_result(second).get("result"))


def test_nothing_left_the_machine(demo: Demo) -> None:
    assert not demo.trap_log.exists() or demo.trap_log.read_text() == ""
