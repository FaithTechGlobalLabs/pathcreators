"""The GW-15 capability test: a scripted Claude Code build task through one upstream.

Runs the **real Claude Code CLI** against a private, in-process copy of the gateway whose pool
holds only the upstream under test, then checks the result on disk and in the gateway's usage
records. An other provider may serve an event only once a passing result for its current
configuration **and for the model it would serve** is stored (``domain/upstreams/routing.py``).
Without ``--model`` the command runs once per distinct model in the upstream's ``model_map``,
and stores each result with the fingerprint of the configuration actually tested::

    cd backend
    uv run python -m pathcreators.gateway.providers.captest oss-coder-1
    uv run python -m pathcreators.gateway.providers.captest oss-coder-1 --model claude-sonnet-4-5

The task (``REAL_TASK``): write ``hello.py``, run it, read it, edit it, write and run a test,
report ``BUILD-TASK-COMPLETE``. It passes when Claude Code used Write, Bash, Read and Edit (or
rewrote the file), the edited file really works (checked by importing it here), the session
ended without an error, the answer streamed (if the upstream streams), and every model request
was served, complete, by the upstream under test.

``--task mock`` sends the scripted-mock directive instead (``MOCK:BUILD``), for local mock
upstreams (tests, demos): it proves the wiring, not the model. Mock results clear a provider
only outside staging and production.

The session is sealed: throwaway ``HOME`` and Claude Code config, no ``ANTHROPIC_*`` variables
inherited, a one-off builder token that only this private gateway accepts. Nothing but counts
and pass/fail is stored (no prompts, answers or file contents).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2 as httpx
import uvicorn

from pathcreators.domain.upstreams.service import StaticUpstreamSource
from pathcreators.domain.upstreams.spec import UpstreamSpec, UpstreamType
from pathcreators.gateway.providers.base import CredentialResolver
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import Clearance, RoutingPolicy, StaticPolicySource
from pathcreators.gateway.providers.routing import MemoryRoutingVersion
from pathcreators.gateway.proxy.usage import UsageRecord

REAL_TASK = """In the current directory, do exactly this, using your tools:

1. Create `hello.py` with a function `greet(name)` that returns `"Hello, {name}!"`, and a
   `if __name__ == "__main__":` block that prints `greet("PathCreators")`.
2. Run it with `python3 hello.py`.
3. Read `hello.py` back, then edit `greet` so it returns
   `"Hello, {name}! Welcome to the build."`.
4. Create `test_hello.py` that imports `greet`, asserts
   `greet("x") == "Hello, x! Welcome to the build."`, and prints `BUILD-TASK-OK`.
   Run it with `python3 test_hello.py`.
