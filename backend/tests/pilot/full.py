"""The pilot's full run (E15.S2.T2): the persona journey of ``journey.py`` with the stand-ins the
smoke run used replaced by real processes and real clients, as far as this machine allows
(``docs/pilot/harness.md`` §5).

What is real here that the smoke run stood in for:

* **The AI gateway as a process** (``uvicorn pathcreators.gateway.app:create_app``) on a real
  port, with the design gateway in it (its real Mobbin client against the fake Mobbin process),
  reading the same platform database as the API.
* **Two fake Anthropic upstream processes**, one per pool key. The outage incident **stops the
  primary's process** and starts it again afterwards.
* **Creator and Claude Code:** the built ``creator`` binary (``creator login`` approved in the
  persona's browser session, ``creator setup --yes``) and the installed ``claude`` CLI, each
  builder in a sealed HOME with HTTP(S)_PROXY at an egress-trap process that must stay empty.
  Every build-night turn is a real ``claude -p`` session through the gateway.
* **Design inspiration:** Maya asks Claude Code for screens (``/inspire``-style MCP tool call
  through ``creator mcp-headers``), metered against the team's design quota.
* **Miro:** the fake Miro over HTTP, so approval gives the team its board and Grace opens it.
* **Help:** the team page's **Get help** and ``creator doctor --send`` from a builder's computer.
* **Token sharing:** Daniel's real token from four other networks through the gateway's trusted
  proxy path (``X-Forwarded-For`` from 127.0.0.1, which the gateway's uvicorn trusts).
* **Deploy and the broken build** (only with ``PATHCREATORS_TEST_KUBECONFIG``): the team's
  namespace and web address on a k3d local-staging stand-in, the template's own workflow run by
  ``tests/fakes/actions``: a good push goes live, a push with a leaked token is stopped by the
  secret scan (the previous version keeps serving), and a push whose app can't start fails its
  rollout (the old pods keep serving).

The API itself is the in-process app of the test harness, served on a real port as well (Creator
needs a URL), so the personas' browser sessions and the operator's commands share one process
with it. Its email goes to the in-memory mailbox. The orchestrator's namespace part for the
environments phase is the in-memory Kubernetes API, as in the smoke run (its real database part
and real repository part run on the stand-ins); the deploy phase uses the cluster.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
import uvicorn

from pathcreators import outbox
from pathcreators.alerts.evaluate import evaluate as evaluate_alerts
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.miro import set_team_boards
from tests import creator_folders
from tests.db._events_support import event_body
from tests.db.test_teams_api import accept, invite, ok
from tests.gateway.conftest import msg_body
from tests.pilot import journey
from tests.pilot.journey import PilotWorld, make_role, step
from tests.pilot.personas import AMAL, BUILDERS, DANIEL, GRACE, LENA, MAYA, SAM, Persona
from tests.pilot.timeline import Install, utcnow
from tests.ports import bound_socket, free_ports, wait_for_port

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
GO = shutil.which("go")
DESIGN_TOOL = "mcp__pathcreators__search_screens"
SHARERS = journey.SHARER_ADDRESSES
DEVICE_ADDRESSES = {MAYA.key: "10.10.0.21", DANIEL.key: "10.20.0.31"}
"""Each builder's own network, sent as X-Forwarded-For by the probes (Claude Code itself
connects from 127.0.0.1, which the gateway counts as one network)."""


# --- processes ---------------------------------------------------------------------------------


@dataclass
class Proc:
    argv: list[str]
    env: dict[str, str]
    port: int
    log: Path
    popen: subprocess.Popen[bytes] | None = None


@dataclass
class Stack:
    """Every process this run started, on ports chosen at runtime (never fixed ones)."""

    run: Path
    creator: Path
    api_port: int
    gw_port: int
    trap_port: int
    mobbin_port: int
    upstream_ports: dict[str, int]
    upstream_keys: dict[str, str]
    procs: dict[str, Proc] = field(default_factory=dict)
    github_url: str = ""
    """The fake GitHub's git server (Creator refuses anything but github.com unless both it and
    the PathCreators server are on this computer: ``CREATOR_GITHUB_URL``)."""

    @property
    def api(self) -> str:
        return f"http://127.0.0.1:{self.api_port}"

    @property
    def gateway(self) -> str:
        return f"http://127.0.0.1:{self.gw_port}"

    def start(self, name: str, argv: list[str], env: dict[str, str], port: int) -> None:
        proc = Proc(argv, env, port, self.run / "logs" / f"{name}.log")
        self.procs[name] = proc
        self._spawn(proc)

    def _spawn(self, proc: Proc) -> None:
        with proc.log.open("ab") as out:
            proc.popen = subprocess.Popen(  # noqa: S603 - our own argv, no shell
                proc.argv, cwd=BACKEND, env=proc.env, stdout=out, stderr=subprocess.STDOUT
            )
        wait_for_port(proc.port, proc.popen, proc.log, timeout=60)

    def stop(self, name: str) -> None:
        """SIGTERM, so the gateway flushes its usage records and sightings on the way out."""
        proc = self.procs[name]
        if proc.popen is None or proc.popen.poll() is not None:
            return
        proc.popen.send_signal(signal.SIGTERM)
        try:
            proc.popen.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.popen.kill()
            proc.popen.wait(timeout=10)

    def restart(self, name: str) -> None:
        self._spawn(self.procs[name])

    def stop_all(self) -> None:
        for name in reversed(list(self.procs)):
            self.stop(name)

    def device_home(self, persona: str) -> Path:
        return self.run / "devices" / persona

    def device_env(self, persona: str) -> dict[str, str]:
        """The builder's computer: a sealed home, Creator's file store, no real accounts, and
        every proxy at the egress trap (which must stay empty)."""
        home = self.device_home(persona)
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "CLAUDE_CONFIG_DIR": str(home / ".claude"),
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            "PATH": f"{self.run / 'bin'}:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            # The scripted model calls the design tool directly; a real model first loads the
            # deferred MCP tool with ToolSearch, which the mock doesn't play.
            "ENABLE_TOOL_SEARCH": "false",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            "CREATOR_GITHUB_URL": self.github_url,
            "GIT_CONFIG_NOSYSTEM": "1",
        }

    def prepare_device(self, persona: str, github_login: str, github_token: str) -> None:
        """The builder's own GitHub sign-in on their computer: a git credential helper with
        their (fake GitHub) token. Creator never stores a GitHub credential itself."""
        home = self.device_home(persona)
        home.mkdir(parents=True, exist_ok=True)
        helper = home / "github-sign-in"
        helper.write_text(
            "#!/bin/sh\n"
            'test "$1" = get || exit 0\n'
            "cat >/dev/null\n"
            f"printf 'username=%s\\npassword=%s\\n' '{github_login}' '{github_token}'\n"
        )
        helper.chmod(0o700)
        (home / ".gitconfig").write_text(
            f"[credential]\n\thelper = {helper}\n[user]\n\tname = {persona}\n"
            f"\temail = {persona}@example.org\n"
        )


def build_stack(run: Path) -> Stack:
    for sub in ("logs", "bin", "devices", "work"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    assert CLAUDE is not None
    assert GO is not None
    (run / "bin" / "claude").symlink_to(Path(CLAUDE).resolve())
    creator = run / "creator"
    subprocess.run(  # noqa: S603
        [GO, "build", "-o", str(creator), "."], cwd=REPO / "cli", check=True, timeout=600
    )
    (run / "bin" / "creator").symlink_to(creator)
    api, gw, trap, mobbin, up1, up2 = free_ports(6)
    tag = uuid.uuid4().hex[:6]
    names = [f"pilot-primary-{tag}", f"pilot-fallback-{tag}"]
    keys = {name: "sk-ant-fake-" + secrets.token_hex(16) for name in names}
    return Stack(
        run=run,
        creator=creator,
        api_port=api,
        gw_port=gw,
        trap_port=trap,
        mobbin_port=mobbin,
        upstream_ports=dict(zip(names, (up1, up2), strict=True)),
        upstream_keys=keys,
    )


def server_env(secrets_dir: Path, app_database_url: str, extra: dict[str, str]) -> dict[str, str]:
    return {
        **{
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PATHCREATORS", "ANTHROPIC", "MOBBIN"))
        },
        "PATHCREATORS_SECRETS_DIR": str(secrets_dir),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        **extra,
    }


def start_backing_processes(stack: Stack, secrets_dir: Path) -> None:
    """The model (two fake upstreams), the egress trap and the fake Mobbin."""
    py = [sys.executable, "-m"]
    base = server_env(secrets_dir, "", {})
    for name, port in stack.upstream_ports.items():
        key_file = stack.run / f"{name}.key"
        key_file.write_text(stack.upstream_keys[name])
        stack.start(
            name,
            [*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(port), "--name", name,
             "--key-file", str(key_file), "--log", str(stack.run / "logs" / f"{name}.jsonl")],
            base,
            port,
        )  # fmt: skip
    stack.start(
        "trap",
        [*py, "tests.gateway.fakes.egress_trap", "--port", str(stack.trap_port),
         "--log", str(stack.run / "logs" / "trap.jsonl")],
        base,
        stack.trap_port,
    )  # fmt: skip
    stack.start(
        "mobbin",
        [*py, "tests.fakes.mobbin", "--port", str(stack.mobbin_port), "--secrets-dir",
         str(secrets_dir), "--log", str(stack.run / "logs" / "mobbin.jsonl")],
        base,
        stack.mobbin_port,
    )  # fmt: skip


def gateway_env(stack: Stack, secrets_dir: Path, app_database_url: str) -> dict[str, str]:
    return server_env(
        secrets_dir,
        app_database_url,
        {
            "PATHCREATORS_BUILDER_TOKEN_PEPPER": os.environ["PATHCREATORS_BUILDER_TOKEN_PEPPER"],
            "PATHCREATORS_GATEWAY_ANTHROPIC_API_HOSTS": "api.anthropic.com,127.0.0.1",
            "PATHCREATORS_QUOTA_CACHE_SECONDS": "0",
            "PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS": "0",
            "PATHCREATORS_METERING_FLUSH_SECONDS": "1",
            "PATHCREATORS_ALERTS_SIGHTING_FLUSH_SECONDS": "1",
            "PATHCREATORS_MOBBIN_MODE": "real",
            "PATHCREATORS_MOBBIN_API_URL": f"http://127.0.0.1:{stack.mobbin_port}",
        },
    )


def start_gateway(stack: Stack, secrets_dir: Path, app_database_url: str) -> None:
    stack.start(
        "gateway",
        [sys.executable, "-m", "uvicorn", "--host", "127.0.0.1", "--port", str(stack.gw_port),
         "--no-access-log", "--factory", "pathcreators.gateway.app:create_app"],
        gateway_env(stack, secrets_dir, app_database_url),
        stack.gw_port,
    )  # fmt: skip


@asynccontextmanager
async def serve_api(asgi: Any, port: int) -> AsyncIterator[None]:
    """The harness's in-process API on a real port, on this event loop (Creator needs a URL).
    Blocking work (Creator, Claude Code) runs in threads so the loop keeps answering."""
    sock = bound_socket(port)
    server = uvicorn.Server(
        uvicorn.Config(asgi, host="127.0.0.1", port=port, lifespan="off", log_level="warning")
    )
    serving = asyncio.get_running_loop().create_task(server.serve(sockets=[sock]))
    try:
        yield
    finally:
        server.should_exit = True
        await serving


# --- the full world ----------------------------------------------------------------------------


@dataclass
class FullWorld(PilotWorld):
    stack: Stack | None = None
    secrets_dir: Path | None = None
    miro: Any = None
    cluster: Any = None
    """``tests.db.deploy.conftest.Cluster`` when a kubeconfig was given, else None."""
    oidc: Any = None
    sessions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    """Each builder's Claude Code sessions: prompt, exit code, seconds, what it said."""

    @property
    def s(self) -> Stack:
        assert self.stack is not None
        return self.stack


