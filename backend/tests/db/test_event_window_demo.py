"""The E06.S4 demo, scripted: Maya works with the real Claude Code CLI through the gateway;
the event manager closes the window early and her next prompt fails politely ("event
closed"); he extends it and she continues. Then the same for suspending and restoring Maya,
and her whole team (EVT-03, GW-07, GW-08).

Every piece is the production code path, run as processes: the API (approval, device flow,
close / extend / suspend / restore), **two gateway replicas** sharing one Redis (database
access pipeline, Redis quota counters and the access-cache listener), the outbox subscriber
that publishes the invalidation, and the installed ``claude``. Only the model is fake (the fake
Anthropic API); browser steps are done over HTTP with the dev sign-in (local only).

The gateways cache access answers for **60 s** here (``builder_token_cache_seconds``' maximum),
so a refusal within seconds proves the Redis invalidation, not the cache running out, applied
it. Each prompt alternates replicas.

Sealed like ``test_quota_demo.py``: throwaway HOME / config dirs, ``HTTP(S)_PROXY`` at an
egress trap that must stay empty, fake keys generated per run. Skipped without ``claude``.
Ports are chosen at runtime (``tests/ports.py``). Between closing early and extending, E13.S1's
close job runs as the worker would: within the grace period it signs nobody out, so Maya
continues with the same token.

    cd backend && uv run pytest tests/db/test_event_window_demo.py -v -s
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import get_or_create_user, grant_role
from tests.ports import free_ports, wait_for_port

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
TAG = uuid.uuid4().hex[:6]
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # a credential name, not a key
UPSTREAM = f"anthropic-window-{TAG}"
CACHE_SECONDS = 60
TOO_SLOW = 20  # seconds: far below the 60 s cache, and the 1-minute acceptance criterion

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs the Claude Code CLI",
)

CLOSED = "PathCreators: event closed. The build window for Build Night Beirut has ended"
BUILDER_PAUSED = "PathCreators: your AI access is paused by the event team."
TEAM_PAUSED = "PathCreators: your team's AI access is paused by the event team."


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    external = os.environ.get("PATHCREATORS_TEST_REDIS_URL")
    if external:
        yield external
        return
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.community.redis import RedisContainer

    container = RedisContainer("redis:7-alpine")
    container.with_name(f"pc-test-redis-{uuid.uuid4().hex[:8]}")
    container.with_kwargs(labels={"com.pathcreators.purpose": "pytest"})
    container.ports["6379"] = ("127.0.0.1", None)  # type: ignore[assignment]
    with container:
        yield f"redis://127.0.0.1:{container.get_exposed_port(6379)}/0"


@dataclass
class Demo:
    run: Path
    api: str
    gateways: list[int]
    logs: Path
    event_id: uuid.UUID
    team_id: uuid.UUID
    maya_id: uuid.UUID
    maya_email: str
    manager_email: str
    trap_port: int
    trap_log: Path
    owner_url: str
    app_url: str
    token: str = ""
    turn: int = 0

    def gateway_log(self, port: int) -> str:
        return (self.logs / f"{port}.log").read_text()


async def _seed(owner_url: str, maya: str, manager: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """Build Night Beirut, AI access open for 2 hours more; team Lamplight (pending) with
    its leader and Maya, a builder."""
    engine = create_async_engine(owner_url)
    team_id, event_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    async with AsyncSession(engine) as session:
        ids = []
        for email in (f"lina-{team_id.hex[:8]}@example.org", maya, manager):
            user = await get_or_create_user(
                session, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
            ids.append(user.id)
        await session.commit()
    lead_id, maya_id, manager_id = ids
    async with engine.begin() as db:
        await db.execute(text("UPDATE upstreams SET enabled = false"))  # only ours serves
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Beirut', 'Asia/Beirut', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000,"
                " 200, 50)"
            ),
            {
                "id": event_id,
                "s": now - timedelta(hours=2),
                "e": now + timedelta(hours=3),
                "b": now - timedelta(hours=1),
                "wc": now + timedelta(hours=2),
            },
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:t, :e, 'Lamplight', :l, 'pending')"
            ),
            {"t": team_id, "e": event_id, "l": lead_id},
        )
        for uid, role, builder in ((lead_id, "leader", False), (maya_id, "member", True)):
            await db.execute(
                text(
                    "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
                    " VALUES (:t, :e, :u, :r, :b)"
                ),
                {"t": team_id, "e": event_id, "u": uid, "r": role, "b": builder},
            )
    async with AsyncSession(engine) as session:
        await grant_role(session, manager_id, Role.EVENT_MANAGER, event_id=event_id)
        await session.commit()
    await engine.dispose()
    return event_id, team_id, maya_id


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory,
    migrated_database_url: str,
    app_database_url: str,
    redis_url: str,
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("window-demo")
    for sub in ("secrets", "logs", "devices"):
        (run / sub).mkdir()
    logs = run / "logs"

    (run / "secrets" / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (run / "secrets" / "credentials_master_key").write_text(
        base64.b64encode(os.urandom(32)).decode()
    )
    (run / "pool_key").write_text("sk-ant-fake-" + secrets.token_hex(16))
    maya_email = f"maya-{uuid.uuid4().hex[:8]}@example.org"
    manager_email = f"sam-{uuid.uuid4().hex[:8]}@example.org"
    event_id, team_id, maya_id = asyncio.run(
        _seed(migrated_database_url, maya_email, manager_email)
    )
    api_port, gw_a, gw_b, up_port, trap_port = free_ports(5)
    server_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("PATHCREATORS", "ANTHROPIC"))},
        "PATHCREATORS_SECRETS_DIR": str(run / "secrets"),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_REDIS_URL": redis_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_AUTH_DEV_LOGIN_ENABLED": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": f"http://127.0.0.1:{api_port}",
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_GATEWAY_PUBLIC_URL": f"http://127.0.0.1:{gw_a}",
        "PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP": "false",
        "PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS": str(CACHE_SECONDS),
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
        gateways=[gw_a, gw_b],
        logs=logs,
        event_id=event_id,
        team_id=team_id,
        maya_id=maya_id,
        maya_email=maya_email,
        manager_email=manager_email,
        trap_port=trap_port,
        trap_log=logs / "trap.jsonl",
        owner_url=migrated_database_url,
        app_url=app_database_url,
    )
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--no-access-log", "--factory"]
    gateway_app = "pathcreators.gateway.app:create_app"
    commands = {
        up_port: [*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(up_port),
                  "--key-file", str(run / "pool_key"), "--log", str(logs / "upstream.jsonl")],
        trap_port: [*py, "tests.gateway.fakes.egress_trap", "--port", str(trap_port),
                    "--log", str(demo.trap_log)],
        api_port: [*uvicorn, "--port", str(api_port), "pathcreators.app:create_app"],
        gw_a: [*uvicorn, "--port", str(gw_a), gateway_app],
        gw_b: [*uvicorn, "--port", str(gw_b), gateway_app],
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
        yield demo
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()


def browser(demo: Demo, email: str) -> tuple[httpx.Client, dict[str, str]]:
    """A browser signed in with the dev sign-in (local only)."""
    client = httpx.Client(base_url=demo.api, timeout=15)
    csrf = client.get("/api/auth/session").json()["csrf_token"]
    signed = client.post(
        "/api/auth/dev-login", json={"email": email}, headers={"X-CSRF-Token": csrf}
    )
    assert signed.status_code == 200, signed.text
    return client, {"X-CSRF-Token": signed.json()["csrf_token"]}


def sign_in_device(demo: Demo) -> str:
    """Creator's device flow, done over HTTP: start, Maya approves in her browser, collect."""
    with httpx.Client(base_url=demo.api, timeout=15) as device:
        started = device.post(
            "/api/creator/device/code", data={"client_id": "creator", "device_name": "laptop"}
        ).json()
        page, csrf = browser(demo, demo.maya_email)
        try:
            approved = page.post(
                "/api/creator/device/approve",
                json={"user_code": started["user_code"], "team_id": str(demo.team_id)},
                headers=csrf,
            )
            assert approved.status_code == 200, approved.text
        finally:
            page.close()
        token = device.post(
            "/api/creator/device/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": started["device_code"],
                "client_id": "creator",
            },
        )
        assert token.status_code == 200, token.text
        value: str = token.json()["access_token"]
        return value