5. When the test passes, reply with the single line `BUILD-TASK-COMPLETE`.
"""
TOOLS = ("Write", "Bash", "Read", "Edit")
EXPECTED_GREETING = "Hello, x! Welcome to the build."
DEFAULT_MODEL = "claude-sonnet-4-5"
DEFAULT_TIMEOUT_SECONDS = 600.0


@dataclass
class CapabilityResult:
    upstream: str
    passed: bool
    task: str
    served_model: str
    claude_code_version: str
    fingerprint: str = ""
    """``UpstreamSpec.fingerprint()`` of the configuration that was actually tested."""
    results: dict[str, Any] = field(default_factory=dict)

    @property
    def failures(self) -> list[str]:
        return list(self.results.get("failures", []))

    def row(self) -> dict[str, Any]:
        return {
            "upstream": self.upstream,
            "passed": self.passed,
            "task": self.task,
            "served_model": self.served_model,
            "claude_code_version": self.claude_code_version,
            "fingerprint": self.fingerprint,
            **self.results,
        }


class _Usage:
    def __init__(self) -> None:
        self.records: list[UsageRecord] = []

    async def record(self, usage: UsageRecord) -> None:
        self.records.append(usage)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def claude_version(claude: str) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - our own argv
            [claude, "--version"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (done.stdout.strip().split() or ["unknown"])[0]


@contextlib.asynccontextmanager
async def private_gateway(
    spec: UpstreamSpec,
    credentials: CredentialResolver,
    token: str,
    usage: _Usage,
    *,
    model: str = DEFAULT_MODEL,
    http_client: Callable[[], httpx.AsyncClient] | None = None,
) -> AsyncIterator[str]:
    """The production gateway app with one upstream, one builder token and no database,
    served on a free loopback port. Yields its base URL."""
    from pathcreators.db.settings import DatabaseSettings
    from pathcreators.gateway.access.pipeline import standard_pipeline
    from pathcreators.gateway.access.stub import StubAccess
    from pathcreators.gateway.app import create_app
    from pathcreators.settings import Environment, get_settings

    stub = StubAccess.with_one_builder(token)
    served = spec.served_model(model)
    policy = RoutingPolicy(
        allowed_models=("*",),
        tiers=((spec.name,),),
        allowed_types=frozenset(UpstreamType),
        # This run is what clears it, for whatever model it serves.
        cleared_providers={spec.name: Clearance(spec.fingerprint(), frozenset({served}))},
    )
    settings = get_settings().model_copy(
        update={"environment": Environment.LOCAL, "redis_url": None}
    )
    app = create_app(
        settings,
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource([replace(spec, enabled=True)]),
        credentials=credentials,
        policies=StaticPolicySource(policy),
        usage=usage,
        health=MemoryHealthStore(),
        http_client=http_client,
        database_settings=DatabaseSettings(database_url=None),
        routing_version=MemoryRoutingVersion(),
    )
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False)
    )
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(200):
            if server.started or task.done():
                break
            await asyncio.sleep(0.05)
        if not server.started:
            raise RuntimeError("the private gateway did not start")
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=15)


def _claude_env(
    run: Path, gateway_url: str, model: str, extra: Mapping[str, str]
) -> dict[str, str]:
    claude_dir = run / "claude-config"
    claude_dir.mkdir(parents=True, exist_ok=True)
    (run / "home").mkdir(exist_ok=True)
    helper = run / "token_helper.sh"
    (claude_dir / "settings.json").write_text(json.dumps({"apiKeyHelper": str(helper)}))
    return {
        "HOME": str(run / "home"),
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "TERM": "dumb",
        "LANG": "C.UTF-8",
        "CLAUDE_CONFIG_DIR": str(claude_dir),
        "ANTHROPIC_BASE_URL": gateway_url,
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_SMALL_FAST_MODEL": model,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        **extra,
    }


def _session_counts(stdout: str) -> dict[str, Any]:
    tools: dict[str, int] = {}
    deltas = 0
    result: dict[str, Any] = {}
    for line in stdout.splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "assistant":
            for block in (event.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    name = str(block.get("name", ""))
                    tools[name] = tools.get(name, 0) + 1
        elif kind == "stream_event":
            inner = event.get("event") or {}
            if isinstance(inner, dict) and inner.get("type") == "content_block_delta":
                deltas += 1
        elif kind == "result":
            result = event
    return {
        "tools": tools,
        "stream_deltas": deltas,
        "turns": result.get("num_turns", 0),
        "is_error": bool(result.get("is_error", True)) if result else True,
        "completed": "BUILD-TASK-COMPLETE" in str(result.get("result", "")),
    }


def _works_on_disk(work: Path) -> bool:
    """Import the edited ``hello.py`` in a fresh interpreter and call it."""
    if not (work / "hello.py").is_file():
        return False
    check = (
        "import sys; sys.path.insert(0, '.'); import hello; "
        f"assert hello.greet('x') == {EXPECTED_GREETING!r}; print('OK')"
    )
    try:
        done = subprocess.run(  # noqa: S603 - our own argv
            [sys.executable, "-I", "-c", check],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0 and done.stdout.strip() == "OK"


def judge(
    spec: UpstreamSpec, counts: Mapping[str, Any], records: Sequence[UsageRecord], on_disk: bool
) -> list[str]:
    """Why the run failed (empty: it passed)."""
    failures: list[str] = []
    tools: Mapping[str, int] = counts["tools"]
    for tool in ("Write", "Bash", "Read"):
        if not tools.get(tool):
            failures.append(f"Claude Code never used {tool}")
    if not tools.get("Edit") and tools.get("Write", 0) < 2:
        failures.append("Claude Code never edited the file")
    if not on_disk:
        failures.append("the edited hello.py does not return the expected greeting")
    if counts["is_error"]:
        failures.append("the Claude Code session ended with an error")
    if not counts["completed"]:
        failures.append("the session did not report BUILD-TASK-COMPLETE")
    if spec.capabilities.streaming and not counts["stream_deltas"]:
        failures.append("no answer streamed")
    messages = [r for r in records if r.route == "/v1/messages"]
    if not messages:
        failures.append("no model request reached the gateway")
    elsewhere = sorted({r.upstream or "(none)" for r in messages if r.upstream != spec.name})
    if elsewhere:
        failures.append(f"requests were served by {', '.join(elsewhere)}")
    broken = sorted({r.outcome for r in messages if r.outcome != "ok"})
    if broken:
        failures.append(f"some model requests did not complete ({', '.join(broken)})")
    if any(r.output_estimated for r in messages):
        failures.append("the provider reported no token usage (it would be charged on estimates)")
    return failures


async def run_capability_test(
    spec: UpstreamSpec,
    credentials: CredentialResolver,
    *,
    claude: str,
    task: str = "real",
    model: str = DEFAULT_MODEL,
    time_limit: float = DEFAULT_TIMEOUT_SECONDS,
    extra_env: Mapping[str, str] | None = None,
    http_client: Callable[[], httpx.AsyncClient] | None = None,
    keep: Path | None = None,
) -> CapabilityResult:
    if task not in ("real", "mock"):
        raise ValueError("task must be 'real' or 'mock'")
    run = Path(tempfile.mkdtemp(prefix="pc-captest-"))
    work = run / "work"
    work.mkdir()
    token = "pcb_" + secrets.token_urlsafe(18)
    (run / "token").write_text(token)
    helper = run / "token_helper.sh"
    helper.write_text(f"#!/bin/sh\ncat '{run / 'token'}'\n")
    helper.chmod(0o700)
    usage = _Usage()
    tested = replace(spec, enabled=True)
    fingerprint = tested.fingerprint()  # before the run: what is tested is what is recorded
    started = time.monotonic()
    stdout = ""
    returncode: int | None = None
    try:
        async with private_gateway(
            tested, credentials, token, usage, model=model, http_client=http_client
        ) as gateway_url:
            env = _claude_env(run, gateway_url, model, extra_env or {})
            prompt = REAL_TASK if task == "real" else f"MOCK:BUILD dir={work}"
            proc = await asyncio.create_subprocess_exec(
                claude,
                "-p",
                prompt,
                "--output-format",
                "stream-json",
                "--verbose",
                "--include-partial-messages",
                "--allowedTools",
                *TOOLS,
                cwd=work,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=time_limit)
                stdout = out.decode(errors="replace")
                returncode = proc.returncode
            except TimeoutError:
                proc.kill()
                await proc.wait()
        counts = _session_counts(stdout)
        on_disk = _works_on_disk(work)
        failures = judge(spec, counts, usage.records, on_disk)
        if returncode is None:
            failures.insert(0, f"Claude Code did not finish within {int(time_limit)} s")
        elif returncode != 0:
            failures.insert(0, f"Claude Code exited with status {returncode}")
        messages = [r for r in usage.records if r.route == "/v1/messages"]
        return CapabilityResult(
            upstream=spec.name,
            passed=not failures,
            task=task,
            served_model=tested.served_model(model),
            claude_code_version=claude_version(claude),
            fingerprint=fingerprint,
            results={
                "tools": counts["tools"],
                "stream_deltas": counts["stream_deltas"],
                "turns": counts["turns"],
                "model_requests": len(messages),
                "outcomes": sorted({r.outcome for r in messages}),
                "level": spec.capabilities.level(),
                "usage": "estimated" if any(r.output_estimated for r in messages) else "reported",
                "duration_s": round(time.monotonic() - started, 1),
                "failures": failures,
            },
        )
    finally:
        if keep is not None:
            shutil.copytree(run, keep, dirs_exist_ok=True)
        shutil.rmtree(run, ignore_errors=True)


def models_to_test(spec: UpstreamSpec) -> list[str]:
    """One requested model per distinct served model in ``model_map`` (``*`` is asked for as
    ``DEFAULT_MODEL``): each mapped model is cleared only by its own passing run."""
    chosen: dict[str, str] = {}
    for requested, served in spec.model_map.items():
        if any(c in requested for c in "*?["):
            requested = DEFAULT_MODEL if requested == "*" else served
        chosen.setdefault(served, requested)
    return list(chosen.values()) or [DEFAULT_MODEL]


async def _main(args: argparse.Namespace) -> int:
    from pathcreators.db.session import Database
    from pathcreators.db.settings import DatabaseSettings
    from pathcreators.domain import audit
    from pathcreators.domain.upstreams.routing import record_capability_test
    from pathcreators.domain.upstreams.service import UpstreamNotFoundError, get_upstream
    from pathcreators.gateway.providers.credentials import StoreCredentialResolver
    from pathcreators.gateway.providers.routing import bump_routing_version
    from pathcreators.security.credentials import CredentialSettings, CredentialStore
    from pathcreators.settings import get_settings

    claude = args.claude or shutil.which("claude")
    if not claude:
        sys.stdout.write("The Claude Code CLI (claude) is not on PATH; pass --claude.\n")
        return 2
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    try:
        async with database.session() as db:
            try:
                row = await get_upstream(db, args.upstream)
            except UpstreamNotFoundError:
                sys.stdout.write(f"There's no upstream named {args.upstream}.\n")
                return 1
            spec = row.spec()
        resolver = StoreCredentialResolver(
            CredentialStore(get_settings(CredentialSettings).keyring()), database.session
        )
        results = []
        for model in [args.model] if args.model else models_to_test(spec):
            result = await run_capability_test(
                spec, resolver, claude=claude, task=args.task, model=model, time_limit=args.timeout
            )
            results.append(result)
            sys.stdout.write(json.dumps(result.row(), indent=2) + "\n")
            if args.no_record:
                continue
            async with database.session() as db:
                upstream = await get_upstream(db, args.upstream)
                await record_capability_test(
                    db,
                    upstream,
                    passed=result.passed,
                    task=result.task,
                    served_model=result.served_model,
                    claude_code_version=result.claude_code_version,
                    results=result.results,
                    ran_at=datetime.now(UTC),
                    actor=audit.Actor.system("captest"),
                    fingerprint=result.fingerprint,
                )
                await db.commit()
        if not args.no_record:
            url = get_settings().redis_url
            await bump_routing_version(url.get_secret_value() if url else None)
            sys.stdout.write("Results stored.\n")
        return 0 if results and all(r.passed for r in results) else 1
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.gateway.providers.captest",
        description="Run the GW-15 capability test (a Claude Code build task) on one upstream.",
    )
    parser.add_argument("upstream", help="upstream name")
    parser.add_argument("--task", choices=("real", "mock"), default="real")
    parser.add_argument(
        "--model",
        help="test only this requested model (default: one run per distinct mapped model)",
    )
    parser.add_argument("--claude", help="path to the claude binary (default: on PATH)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--no-record", action="store_true", help="don't store the result")
    return asyncio.run(_main(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