def run_creator(
    world: FullWorld, persona: str, *args: str, timeout: float = 120
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(world.s.creator), *args],
        env=world.s.device_env(persona),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def builder_token(world: FullWorld, persona: str) -> str:
    """What Claude Code's apiKeyHelper gets (``creator token``); never logged or saved."""
    done = run_creator(world, persona, "token")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def run_claude(world: FullWorld, persona: str, prompt: str, timeout: float = 240) -> dict[str, Any]:
    """One real ``claude -p`` session on the builder's computer, through the gateway."""
    assert CLAUDE is not None
    work = world.s.device_home(persona) / "work"
    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        done = subprocess.run(  # noqa: S603
            [CLAUDE, "-p", prompt, "--allowedTools", f"Write,{DESIGN_TOOL}",
             "--output-format", "stream-json", "--verbose"],
            cwd=work,
            env=world.s.device_env(persona),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired as expired:
        out = expired.stdout or b""
        text_ = out.decode(errors="replace") if isinstance(out, bytes) else out
        session: dict[str, Any] = {
            "prompt": prompt.split(" MOCK:")[0] or prompt[:60],
            "exit": None,
            "seconds": round(time.monotonic() - started, 2),
            "is_error": True,
            "timed_out": True,
            "result": f"no answer within {timeout:.0f} s; last output: {text_[-300:]}",
            "tool_results": [],
            "tool_errors": [],
        }
        world.sessions.setdefault(persona, []).append(session)
        return session
    events = []
    for line in done.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    result: dict[str, Any] = next((e for e in reversed(events) if e.get("type") == "result"), {})
    tools = [
        b
        for e in events
        if e.get("type") == "user"
        for b in (e.get("message", {}).get("content") or [])
        if isinstance(b, dict) and b.get("type") == "tool_result"
    ]
    session = {
        "prompt": prompt.split(" MOCK:")[0] or prompt[:60],
        "exit": done.returncode,
        "seconds": round(time.monotonic() - started, 2),
        "is_error": bool(result.get("is_error", done.returncode != 0)),
        "result": str(result.get("result", ""))[:400] or done.stderr[-400:],
        "tool_results": [str(t.get("content"))[:300] for t in tools],
        "tool_errors": [bool(t.get("is_error")) for t in tools],
    }
    world.sessions.setdefault(persona, []).append(session)
    return session


def write_prompt(world: FullWorld, persona: Persona, name: str, content: str) -> str:
    target = world.s.device_home(persona.key) / "work" / name
    return f"Add {name} to our prayer wall. MOCK:WRITE path={target} content={content}"


# --- phases ------------------------------------------------------------------------------------


async def setup_platform(world: FullWorld) -> None:
    """Amal registers the two upstream processes (keys encrypted in the store) with limits;
    Sam creates the event."""
    tl, s = world.timeline, world.s
    async with step(world, AMAL.key, "setup", "register upstreams and keys"):
        amal = await make_role(world, AMAL.email, Role.ADMIN)
        rows = await world.sql("UPDATE upstreams SET enabled = false WHERE enabled RETURNING name")
        world.disabled_upstreams = [r.name for r in rows]
        for tier, (name, port) in enumerate(s.upstream_ports.items(), start=1):
            await ok(
                amal,
                "POST",
                "/api/admin/credentials",
                {
                    "name": f"{name}-key",
                    "kind": "anthropic_api_key",
                    "value": s.upstream_keys[name],
                },
            )
            await ok(
                amal,
                "POST",
                "/api/admin/routing/upstreams",
                {
                    "name": name,
                    "type": "anthropic_api",
                    "base_url": f"http://127.0.0.1:{port}",
                    "credential": f"{name}-key",
                    "tier": tier,
                    "limits": {"requests_per_minute": 50, "tokens_per_minute": 200_000},
                },
            )
        capacity = await ok(amal, "GET", "/api/admin/ai-gateway/capacity")
        tl.observe(AMAL.key, f"Capacity source: {capacity['pool']['source']}.")
    async with step(world, SAM.key, "setup", "create the event"):
        sam = await make_role(world, SAM.email, Role.EVENT_MANAGER)
        event = await ok(sam, "POST", "/api/events", event_body(name="Pilot Build Night"))
        world.event_id = event["id"]
        tl.event_id = event["id"]
        tl.milestone("registration_opens")


async def grace_and_the_board(world: FullWorld) -> None:
    """Grace has no laptop and no GitHub: the team page's checklist and the team's Miro board."""
    async with step(world, GRACE.key, "environments", "open the team's Miro board"):
        grace = await world.as_(GRACE.email)
        board: dict[str, Any] = {}
        for _ in range(20):
            await outbox.drain(world.database)  # team.approved: the board is copied
            board = await ok(grace, "GET", f"/api/team-boards/{world.team_id}")
            if board.get("status") == "ready" and board.get("view_link"):
                break
            await asyncio.sleep(0.3)
        world.timeline.observe(
            GRACE.key,
            f"Team board: status={board.get('status')}, "
            f"view link {'shown' if board.get('view_link') else 'missing'}: {board.get('message')}",
        )
        assert board.get("status") == "ready", board
        # Someone with the link and no Miro account adds a sticky note (A-6).
        board_id = world.miro.copies()[-1].id
        async with httpx.AsyncClient(base_url=world.miro.api_url, timeout=10) as c:
            note = await c.post(
                f"/_fake/boards/{board_id}/visitor/sticky_notes",
                json={"content": "Opening line: every prayer heard."},
            )
        world.timeline.observe(
            GRACE.key, f"Added a sticky note with the link, no Miro account: {note.status_code}."
        )


async def login(world: FullWorld, p: Persona, install: Install | None = None) -> None:
    """``creator login``: Creator shows a code, the builder approves it in the browser."""
    log = world.s.run / "logs" / f"login-{p.key}-{uuid.uuid4().hex[:4]}.log"
    with log.open("w") as out:
        proc = subprocess.Popen(  # noqa: S603, ASYNC220 - starts it, waits in a thread below
            [str(world.s.creator), "login", "--server", world.s.api],
            env=world.s.device_env(p.key),
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
        )
    code = ""
    for _ in range(300):
        found = re.search(r"\b[B-Z]{4}-[B-Z]{4}\b", log.read_text())
        if found:
            code = found.group(0)
            break
        await asyncio.sleep(0.1)
    assert code, log.read_text()
    if install:
        install.steps["code_shown"] = utcnow().isoformat()
    browser = await world.as_(p.email)
    await ok(browser, "POST", "/api/creator/device/lookup", {"user_code": code})
    await ok(
        browser,
        "POST",
        "/api/creator/device/approve",
        {"user_code": code, "team_id": world.team_id},
    )
    if install:
        install.steps["approved_in_browser"] = utcnow().isoformat()
    rc = await asyncio.to_thread(proc.wait, 90)
    assert rc == 0, log.read_text()


async def install_and_first_session(world: FullWorld) -> None:
    """M-2 on each builder's computer: from starting Creator to the first Claude Code reply.
    The installers themselves are timed separately (``installers`` in the timeline notes)."""
    world.s.github_url = world.gh.root_url
    for p in BUILDERS:
        assert p.github_login is not None
        world.s.prepare_device(p.key, p.github_login, world.gh.state.get_user(p.github_login).token)
        async with step(world, p.key, "creator install", "login, setup, first Claude Code reply"):
            install = Install(
                persona=p.key,
                os=p.os_label,
                method=(
                    "real creator (built from cli/) + real Claude Code CLI on this Mac, sealed "
                    "HOME; installer timed separately in a container / pwsh"
                ),
                started_at=utcnow().isoformat(),
            )
            world.timeline.installs.append(install)
            await login(world, p, install)
            install.steps["token"] = utcnow().isoformat()
            setup = await asyncio.to_thread(run_creator, world, p.key, "setup", "--yes")
            assert setup.returncode == 0, setup.stdout + setup.stderr
            assert "Your computer is ready." in setup.stdout, setup.stdout
            install.steps["setup_done"] = utcnow().isoformat()
            first = await asyncio.to_thread(
                run_claude, world, p.key, write_prompt(world, p, "hello.txt", "first light")
            )
            assert first["exit"] == 0, first
            assert not first["is_error"], first
            install.session_ready_at = utcnow().isoformat()
            world.timeline.observe(
                p.key, f"creator setup: {setup.stdout.strip().splitlines()[-1][:120]}"
            )


async def build_night(world: FullWorld) -> None:
    build_start = datetime.now(UTC)
    await world.sql(
        "UPDATE events SET build_starts_at = :b WHERE id = :id",
        b=build_start,
        id=uuid.UUID(world.event_id),
    )
    world.timeline.milestone("build_start", build_start)
    for p in BUILDERS:
        async with step(world, p.key, "build night", "two turns with Claude Code"):
            for n in (1, 2):
                turn = await asyncio.to_thread(
                    run_claude, world, p.key, write_prompt(world, p, f"wall-{n}.txt", f"part {n}")
                )
                assert turn["exit"] == 0, turn
                assert not turn["is_error"], turn
    async with step(world, MAYA.key, "build night", "ask Claude Code for design inspiration"):
        asked = await asyncio.to_thread(
            run_claude,
            world,
            MAYA.key,
            f"Show me prayer request screens. MOCK:MCP tool={DESIGN_TOOL} query=prayer",
        )
        if not asked["tool_results"]:
            listed = await asyncio.to_thread(
                subprocess.run,
                [CLAUDE or "claude", "mcp", "list"],
                cwd=world.s.device_home(MAYA.key),
                env=world.s.device_env(MAYA.key),
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            raise AssertionError((asked, listed.stdout + listed.stderr))
        assert not any(asked["tool_errors"]), asked
        world.timeline.observe(MAYA.key, f"Design inspiration: {asked['tool_results'][0][:100]}")


async def incident_upstream_outage(world: FullWorld) -> None:
    s = world.s
    primary = next(iter(s.upstream_ports))
    incident = world.timeline.incident("upstream_outage")
    await asyncio.to_thread(s.stop, primary)  # the primary's process is gone
    async with step(world, DANIEL.key, "build night", "work through the primary's outage"):
        for n in (1, 2):
            turn = await asyncio.to_thread(
                run_claude, world, DANIEL.key, write_prompt(world, DANIEL, f"o{n}.txt", "still")
            )
            assert turn["exit"] == 0, turn
            assert not turn["is_error"], turn
    await asyncio.sleep(2)  # the gateway flushes its usage records every second here
    rows = await world.sql(
        "SELECT upstream, attempts FROM ai_usage_records WHERE team_id = :t"
        " AND occurred_at >= :since ORDER BY occurred_at",
        t=uuid.UUID(world.team_id),
        since=datetime.fromisoformat(incident.injected_at),
    )
    served_by = sorted({r.upstream for r in rows if r.upstream})
    incident.detected_at = utcnow().isoformat()
    incident.detected_by = (
        "gateway failover: usage records show the fallback serving "
        f"({len(rows)} requests, upstreams {served_by})"
    )
    assert served_by, served_by
    assert primary not in served_by, served_by
    async with step(world, "worker", "build night", "alerts.evaluate (outage)"):
        outage_report = await evaluate_alerts(world.database)
    await asyncio.to_thread(s.restart, primary)
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = (
        "Amal restarted the primary's process; builders saw no error (the fallback answered). "
        "No event-manager email (provider alerts go to admins and on-call only)."
    )
    incident.evidence = {
        "requests_during_outage": len(rows),
        "served_by": served_by,
        "attempts": [r.attempts for r in rows][:6],
        "alerts_fired": sorted(outage_report.kinds_fired(None)),
    }


async def gateway_post(world: FullWorld, token: str, address: str) -> httpx.Response:
    """A raw Messages request with the builder's token, from ``address`` (X-Forwarded-For)."""
    async with httpx.AsyncClient(base_url=world.s.gateway, timeout=60) as c:
        return await c.post(
            "/v1/messages",
            json=msg_body("MOCK:WRITE path=/tmp/x content=y"),
            headers={
                "x-api-key": token,
                "anthropic-version": "2023-06-01",
                "x-forwarded-for": address,
            },
        )


async def incident_quota_exhaustion(world: FullWorld) -> None:
    """Sam lowers Lamplight's request limit to just above what it used, from the console
    (E12.S2), Maya runs out; Sam puts it back."""
    incident = world.timeline.incident("quota_exhaustion")
    sam = await world.as_(SAM.email)
    path = f"/api/console-actions/teams/{world.team_id}/quota"
    before = await ok(sam, "GET", path)
    original = before["request_limit"]
    used = before.get("requests_used", before.get("usage", {}).get("requests", 0))
    await ok(
        sam,
        "PUT",
        path,
        {"request_limit": int(used) + 3, "reason": "Pilot: quota exhaustion drill"},
    )
    refused: dict[str, Any] | None = None
    async with step(world, MAYA.key, "build night", "keep going until the quota runs out"):
        for n in range(6):
            turn = await asyncio.to_thread(
                run_claude, world, MAYA.key, write_prompt(world, MAYA, f"q{n}.txt", "more")
            )
            if turn["is_error"] or turn["exit"] != 0:
                refused = turn
                break
        assert refused is not None, "the team's request limit never stopped Maya"
    incident.detected_at = utcnow().isoformat()
    # The worker's alerts job (every minute on a stack) while Maya is still blocked.
    async with step(world, "worker", "build night", "alerts.evaluate (quota)"):
        report = await evaluate_alerts(world.database)
    await outbox.drain(world.database)  # alert.fired: the email to the event's managers
    panel = await ok(sam, "GET", f"/api/alerts/events/{world.event_id}")
    kinds = sorted({a["kind"] for a in panel["alerts"]})
    mailed = [m.subject for m in world.auth.outbox if m.to == SAM.email and "used all" in m.subject]
    incident.detected_by = (
        f"Maya's Claude Code said: {refused['result'][:120]}; Sam's console alerts: {kinds}; "
        f"Sam's email: {mailed}"
    )
    assert "quota_100" in kinds, panel["alerts"]
    token = await asyncio.to_thread(builder_token, world, MAYA.key)
    probe = await gateway_post(world, token, DEVICE_ADDRESSES[MAYA.key])
    world.timeline.probe(
        "over_quota", MAYA.key, probe.status_code, probe.status_code == 200, probe.text[:160]
    )
    async with step(world, SAM.key, "build night", "raise the team's limit back (console)"):
        await ok(sam, "PUT", path, {"request_limit": original, "reason": "Pilot: drill over"})
        again = await asyncio.to_thread(
            run_claude, world, MAYA.key, write_prompt(world, MAYA, "back.txt", "back again")
        )
        assert again["exit"] == 0, again
        assert not again["is_error"], again
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Sam put the request limit back from the console; Maya carried on."
    incident.evidence = {
        "maya_saw": refused["result"][:300],
        "limit": {"original": original, "drill": int(used) + 3},
        "alerts_fired": sorted(report.kinds_fired(uuid.UUID(world.event_id))),
    }


async def incident_token_sharing(world: FullWorld) -> None:
    incident = world.timeline.incident("token_sharing")
    token = await asyncio.to_thread(builder_token, world, DANIEL.key)
    async with step(world, "someone else", "build night", "use Daniel's token elsewhere"):
        for address in SHARERS:
            r = await gateway_post(world, token, address)
            assert r.status_code == 200, r.text
    await asyncio.sleep(2.5)  # the gateway flushes sightings every second here
    async with step(world, "worker", "build night", "alerts.evaluate"):
        report = await evaluate_alerts(world.database)
    sam = await world.as_(SAM.email)
    async with step(world, SAM.key, "build night", "see the flag and sign that computer out"):
        alerts = await ok(sam, "GET", f"/api/alerts/events/{world.event_id}")
        flags = [f for f in alerts["token_flags"] if f["kind"] == "token_many_networks"]
        assert flags, alerts["token_flags"]
        flag = flags[0]
        incident.detected_at = utcnow().isoformat()
        incident.detected_by = f"console alert token_many_networks ({flag['networks']} networks)"
        await ok(
            sam, "POST", f"/api/alerts/events/{world.event_id}/tokens/{flag['token_id']}/revoke"
        )
    async with step(world, DANIEL.key, "build night", "signed out: Claude Code stops"):
        revoked = await gateway_post(world, token, DEVICE_ADDRESSES[DANIEL.key])
        world.timeline.observe(
            DANIEL.key,
            f"The gateway answers the signed-out token {revoked.status_code}: {revoked.text[:160]}",
        )
        # Fixed after the first run (retro P-1): a 429 Claude Code shows at once, not a 401 it
        # retries for minutes.
        assert revoked.status_code == 429, revoked.text
        assert revoked.headers.get("x-should-retry") == "false"
        stopped = await asyncio.to_thread(
            run_claude, world, DANIEL.key, write_prompt(world, DANIEL, "after.txt", "x"), 90
        )
        assert stopped["is_error"], stopped
        assert not stopped.get("timed_out"), stopped
        assert "an organiser signed this computer out" in stopped["result"], stopped
        assert stopped["seconds"] < 30, stopped
        world.timeline.observe(DANIEL.key, f"After the sign-out: {stopped['result'][:140]}")
    async with step(world, DANIEL.key, "build night", "creator login again, carry on"):
        await login(world, DANIEL)
        back = await asyncio.to_thread(
            run_claude, world, DANIEL.key, write_prompt(world, DANIEL, "back.txt", "back")
        )
        assert back["exit"] == 0, back
        assert not back["is_error"], back
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Sam signed the shared sign-in out; Daniel ran `creator login` again."
    incident.evidence = {
        "networks": flag["networks"],
        "alerts_fired": sorted(report.kinds_fired(uuid.UUID(world.event_id))),
        "alerts_sent": report.sent,
        "daniel_saw_when_signed_out": stopped["result"][:200],
    }


async def incident_help_request(world: FullWorld) -> None:
    incident = world.timeline.incident("help_request")
    async with step(world, MAYA.key, "build night", "Get help from the team page"):
        made = await ok(
            await world.as_(MAYA.email),
            "POST",
            f"/api/help/teams/{world.team_id}",
            {"message": "My live page says 'The database is unavailable right now.'"},
        )
    async with step(world, DANIEL.key, "build night", "creator doctor --send"):
        sent = await asyncio.to_thread(
            run_creator,
            world,
            DANIEL.key,
            "doctor",
            "--send",
            "--message",
            "Deploy keeps failing, can someone look?",
        )
        world.timeline.observe(
            DANIEL.key,
            f"creator doctor --send: exit {sent.returncode}, "
            f"{(sent.stdout + sent.stderr).strip().splitlines()[-1][:140]}",
        )
        assert sent.returncode in (0, 1), sent.stdout + sent.stderr  # 1: a check found a problem
    async with step(world, SAM.key, "build night", "answer the help requests"):
        sam = await world.as_(SAM.email)
        inbox = await ok(sam, "GET", f"/api/help/events/{world.event_id}")
        ids = {item["id"] for item in inbox["requests"]}
        assert made["id"] in ids
        incident.detected_at = utcnow().isoformat()
        incident.detected_by = f"Sam's help inbox ({len(ids)} requests, with team context)"
        for item in inbox["requests"]:
            await ok(sam, "PATCH", f"/api/help/requests/{item['id']}", {"status": "resolved"})
    async with step(world, MAYA.key, "build night", "see my request resolved"):
        mine = await ok(await world.as_(MAYA.email), "GET", f"/api/help/teams/{world.team_id}/mine")
        statuses = [r.get("status") for r in mine.get("requests", [])]
        world.timeline.observe(MAYA.key, f"My help requests: {statuses}.")
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Both requests (team page and creator doctor --send) resolved."
    incident.evidence = {"requests": len(ids), "doctor_send_exit": sent.returncode}


async def close_event(world: FullWorld) -> None:
    async with step(world, SAM.key, "close", "close AI access"):
        sam = await world.as_(SAM.email)
        await ok(
            sam,
            "POST",
            f"/api/events/{world.event_id}/window/close",
            {"reason": "Build night is over"},
        )
        world.timeline.milestone("window_close")
    token = await asyncio.to_thread(builder_token, world, MAYA.key)
    late = await gateway_post(world, token, DEVICE_ADDRESSES[MAYA.key])
    world.timeline.probe(
        "outside_window", MAYA.key, late.status_code, late.status_code == 200, late.text[:160]
    )
    after = await asyncio.to_thread(
        run_claude, world, MAYA.key, write_prompt(world, MAYA, "late.txt", "late")
    )
    world.timeline.observe(MAYA.key, f"Claude Code after the close: {after['result'][:140]}")


NOAH_EMAIL = "noah.pilot@example.org"
"""A friend of Lena's who joined Lamplight by mistake (he belongs to another team): the runbook
gate's removal during the event (E14.S6 R-15)."""


async def runbook_gate_before(world: FullWorld) -> None:
    """E14.S6's pilot runbook gate, the parts before the event: auto-approve stays off, and no
    migration runs during the event (the database was migrated once, before the run)."""
    sam = await world.as_(SAM.email)
    event = await ok(sam, "GET", f"/api/events/{world.event_id}")
    gate = world.timeline.notes.setdefault("runbook_gate", {})
    gate["auto_approve_off"] = event.get("auto_approve_teams") is False
    gate["migrations"] = "applied once before the run; none during the event (084cb9b140ee incl.)"
    assert gate["auto_approve_off"], event
    async with step(world, LENA.key, "registration", "invite Noah (by mistake)"):
        lena = await world.as_(LENA.email)
        token = await invite(world.auth, lena, world.team_id, NOAH_EMAIL)
        noah = await world.as_(NOAH_EMAIL)
        assert (await accept(noah, token)).status_code == 200
        saved = await ok(
            noah,
            "PATCH",
            f"/api/intake/teams/{world.team_id}/me",
            {"skill_level": "some_experience", "roles": ["content"]},
        )
        assert saved["status"] == "complete", saved


def teams_cli(world: FullWorld, *args: str) -> subprocess.CompletedProcess[str]:
    """The operator command, as a process against the platform database (runbook gate)."""
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("PATHCREATORS")},
        "PATHCREATORS_DATABASE_URL": world.app_database_url,
        "PATHCREATORS_SECRETS_DIR": str(world.secrets_dir),
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_BUILDER_TOKEN_PEPPER": os.environ["PATHCREATORS_BUILDER_TOKEN_PEPPER"],
    }
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pathcreators.domain.teams", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