def prompt(demo: Demo) -> tuple[dict[str, Any], int]:
    """One Claude Code prompt from Maya's laptop, through the next gateway replica in turn.
    Returns the final result event and the replica's port."""
    assert CLAUDE is not None
    port = demo.gateways[demo.turn % 2]
    demo.turn += 1
    home = demo.run / "devices" / "maya"
    config = home / ".claude"
    config.mkdir(parents=True, exist_ok=True)
    helper = home / "token_helper.sh"
    if not helper.exists():
        helper.write_text(f"#!/bin/sh\nprintf '%s\\n' '{demo.token}'\n")
        helper.chmod(0o700)
        (config / "settings.json").write_text(json.dumps({"apiKeyHelper": str(helper)}))
    trap = f"http://127.0.0.1:{demo.trap_port}"
    env = {
        "HOME": str(home),
        "PATH": f"{Path(CLAUDE).resolve().parent}:/usr/local/bin:/usr/bin:/bin",
        "TERM": "dumb",
        "LANG": "C.UTF-8",
        "CLAUDE_CONFIG_DIR": str(config),
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "HTTPS_PROXY": trap,
        "HTTP_PROXY": trap,
        "https_proxy": trap,
        "http_proxy": trap,
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    }
    session = subprocess.run(  # noqa: S603 - our own argv, no shell
        [CLAUDE, "-p", "hello", "--output-format", "stream-json", "--verbose"],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    results = [
        e for e in map(json.loads, filter(lambda x: x.startswith("{"), session.stdout.splitlines()))
        if e.get("type") == "result"
    ]  # fmt: skip
    assert results, session.stdout[-2000:] + session.stderr[-2000:]
    result: dict[str, Any] = results[-1]
    return result, port


def works(demo: Demo) -> None:
    """Two prompts, one per replica, both answered by the (fake) model."""
    for _ in range(2):
        result, port = prompt(demo)
        assert result.get("is_error") is False, (port, result)
        assert "Mock upstream reply" in str(result.get("result")), result


def refused_on_both(demo: Demo, words: str, since: float) -> None:
    """The next prompt on each replica fails at once with ``words`` (a 429 Claude Code shows,
    without retrying), within ``TOO_SLOW`` seconds of the manager's click."""
    for _ in range(2):
        started = time.monotonic()
        result, port = prompt(demo)
        assert result.get("is_error") is True, (port, result)
        message = str(result.get("result"))
        assert "Request rejected (429)" in message, message
        assert words in message, message
        assert time.monotonic() - started < 30, "Claude Code must not retry a refusal"
        sys.stdout.write(f"  replica :{port} -> Claude Code said: {message}\n")
    elapsed = time.monotonic() - since
    assert elapsed < TOO_SLOW, f"took {elapsed:.1f} s; the cache alone would allow 60 s"


def wait_for_invalidation(demo: Demo, before: list[int]) -> None:
    """Both replicas received the Redis message (so the next prompt sees the change)."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        now = [demo.gateway_log(p).count("gateway.access_cache_dropped") for p in demo.gateways]
        if all(n > b for n, b in zip(now, before, strict=True)):
            return
        time.sleep(0.05)
    raise AssertionError("a gateway replica never heard about the change")


def drops(demo: Demo) -> list[int]:
    return [demo.gateway_log(p).count("gateway.access_cache_dropped") for p in demo.gateways]


def manager_does(demo: Demo, url: str, body: dict[str, Any] | None = None) -> float:
    """The event manager clicks a button on the event screen. Returns when (monotonic)."""
    before = drops(demo)
    page, csrf = browser(demo, demo.manager_email)
    try:
        clicked = time.monotonic()
        done = page.post(url, json=body or {}, headers=csrf)
        assert done.status_code == 200, done.text
    finally:
        page.close()
    wait_for_invalidation(demo, before)
    return clicked


async def _run_close_job(demo: Demo) -> int:
    """``event_close.cut_off`` for this event, as the worker runs it. Returns tokens revoked."""
    from pydantic import SecretStr

    from pathcreators.db.session import Database
    from pathcreators.db.settings import DatabaseSettings
    from pathcreators.gateway.window.close import close_due_events
    from pathcreators.security.device.settings import DeviceAuthSettings

    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(demo.app_url)))
    assert database is not None
    try:
        report = await close_due_events(
            database,
            now=datetime.now(UTC),
            grace=DeviceAuthSettings().grace(),
            lookback=timedelta(hours=72),
            event_id=demo.event_id,
        )
    finally:
        await database.dispose()
    return report.tokens_revoked


async def _audit_actions(owner_url: str, event_id: uuid.UUID) -> list[str]:
    engine = create_async_engine(owner_url)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT action FROM audit_events WHERE event_id = :e ORDER BY seq"),
                {"e": event_id},
            )
            return [r[0] for r in rows]
    finally:
        await engine.dispose()


def test_demo_close_early_extend_suspend_restore_with_claude_code(demo: Demo) -> None:
    out = sys.stdout.write
    event = f"/api/events/{demo.event_id}"
    team = f"{event}/teams/{demo.team_id}"

    # 0. The manager approves Lamplight (it gets its AI budget); Maya signs in her laptop.
    page, csrf = browser(demo, demo.manager_email)
    try:
        assert page.post(f"/api/teams/{demo.team_id}/approve", json={}, headers=csrf).is_success
    finally:
        page.close()
    demo.token = sign_in_device(demo)
    for _ in range(50):  # the outbox creates the team's quota
        result, _ = prompt(demo)
        if result.get("is_error") is False:
            break
        time.sleep(0.2)
    works(demo)
    out("\nMaya works through both gateway replicas.\n")

    # 1. Close the window early: her next prompt fails politely, on either replica.
    clicked = manager_does(demo, f"{event}/window/close", {"reason": "Venue is closing"})
    out("The manager closed AI access early.\n")
    refused_on_both(demo, CLOSED, clicked)
    # The worker's close job (E13.S1) runs meanwhile: within the grace period it signs nobody
    # out, so the extension below restores access with the same token.
    assert asyncio.run(_run_close_job(demo)) == 0

    # 2. Extend it (an hour past the event's end): she continues, with the same token.
    info_page, _ = browser(demo, demo.manager_email)
    try:
        ends_at = datetime.fromisoformat(info_page.get(event).json()["ends_at"])
    finally:
        info_page.close()
    manager_does(
        demo, f"{event}/window/extend", {"closes_at": (ends_at + timedelta(hours=1)).isoformat()}
    )
    out("The manager extended AI access; Maya continues.\n")
    works(demo)

    # 3. Suspend Maya, then restore her.
    clicked = manager_does(demo, f"{team}/members/{demo.maya_id}/suspend", {"reason": "Check"})
    out("The manager suspended Maya.\n")
    refused_on_both(demo, BUILDER_PAUSED, clicked)
    manager_does(demo, f"{team}/members/{demo.maya_id}/restore")
    works(demo)
    out("Restored; Maya continues.\n")

    # 4. Suspend the whole team, then restore it.
    clicked = manager_does(demo, f"{team}/suspend")
    out("The manager suspended Lamplight.\n")
    refused_on_both(demo, TEAM_PAUSED, clicked)
    manager_does(demo, f"{team}/restore")
    works(demo)
    out("Restored; Maya continues.\n\n")

    actions = asyncio.run(_audit_actions(demo.owner_url, demo.event_id))
    for expected in (
        "event.window_closed_early",
        "event.window_extended",
        "builder.ai_suspended",
        "builder.ai_restored",
        "team.ai_suspended",
        "team.ai_restored",
    ):
        assert expected in actions, actions
    assert demo.trap_log.read_text() == "", "Claude Code tried to reach the internet"
