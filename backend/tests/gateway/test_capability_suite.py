"""T6: the capability test, a scripted Claude Code build task per upstream type, run with the
**real Claude Code CLI** against mock upstreams of each type (GW-15, ADR-008).

Each run goes through ``captest.run_capability_test``, the same code the operator command uses:
a private copy of the production gateway holding only the upstream under test, Claude Code in a
sealed environment (throwaway HOME and config, ``HTTP(S)_PROXY`` at an egress trap that must
stay empty), the task checked on disk. A weak model that never calls a tool fails, and so does
one whose streams break.

Skipped when ``claude`` is not installed (CI); ``PC_SKIP_CLAUDE_CLI=1`` skips too. The trap port
comes from this story's block (59660-59699).
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from pathcreators.gateway.providers.captest import CapabilityResult, run_capability_test
from tests.gateway.routing_support import World, make_world

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
PORTS = range(59670, 59680)

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="the Claude Code CLI is not installed (or PC_SKIP_CLAUDE_CLI is set)",
)


def _free_port() -> int:
    for port in PORTS:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port left in 59670-59679")


@pytest.fixture(scope="module")
def trap(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[dict[str, str], Path]]:
    log = tmp_path_factory.mktemp("trap") / "trap.jsonl"
    log.touch()
    port = _free_port()
    proc = subprocess.Popen(  # noqa: S603 - our own argv
        [
            sys.executable,
            "-m",
            "tests.gateway.fakes.egress_trap",
            "--port",
            str(port),
            "--log",
            str(log),
        ],
        cwd=BACKEND,
    )
    url = f"http://127.0.0.1:{port}"
    env = {
        "HTTPS_PROXY": url,
        "HTTP_PROXY": url,
        "https_proxy": url,
        "http_proxy": url,
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    }
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            import time

            time.sleep(0.05)
        yield env, log
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def _run(world: World, name: str, trap: tuple[dict[str, str], Path]) -> CapabilityResult:
    assert CLAUDE is not None
    return await run_capability_test(
        world.specs[name],
        world.credentials,
        claude=CLAUDE,
        task="mock",
        time_limit=240,
        extra_env=trap[0],
        http_client=world.http_client,
    )


@pytest.mark.parametrize("name", ["key-a", "bedrock-1", "vertex-1", "oss-1"])
async def test_the_build_task_passes_on_every_upstream_type(
    name: str, trap: tuple[dict[str, str], Path]
) -> None:
    world = make_world()
    result = await _run(world, name, trap)
    assert result.passed, result.row()
    tools = result.results["tools"]
    assert tools.get("Write", 0) >= 1
    assert tools.get("Bash", 0) >= 2
    assert tools.get("Read", 0) >= 1
    assert tools.get("Edit", 0) >= 1
    assert result.results["stream_deltas"] > 0
    assert result.results["outcomes"] == ["ok"]
    assert result.claude_code_version != "unknown"
    assert trap[1].read_text() == "", "Claude Code tried to reach the internet"


async def test_a_model_that_never_calls_tools_fails(trap: tuple[dict[str, str], Path]) -> None:
    world = make_world()
    world.oss.mode = "no_tools"
    result = await _run(world, "oss-1", trap)
    assert not result.passed
    assert "Claude Code never used Write" in result.failures
    assert "the edited hello.py does not return the expected greeting" in result.failures


async def test_a_provider_whose_streams_break_fails(trap: tuple[dict[str, str], Path]) -> None:
    world = make_world()
    world.oss.mode = "bad_json"
    result = await _run(world, "oss-1", trap)
    assert not result.passed
    assert any("did not complete" in f for f in result.failures), result.failures


def test_judging_requires_reported_usage() -> None:
    from pathcreators.gateway.providers.captest import judge
    from pathcreators.gateway.proxy.usage import UsageRecord

    world = make_world()
    record = UsageRecord(route="/v1/messages", started_at=0.0, upstream="oss-1", outcome="ok")
    record.output_estimated = True
    counts = {
        "tools": {"Write": 1, "Bash": 2, "Read": 1, "Edit": 1},
        "stream_deltas": 5,
        "is_error": False,
        "completed": True,
    }
    failures = judge(world.specs["oss-1"], counts, [record], on_disk=True)
    assert failures == ["the provider reported no token usage (it would be charged on estimates)"]


async def test_mapped_models_are_tested_one_by_one() -> None:
    from dataclasses import replace

    from pathcreators.gateway.providers.captest import DEFAULT_MODEL, models_to_test

    world = make_world()
    oss = replace(
        world.specs["oss-1"],
        model_map={"*": "coder-a", "claude-opus-5-5": "coder-b", "claude-haiku-*": "coder-a"},
    )
    assert models_to_test(oss) == [DEFAULT_MODEL, "claude-opus-5-5"]