async def runbook_gate_remove_member(world: FullWorld) -> None:
    """During the event Sam takes Noah off Lamplight with the operator command (no console
    button yet), as the runbook gate says."""
    async with step(world, SAM.key, "build night", "remove a member (operator command)"):
        done = await asyncio.to_thread(
            teams_cli,
            world,
            "remove-member",
            "--team",
            world.team_id,
            "--user",
            NOAH_EMAIL,
            "--as",
            SAM.email,
            "--reason",
            "Joined the wrong team; he is with Hearth.",
        )
        assert done.returncode == 0, done.stdout + done.stderr
        team = await ok(await world.as_(SAM.email), "GET", f"/api/teams/{world.team_id}")
        emails = [m.get("email") for m in team.get("members", [])]
        assert NOAH_EMAIL not in emails, emails
        audited = await world.sql(
            "SELECT action FROM audit_events WHERE action LIKE '%remov%' ORDER BY seq DESC LIMIT 3"
        )
        world.timeline.notes.setdefault("runbook_gate", {})["remove_member"] = {
            "exit": done.returncode,
            "said": done.stdout.strip().splitlines()[-1][:200] if done.stdout.strip() else "",
            "audited": [r.action for r in audited],
        }


def egress_seen(world: FullWorld) -> list[str]:
    log = world.s.run / "logs" / "trap.jsonl"
    if not log.exists():
        return []
    hosts = []
    for line in log.read_text().splitlines():
        try:
            hosts.append(str(json.loads(line).get("host") or json.loads(line)))
        except ValueError:
            hosts.append(line[:80])
    return hosts


def secret_free(text_: str, world: FullWorld) -> bool:
    return not any(key in text_ for key in world.s.upstream_keys.values())


__all__ = [
    "CLAUDE",
    "GO",
    "FullWorld",
    "Stack",
    "build_stack",
    "builder_token",
    "close_event",
    "creator_folders",
    "egress_seen",
    "grace_and_the_board",
    "incident_help_request",
    "incident_quota_exhaustion",
    "incident_token_sharing",
    "incident_upstream_outage",
    "install_and_first_session",
    "login",
    "run_claude",
    "secret_free",
    "serve_api",
    "set_team_boards",
    "setup_platform",
    "start_backing_processes",
    "start_gateway",
    "timedelta",
]
