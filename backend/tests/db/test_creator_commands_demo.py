"""The E10.S4 demo, scripted: in her Creator session Maya types ``/inspire onboarding``, has
Claude apply the first suggestion, says "commit and push my changes", and watches it go live:
the status line turns green with the live address. A later change that fails to deploy is
explained, and the status line says so.

Every piece is the production code path, run as processes:

* the API (device flow, ``/api/creator/session``, the new ``/api/creator/deploys``, the
  deploy-status callback ``/api/deployments/report`` verifying GitHub Actions OIDC tokens, the
  signed plugin channel built by ``creator-plugin/package.sh``);
* the gateway, with the design gateway at ``/design/mcp`` and its real Mobbin client pointed
  at the fake Mobbin (``tests.fakes.mobbin``, a key generated for this run);
* the built ``creator`` (``setup`` registers the design MCP server with ``claude mcp
  add-json`` and ``creator mcp-headers``) and the installed ``claude``.

Stand-ins (ADR-011): the model is ``tests.fakes.commands_upstream``, scripted to follow what
Claude Code sends it (the ``/inspire`` skill's text, the FaithTech skill's ``ship.md``). The
team's GitHub repository is a local bare repository, and GitHub Actions is ``DeployRunner``: on
every new commit on ``main`` it reports the deploy ``started`` then ``succeeded`` (or
``failed``) through the real callback, with tokens from the fake Actions token service
(``tests.fakes.actions``).

Sealed like ``test_creator_terminal_demo.py``: throwaway HOME / XDG / CLAUDE_CONFIG_DIR,
Creator's file store, ``HTTP(S)_PROXY`` at an egress trap that must stay empty, fake keys
generated per run, free ports chosen at run time. Skipped without ``go``, ``claude``, ``git``
or ``openssl``.

    cd backend && uv run pytest tests/db/test_creator_commands_demo.py -v -s
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user
from pathcreators.gateway.quota.provision import ensure_team_quota
from pathcreators.orchestrator.state.models import TeamEnvironment
from tests import creator_folders
from tests.fakes.actions import FakeActionsOidc, RunClaims
from tests.fakes.commands_upstream import COMMIT_MESSAGE, FLOWS, NEW_HEADING, SCREENS
from tests.ports import free_ports, wait_for_port

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
TEMPLATE = REPO / "templates" / "team-repo"
GO = shutil.which("go")
GIT = shutil.which("git")
OPENSSL = shutil.which("openssl")
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
TAG = uuid.uuid4().hex[:6]
ORG = "faithtech-pc"
REPO_NAME = f"lamplight-{TAG}"
GITHUB_ID = 700_000 + secrets.randbelow(99_999)
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # a credential name, not a key
UPSTREAM = f"anthropic-e10s4-{TAG}"
APP_URL = f"https://lamplight-{TAG}.build-night.apps.pathcreators.test"
WHO = "Young people in our church's youth group who want to share a prayer request."
SHIP_PROMPT = "Please commit and push my changes."
APPLY_PROMPT = "Yes, add the first suggestion to the page."
# What Maya says yes to in an interactive session; print mode needs them allowed up front.
# The design tools are not here: the /inspire skill allows them itself.
SHIP_ALLOWED = [
    "Read", "Edit", "Bash(git add:*)", "Bash(git commit:*)", "Bash(git push:*)",
    "Bash(creator deploy-status:*)",
]  # fmt: skip
GREEN, RED, RESET = "\x1b[32m", "\x1b[31m", "\x1b[0m"

pytestmark = pytest.mark.skipif(
    not (GO and GIT and OPENSSL and CLAUDE) or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs go, git, openssl and the Claude Code CLI",
)


@dataclass
class DeployRunner:
    """GitHub Actions' deploy workflow, as far as PathCreators sees it: on every new commit on
    ``main`` of the team's repository it reports ``started``, then the next outcome (default
    ``succeeded``), through the real callback with a fresh OIDC token per report."""

    api: str
    remote: Path
    oidc: FakeActionsOidc
    outcomes: list[str] = field(default_factory=list)
    reports: list[tuple[str, str, int]] = field(default_factory=list)  # (sha, status, http)
    errors: list[str] = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def head(self) -> str:
        """main's commit, read from the repository's files: no subprocess from this thread
        (forking from a second thread while the test runs its own can fail with EFAULT)."""
        loose = self.remote / "refs" / "heads" / "main"
        with contextlib.suppress(OSError):
            return loose.read_text().strip()
        with contextlib.suppress(OSError):
            for line in (self.remote / "packed-refs").read_text().splitlines():
                if line.endswith(" refs/heads/main"):
                    return line.split()[0]
        return ""

    def report(self, sha: str, run_id: int, status: str) -> None:
        run = RunClaims(repository=f"{ORG}/{REPO_NAME}", repository_id=GITHUB_ID, sha=sha,
                        run_id=run_id, actor="maya-builds")  # fmt: skip
        token = self.oidc.sign(run, "pathcreators-deploy")
        sent = httpx.post(
            f"{self.api}/api/deployments/report", json={"status": status},
            headers={"Authorization": f"Bearer {token}"}, timeout=15,
        )  # fmt: skip
        self.reports.append((sha, status, sent.status_code))

    def loop(self) -> None:
        seen, run_id = self.head(), 9000
        while not self._stop.wait(0.25):
            try:
                head = self.head()
                if not head or head == seen:
                    continue
                seen, run_id = head, run_id + 1
                self.report(head, run_id, "started")
                time.sleep(1.5)  # checks, build, rollout
                self.report(head, run_id, self.outcomes.pop(0) if self.outcomes else "succeeded")
            except Exception as exc:
                self.errors.append(repr(exc))

    def start(self) -> DeployRunner:
        self._thread = threading.Thread(target=self.loop, daemon=True)
        self._thread.start()
        return self

    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)


@dataclass
class Demo:
    run: Path
    api: str
    gateway: str
    creator: Path
    builder_email: str
    team_id: uuid.UUID
    pool_key: str
    logs: Path
    bodies: Path
    trap_log: Path
    trap_port: int
    mobbin_log: Path
    remote: Path
    runner: DeployRunner
    owner_url: str

    @property
    def home(self) -> Path:
        return self.run / "home"

    @property
    def clone(self) -> Path:
        return self.home / "PathCreators" / REPO_NAME

    def device_env(self, **extra: str) -> dict[str, str]:
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            "PATH": f"{self.run / 'bin'}:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            # The scripted model calls MCP tools directly; a real model first loads a deferred
            # MCP tool with ToolSearch, which the mock doesn't play.
            "ENABLE_TOOL_SEARCH": "false",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            **extra,
        }


async def _seed(owner_url: str, builder_email: str) -> uuid.UUID:
    """An open event with design searches, an approved team (Lamplight) with its AI quota, its
    repository, its web address, and Maya, a builder who has never built."""
    engine = create_async_engine(owner_url)
    team_id, event_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    async with AsyncSession(engine) as session:
        ids = []
        for email in (f"lead-{team_id.hex[:8]}@example.org", builder_email):
            user = await get_or_create_user(
                session, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
            ids.append(user.id)
        await session.commit()
    lead_id, builder_id = ids
    async with engine.begin() as db:
        await db.execute(text("UPDATE upstreams SET enabled = false"))
        await db.execute(
            text("UPDATE users SET display_name = 'Maya Haddad' WHERE id = :u"), {"u": builder_id}
        )
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Beirut', 'Asia/Beirut', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000,"
                " 200, 50)"
            ),
            {"id": event_id, "s": now - timedelta(hours=1), "e": now + timedelta(hours=5),
             "b": now - timedelta(minutes=30), "wc": now + timedelta(hours=4)},
        )  # fmt: skip
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status, decided_at)"
                " VALUES (:t, :e, 'Lamplight', :l, 'approved', now())"
            ),
            {"t": team_id, "e": event_id, "l": lead_id},
        )
        for uid, role, builder in ((lead_id, "leader", False), (builder_id, "member", True)):
            await db.execute(
                text(
                    "INSERT INTO memberships (id, team_id, event_id, user_id, role, is_builder)"
                    " VALUES (:id, :t, :e, :u, :r, :b)"
                ),
                {"id": uuid.uuid4(), "t": team_id, "e": event_id, "u": uid, "r": role,
                 "b": builder},
            )  # fmt: skip
        await db.execute(
            text(
                "INSERT INTO intakes (id, membership_id, skill_level) SELECT :id, m.id,"
                " 'never_built' FROM memberships m WHERE m.team_id = :t AND m.user_id = :u"
            ),
            {"id": uuid.uuid4(), "t": team_id, "u": builder_id},
        )
        await db.execute(
            text(
                "INSERT INTO team_repositories (id, team_id, event_id, name, full_name, html_url,"
                " requested_at) VALUES (:id, :t, :e, :n, :f, :h, now())"
            ),
            {"id": uuid.uuid4(), "t": team_id, "e": event_id, "n": REPO_NAME,
             "f": f"{ORG}/{REPO_NAME}", "h": f"https://github.com/{ORG}/{REPO_NAME}"},
        )  # fmt: skip
    async with AsyncSession(engine) as session:
        session.add(
            TeamEnvironment(
                team_id=team_id, event_id=event_id, state="ready",
                namespace=f"team-lamplight-{team_id.hex}",
                database_name=f"t_lamplight_{team_id.hex}", app_url=APP_URL,
            )
        )  # fmt: skip
        await ensure_team_quota(session, team_id)
        await session.commit()
    await engine.dispose()
    return team_id


async def _github_created(owner_url: str, team_id: uuid.UUID) -> None:
    """GitHub has created the repository: it has the numeric id the deploy tokens carry. (Set
    after ``creator setup``, whose repository step would otherwise ask for Maya's GitHub
    invitation, which E07.S3's demo covers.)"""
    engine = create_async_engine(owner_url)
    async with engine.begin() as db:
        await db.execute(
            text("UPDATE team_repositories SET github_id = :g WHERE team_id = :t"),
            {"g": GITHUB_ID, "t": team_id},
        )
    await engine.dispose()


def _public_key_b64(private_pem: Path) -> str:
    der = subprocess.run(  # noqa: S603
        [OPENSSL or "openssl", "pkey", "-in", str(private_pem), "-pubout", "-outform", "DER"],
        capture_output=True,
        check=True,
    ).stdout
    return base64.b64encode(der).decode()


def git(*args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(  # noqa: S603
        [GIT or "git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60,
        check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _team_repository(run: Path) -> Path:
    """The team's "GitHub" repository: a bare repository whose path ends in owner/name.git
    (so Creator recognises a clone of it), holding the template with the team's plan."""
    bare = run / "github" / ORG / f"{REPO_NAME}.git"
    bare.parent.mkdir(parents=True)
    git("init", "-q", "--bare", "-b", "main", str(bare))
    work = run / "github-import"
    shutil.copytree(TEMPLATE, work)
    plan = work / "docs" / "PLAN.md"
    plan.write_text(
        plan.read_text().replace("The people whose lives this app should make better.", WHO)
    )
    who = ["-c", "user.name=PathCreators", "-c", "user.email=noreply@pathcreators.test"]
    git("init", "-q", "-b", "main", cwd=work)
    git("add", "-A", cwd=work)
    git(*who, "commit", "-q", "-m", "Start from the PathCreators template", cwd=work)
    git("push", "-q", str(bare), "main", cwd=work)
    return bare


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory, migrated_database_url: str, app_database_url: str
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("creator-commands-demo")
    for sub in ("home", "secrets", "logs", "bin", "key", "plugin-channel"):
        (run / sub).mkdir()
    assert CLAUDE is not None
    (run / "bin" / "claude").symlink_to(Path(CLAUDE).resolve())
    logs = run / "logs"
    secrets_dir = run / "secrets"
    (secrets_dir / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (secrets_dir / "credentials_master_key").write_text(base64.b64encode(os.urandom(32)).decode())
    pool_key = "sk-ant-fake-" + secrets.token_hex(16)
    (run / "pool_key").write_text(pool_key)

    # The plugin channel signed with a key made for this run; Creator "installed" in the PATH,
    # built like a release with that key's public half.
    subprocess.run(  # noqa: S603
        [str(REPO / "creator-plugin" / "package.sh"), str(run / "plugin-channel")],
        env={**os.environ, "CREATOR_RELEASE_KEY_DIR": str(run / "key")},
        check=True, capture_output=True, timeout=120,
    )  # fmt: skip
    public_key = _public_key_b64(run / "key" / "signing-key.pem")
    creator = run / "bin" / "creator"
    pkg = "github.com/estephanbe/pathcreators/cli/internal"
    ldflags = f"-X {pkg}/version.Version=1.0.0 -X {pkg}/release.SigningKey={public_key}"
    subprocess.run(  # noqa: S603
        [GO or "go", "build", "-ldflags", ldflags, "-o", str(creator), "."],
        cwd=REPO / "cli", check=True, timeout=300,
    )  # fmt: skip

    builder_email = f"maya-{uuid.uuid4().hex[:8]}@example.org"
    team_id = asyncio.run(_seed(migrated_database_url, builder_email))
    remote = _team_repository(run)
    stack = contextlib.ExitStack()
    oidc = FakeActionsOidc().start()
    stack.callback(oidc.stop)
    api_port, gw_port, up_port, trap_port, mobbin_port = free_ports(5)
    server_env = {
        **{
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PATHCREATORS", "ANTHROPIC", "MOBBIN"))
        },
        "PATHCREATORS_SECRETS_DIR": str(secrets_dir),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_AUTH_DEV_LOGIN_ENABLED": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": f"http://127.0.0.1:{api_port}",
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_GATEWAY_PUBLIC_URL": f"http://127.0.0.1:{gw_port}",
        "PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP": "false",
        "PATHCREATORS_CREATOR_PLUGIN_DIR": str(run / "plugin-channel"),
        "PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY": public_key,
        "PATHCREATORS_CREATOR_RELEASE_DIR": str(run / "no-release"),
        # GitHub Actions' token service, faked: the deploy callback verifies against it.
        "PATHCREATORS_DEPLOYMENTS_OIDC_ISSUER": oidc.issuer,
        "PATHCREATORS_GITHUB_ORG": ORG,
        # The design gateway's real Mobbin client, at the fake Mobbin.
        "PATHCREATORS_MOBBIN_MODE": "real",
        "PATHCREATORS_MOBBIN_API_URL": f"http://127.0.0.1:{mobbin_port}",
    }
    py = [sys.executable, "-m"]
    for argv in (
        [*py, "pathcreators.security.credentials", "put", POOL_KEY_NAME,
         "--kind", "anthropic_api_key", "--from-file", str(run / "pool_key")],
        [*py, "pathcreators.domain.upstreams", "add", UPSTREAM, "--type", "anthropic_api",
         "--base-url", f"http://127.0.0.1:{up_port}", "--credential", POOL_KEY_NAME],
    ):  # fmt: skip
        subprocess.run(argv, cwd=BACKEND, env=server_env, check=True, timeout=60)  # noqa: S603

    demo = Demo(
        run=run,
        api=f"http://127.0.0.1:{api_port}",
        gateway=f"http://127.0.0.1:{gw_port}",
        creator=creator,
        builder_email=builder_email,
        team_id=team_id,
        pool_key=pool_key,
        logs=logs,
        bodies=logs / "bodies.jsonl",
        trap_log=logs / "trap.jsonl",
        trap_port=trap_port,
        mobbin_log=logs / "mobbin.jsonl",
        remote=remote,
        runner=DeployRunner(api=f"http://127.0.0.1:{api_port}", remote=remote, oidc=oidc),
        owner_url=migrated_database_url,
    )
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--factory", "--no-access-log"]
    commands = {
        up_port: [*py, "tests.fakes.commands_upstream", "--port", str(up_port),
                  "--key-file", str(run / "pool_key"), "--log", str(logs / "upstream.jsonl"),
                  "--bodies", str(demo.bodies)],
        trap_port: [*py, "tests.gateway.fakes.egress_trap", "--port", str(trap_port),
                    "--log", str(demo.trap_log)],
        mobbin_port: [*py, "tests.fakes.mobbin", "--port", str(mobbin_port),
                      "--secrets-dir", str(secrets_dir), "--log", str(demo.mobbin_log)],
        api_port: [*uvicorn, "--port", str(api_port), "pathcreators.app:create_app"],
        gw_port: [*uvicorn, "--port", str(gw_port), "pathcreators.gateway.app:create_app"],
    }  # fmt: skip
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for port, argv in commands.items():
            log = logs / f"{port}.log"
            with log.open("wb") as out:
                proc = subprocess.Popen(  # noqa: S603
                    argv, cwd=BACKEND, env=server_env, stdout=out, stderr=subprocess.STDOUT
                )
            procs.append(proc)
            wait_for_port(port, proc, log)
            if port == mobbin_port:  # the gateway reads the key it writes
                for _ in range(100):
                    if (secrets_dir / "mobbin_api_key").exists():
                        break
                    time.sleep(0.05)
        demo.runner.start()
        stack.callback(demo.runner.stop)
        yield demo
    finally:
        stack.close()
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def creator(
    demo: Demo,
    *args: str,
    cwd: Path | None = None,
    stdin: str = "",
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(demo.creator), *args], env=demo.device_env(**(env or {})), cwd=cwd or demo.home,
        input=stdin, capture_output=True, text=True, timeout=240, check=False,
    )  # fmt: skip


def sign_in(demo: Demo) -> None:
    log = demo.logs / "login.log"
    with log.open("w") as out:
        login = subprocess.Popen(  # noqa: S603
            [str(demo.creator), "login", "--server", demo.api],
            env=demo.device_env(), stdout=out, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
    code = ""
    for _ in range(100):
        found = re.search(r"\b[B-Z]{4}-[B-Z]{4}\b", log.read_text())
        if found:
            code = found.group(0)
            break
        time.sleep(0.1)
    assert code, log.read_text()
    with httpx.Client(base_url=demo.api, timeout=15) as browser:
        csrf = browser.get("/api/auth/session").json()["csrf_token"]
        signed = browser.post(
            "/api/auth/dev-login", json={"email": demo.builder_email},
            headers={"X-CSRF-Token": csrf},
        )  # fmt: skip
        assert signed.status_code == 200, signed.text
        headers = {"X-CSRF-Token": signed.json()["csrf_token"]}
        assert browser.post(
            "/api/creator/device/lookup", json={"user_code": code}, headers=headers
        ).is_success
        approved = browser.post(
            "/api/creator/device/approve",
            json={"user_code": code, "team_id": str(demo.team_id)},
            headers=headers,
        )
        assert approved.status_code == 200, approved.text
    assert login.wait(timeout=60) == 0, log.read_text()


def events(stdout: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]


def first(found: list[dict[str, Any]], **match: str) -> dict[str, Any]:
    for e in found:
        if all(e.get(k) == v for k, v in match.items()):
            return e
    seen = [(e.get("type"), e.get("subtype")) for e in found]
    raise AssertionError(f"no event {match} in {seen}")


def tool_calls(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        b
        for e in found
        if e.get("type") == "assistant"
        for b in e["message"]["content"]
        if b.get("type") == "tool_use"
    ]


def tool_results(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        b
        for e in found
        if e.get("type") == "user" and isinstance(e["message"]["content"], list)
        for b in e["message"]["content"]
        if b.get("type") == "tool_result"
    ]


def result_text(block: dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if b.get("type") == "text")


def session(demo: Demo, prompt: str, *allowed: str) -> list[dict[str, Any]]:
    """One turn in Maya's Creator session (print mode stands in for the interactive TUI)."""
    extra = ["--allowedTools", *allowed] if allowed else []
    done = creator(
        demo, "--", "-p", prompt, "--output-format", "stream-json", "--verbose", *extra,
        cwd=demo.clone,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return events(done.stdout)


def status_line(demo: Demo, **env: str) -> str:
    """What Claude Code shows under the prompt: the status line command it runs."""
    stdin = json.dumps({"session_id": "s1", "cwd": str(demo.clone)})
    return creator(demo, "statusline", stdin=stdin, env=env).stdout.strip()


def say(text: str) -> None:
    sys.stdout.write(text + "\n")


def test_demo_inspire_then_put_it_live(demo: Demo) -> None:
    # Before: Maya signs in and runs setup (the plugin, and the design MCP server for Claude
    # Code with Creator's header helper), and her team's code is on her laptop.
    sign_in(demo)
    setup = creator(demo, "setup", "--yes")
    assert setup.returncode == 0, setup.stdout + setup.stderr
    registered = json.loads((demo.home / ".claude" / ".claude.json").read_text())["mcpServers"]
    design = registered["pathcreators"]
    assert design["url"] == f"{demo.gateway}/design/mcp", design
    assert design["headersHelper"] == f"{demo.creator} mcp-headers", design
    asyncio.run(_github_created(demo.owner_url, demo.team_id))
    git("clone", "-q", str(demo.remote), str(demo.clone))
    git("-C", str(demo.clone), "config", "user.name", "Maya Haddad")
    git("-C", str(demo.clone), "config", "user.email", demo.builder_email)

    session_settings = creator_folders.cache_dir(demo.home) / "session-settings.json"
    before = status_line(demo, NO_COLOR="1")
    say(f"\nStatus line before: {before}")
    assert before.endswith(f"· not live yet: {APP_URL} · runs Claude Code"), before

    # 1. /inspire onboarding: the skill reads the plan, searches flows and screens through the
    #    design gateway (Mobbin), and applies them to the team's app.
    found = session(demo, "/inspire onboarding")
    init = first(found, type="system", subtype="init")
    assert "faithtech:inspire" in init["slash_commands"], init["slash_commands"]
    servers = {s["name"]: s["status"] for s in init.get("mcp_servers", [])}
    assert servers.get("pathcreators") == "connected", init.get("mcp_servers")
    calls = tool_calls(found)
    assert [c["name"] for c in calls] == ["Read", FLOWS, SCREENS], calls
    assert calls[0]["input"]["file_path"] == f"{demo.clone}/docs/PLAN.md"
    assert calls[1]["input"] == {"query": "onboarding"}
    assert calls[2]["input"] == {"query": "onboarding", "limit": 4}
    results = tool_results(found)
    for block in results:
        assert not block.get("is_error"), block
    flows, screens = result_text(results[1]), result_text(results[2])
    assert flows.startswith('Mobbin flows for "onboarding" (web, '), flows
    assert screens.startswith('Mobbin screens for "onboarding" (web, 4 results)'), screens
    assert "Onboarding flow 1" in flows
    assert "Onboarding screen 1" in screens
    result = first(found, type="result")
    assert result.get("is_error") is False, result
    assert not result.get("permission_denials"), "the skill allows the design tools itself"
    reply = str(result["result"])
    assert "Onboarding flow 1" in reply
    assert "Onboarding screen 1" in reply
    assert f"How to apply it to your app, for {WHO.rstrip('.')}:" in reply
    assert "Shall I add the first one to the page?" in reply
    searched = [json.loads(line)["path"] for line in demo.mobbin_log.read_text().splitlines()]
    assert {"/v1/flows/search", "/v1/screens/search"} <= set(searched), searched
    say(f"\n> /inspire onboarding\n{reply}")

    # 2. "Yes, add the first suggestion": Claude edits the page.
    found = session(demo, APPLY_PROMPT, "Read", "Edit")
    assert [c["name"] for c in tool_calls(found)] == ["Read", "Edit"]
    assert NEW_HEADING in (demo.clone / "app" / "page.html").read_text()

    # 3. "Please commit and push my changes": the FaithTech skill commits, pushes and follows
    #    the deploy with creator deploy-status until it is live.
    assert demo.runner.alive(), demo.runner.errors
    found = session(demo, SHIP_PROMPT, *SHIP_ALLOWED)
    calls = tool_calls(found)
    assert [c["name"] for c in calls] == ["Skill", "Read", "Bash", "Bash", "Bash", "Bash"], calls
    assert calls[1]["input"]["file_path"].endswith("/skills/faithtech/ship.md")
    commands = [c["input"]["command"] for c in calls[2:]]
    assert commands == [
        "git add app/page.html", f'git commit -m "{COMMIT_MESSAGE}"', "git push origin main",
        "creator deploy-status --wait",
    ], commands  # fmt: skip
    head = git("-C", str(demo.clone), "rev-parse", "HEAD").strip()
    assert demo.runner.head() == head, "the commit is on main in the team's repository"
    followed = result_text(tool_results(found)[-1])
    say(f"\n> {SHIP_PROMPT}\n$ creator deploy-status --wait\n{followed}")
    assert f"Following the deploy of {head[:7]}." in followed
    assert f"✓ Live: {head[:7]} is live at {APP_URL}" in followed
    result = first(found, type="result")
    assert result.get("is_error") is False, result
    assert not result.get("permission_denials"), result
    assert "It's live." in str(result["result"])
    assert (head, "started", 202) in demo.runner.reports
    assert (head, "succeeded", 202) in demo.runner.reports

    # 4. The status line turns green with the live address (the follow refreshed the cache).
    line = status_line(demo)
    assert f"{GREEN}✓ app live: {APP_URL}{RESET}" in line, repr(line)
    say(f"Status line: {status_line(demo, NO_COLOR='1')}")
    settings = json.loads(session_settings.read_text())
    assert settings["statusLine"]["command"] == f"{demo.creator} statusline"
    once = creator(demo, "deploy-status", cwd=demo.clone)
    assert f"Deploy      {head[:7]} is live" in once.stdout, once.stdout + once.stderr

    # 5. The next change doesn't go live: Claude explains it from what deploy-status printed,
    #    and the status line says so (red), with the address that still serves the last one.
    demo.runner.outcomes.append("failed")
    page = demo.clone / "app" / "page.html"
    page.write_text(page.read_text().replace("Step 1 of 3", "Step 1 of 2"))
    found = session(demo, SHIP_PROMPT, *SHIP_ALLOWED)
    failed_head = git("-C", str(demo.clone), "rev-parse", "HEAD").strip()
    followed = result_text(tool_results(found)[-1])
    say(f"\n> {SHIP_PROMPT} (a deploy that fails)\n{followed}")
    assert f"✕ {failed_head[:7]} didn't go live: the deploy failed." in followed
    assert f"Your previous version ({head[:7]}) is still live at {APP_URL}" in followed
    assert f"/{ORG}/{REPO_NAME}/actions/runs/" in followed
    assert "--log-failed" in followed
    reply = str(first(found, type="result")["result"])
    assert "Your latest change didn't go live." in reply
    assert "didn't go live: the deploy failed." in reply, "the explanation reached Claude"
    line = status_line(demo)
    assert f"{RED}✕ last change didn't go live (the one before is still up): {APP_URL}" in line
    say(f"Status line: {status_line(demo, NO_COLOR='1')}")

    assert not demo.runner.errors, demo.runner.errors
    # Nothing left the machine, and no upstream or Mobbin key is on the builder's computer.
    assert demo.trap_log.read_text() == ""
    mobbin_key = (demo.run / "secrets" / "mobbin_api_key").read_text().strip()
    for path in demo.home.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            content = path.read_text(errors="ignore")
            assert demo.pool_key not in content, path
            assert mobbin_key not in content, path
