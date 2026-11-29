"""The E13.S1 demo, scripted: close an event; Maya's prompts through the gateway, with the real
Claude Code CLI, fail with "event closed"; the close reminders are in Mailpit (CLS-01, CLS-03,
CLS-04).

1. Lamplight is approved; Maya signs her laptop in (device flow) and works with Claude Code.
2. The worker's ``event_close.reminders`` job sends the day-before reminder to Lina and Maya;
   run again, it sends nothing. We fast-forward to 50 minutes before the close (by moving the
   close in the database) and it sends the last-hour reminder. All four are in a real Mailpit.
3. The event manager closes AI access early: her next prompt fails at once with "event closed"
   (429, no retry). The worker's ``event_close.cut_off`` job signs nobody out within the
   grace period; past it (fast-forwarded), it revokes her token, and the gateway still says
   "event closed" for it (it would otherwise be "sign in again", 401).
4. The manager extends AI access: her revoked token stays dead and Claude Code tells her to run
   ``creator login``. She signs in again and continues.

Every piece is the production code path: the API and the gateway as processes (database
access pipeline), the jobs on the Procrastinate worker runner, SMTP to Mailpit, the installed
``claude``. Only the model is fake (the fake Anthropic API); browser steps go over HTTP with the
dev sign-in (local only). Sealed like ``test_event_window_demo.py``: throwaway HOME, an egress
trap that must stay empty, fake keys generated per run. Every port is picked free at run time.
Skipped without ``claude``.

    cd backend && uv run pytest tests/db/test_event_close_demo.py -v -s
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import get_or_create_user, grant_role
from pathcreators.jobs.registry import JobContext, install_jobs, load_jobs
from pathcreators.jobs.runner import ProcrastinateRunner
from pathcreators.settings import get_settings

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
TAG = uuid.uuid4().hex[:6]
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # a credential name, not a key
UPSTREAM = f"anthropic-close-{TAG}"
MAILPIT_IMAGE = "axllent/mailpit:v1.34.0"

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs the Claude Code CLI",
)

CLOSED = "PathCreators: event closed. The build window for Build Night Beirut has ended"
SIGN_IN_AGAIN = "run `creator login` to sign in again"


def free_port() -> int:
    """A port nobody listens on right now (the OS picks it), never a fixed one."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def wait_for_port(port: int, proc: subprocess.Popen[bytes], log: Path) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"process on {port} exited:\n{log.read_text()[-3000:]}")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError(f"nothing listening on {port}")


@pytest.fixture(scope="module")
def mailpit() -> Iterator[tuple[int, str]]:
    """A real Mailpit, like the compose stack's: (SMTP port, web/API URL), on 127.0.0.1."""
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.wait_strategies import LogMessageWaitStrategy

    container = DockerContainer(MAILPIT_IMAGE)
    container.with_name(f"pc-test-mailpit-{uuid.uuid4().hex[:8]}")
    container.with_env("MP_DISABLE_VERSION_CHECK", "true")
    container.with_kwargs(labels={"com.pathcreators.purpose": "pytest"})
    container.with_exposed_ports(1025, 8025)
    container.ports["1025"] = ("127.0.0.1", None)  # type: ignore[assignment]
    container.ports["8025"] = ("127.0.0.1", None)  # type: ignore[assignment]
    container.waiting_for(LogMessageWaitStrategy("accessible via").with_startup_timeout(30))
    with container:
        yield (
            int(container.get_exposed_port(1025)),
            (f"http://127.0.0.1:{container.get_exposed_port(8025)}"),
        )


def _get_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - our own container
        return json.load(response)


def mailpit_subjects(web: str, to: str) -> list[str]:
    query = urllib.parse.quote(f'to:"{to}"')
    messages = _get_json(f"{web}/api/v1/search?query={query}")["messages"]
    return sorted(m["Subject"] for m in messages)


def mailpit_text(web: str, to: str, subject_start: str) -> str:
    query = urllib.parse.quote(f'to:"{to}"')
    for m in _get_json(f"{web}/api/v1/search?query={query}")["messages"]:
        if m["Subject"].startswith(subject_start):
            body: str = _get_json(f"{web}/api/v1/message/{m['ID']}")["Text"]
            return body
    raise AssertionError(f"no email to {to} starting {subject_start!r}")


@dataclass
class Demo:
    run: Path
    api: str
    gateway: int
    logs: Path
    event_id: uuid.UUID
    team_id: uuid.UUID
    lina_email: str
    maya_email: str
    manager_email: str
    trap_port: int
    trap_log: Path
    owner_url: str
    app_url: str
    token: str = ""

    def gateway_log(self) -> str:
        return (self.logs / f"{self.gateway}.log").read_text()


async def _seed(owner_url: str, lina: str, maya: str, manager: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Build Night Beirut (Asia/Beirut): AI access opened 2 hours ago and closes in 23 hours;
    team Lamplight (pending) with Lina, its leader, and Maya, a builder."""
    engine = create_async_engine(owner_url)
    team_id, event_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    async with AsyncSession(engine) as session:
        ids = []
        for email in (lina, maya, manager):
            user = await get_or_create_user(
                session, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
            ids.append(user.id)
        await session.commit()
    lead_id, maya_id, manager_id = ids
    async with engine.begin() as db:
        await db.execute(text("TRUNCATE procrastinate.procrastinate_jobs CASCADE"))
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
                "e": now + timedelta(hours=25),
                "b": now - timedelta(hours=1),
                "wc": now + timedelta(hours=23),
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
    return event_id, team_id


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory, migrated_database_url: str, app_database_url: str
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("close-demo")
    for sub in ("secrets", "logs", "devices"):
        (run / sub).mkdir()
    logs = run / "logs"
    (run / "secrets" / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (run / "secrets" / "credentials_master_key").write_text(
        base64.b64encode(os.urandom(32)).decode()
    )
    (run / "pool_key").write_text("sk-ant-fake-" + secrets.token_hex(16))
    emails = [f"{who}-{uuid.uuid4().hex[:8]}@example.org" for who in ("lina", "maya", "sam")]
    event_id, team_id = asyncio.run(_seed(migrated_database_url, *emails))
    api_port, gw_port, up_port, trap_port = (free_port() for _ in range(4))
    server_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("PATHCREATORS", "ANTHROPIC"))},
        "PATHCREATORS_SECRETS_DIR": str(run / "secrets"),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_AUTH_DEV_LOGIN_ENABLED": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": f"http://127.0.0.1:{api_port}",
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_GATEWAY_PUBLIC_URL": f"http://127.0.0.1:{gw_port}",
        "PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP": "false",
        # No Redis here: with no cache, each prompt reads the database (E06.S4's demo proves
        # the Redis invalidation).
        "PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS": "0",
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
        gateway=gw_port,
        logs=logs,
        event_id=event_id,
        team_id=team_id,
        lina_email=emails[0],
        maya_email=emails[1],
        manager_email=emails[2],
        trap_port=trap_port,
        trap_log=logs / "trap.jsonl",
        owner_url=migrated_database_url,
        app_url=app_database_url,
    )
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--no-access-log", "--factory"]
    commands = {
        up_port: [*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(up_port),
                  "--key-file", str(run / "pool_key"), "--log", str(logs / "upstream.jsonl")],
        trap_port: [*py, "tests.gateway.fakes.egress_trap", "--port", str(trap_port),
                    "--log", str(demo.trap_log)],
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


def manager_does(demo: Demo, url: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    page, csrf = browser(demo, demo.manager_email)
    try:
        done = page.post(url, json=body or {}, headers=csrf)
        assert done.status_code == 200, done.text
        result: dict[str, Any] = done.json()
        return result
    finally:
        page.close()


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


def prompt(demo: Demo) -> dict[str, Any]:
    """One Claude Code prompt from Maya's laptop. Its apiKeyHelper prints her current token."""
    assert CLAUDE is not None
    home = demo.run / "devices" / "maya"
    config = home / ".claude"
    config.mkdir(parents=True, exist_ok=True)
    (home / "token").write_text(demo.token)
    helper = home / "token_helper.sh"
    if not helper.exists():
        helper.write_text(f"#!/bin/sh\ncat '{home / 'token'}'\n")
        helper.chmod(0o700)
        (config / "settings.json").write_text(json.dumps({"apiKeyHelper": str(helper)}))
    trap = f"http://127.0.0.1:{demo.trap_port}"
    env = {
        "HOME": str(home),
        "PATH": f"{Path(CLAUDE).resolve().parent}:/usr/local/bin:/usr/bin:/bin",
        "TERM": "dumb",
        "LANG": "C.UTF-8",
        "CLAUDE_CONFIG_DIR": str(config),
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{demo.gateway}",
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
    return result


def works(demo: Demo) -> None:
    result = prompt(demo)
    assert result.get("is_error") is False, result
    assert "Mock upstream reply" in str(result.get("result")), result


def refused(demo: Demo, words: str) -> str:
    """The next prompt fails at once with ``words``: a 429 Claude Code shows without retrying."""
    started = time.monotonic()
    result = prompt(demo)
    assert result.get("is_error") is True, result
    message = str(result.get("result"))
    assert "Request rejected (429)" in message, message
    assert words in message, message
    assert time.monotonic() - started < 30, "Claude Code must not retry a refusal"
    return message


async def _run_worker_job(demo: Demo, name: str) -> None:
    """Queue ``name`` and let the Procrastinate worker run it, as in production."""
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(demo.app_url)))
    assert database is not None
    runner = ProcrastinateRunner.for_database(
        demo.app_url, application_name="pytest-worker", pool_size=3
    )
    install_jobs(runner, JobContext(database, runner))
    try:
        await runner.open()
        await runner.defer(name, {"event_id": str(demo.event_id)})
        await runner.run_until_idle()
    finally:
        await runner.close()
        await database.dispose()


async def _db(demo: Demo, sql: str, **params: Any) -> list[Any]:
    engine = create_async_engine(demo.owner_url)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        await engine.dispose()


def run_job(demo: Demo, name: str) -> None:
    asyncio.run(_run_worker_job(demo, name))


def sql(demo: Demo, statement: str, **params: Any) -> list[Any]:
    return asyncio.run(_db(demo, statement, **params))


@pytest.fixture
def worker_env(
    demo: Demo, mailpit: tuple[int, str], monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """The worker's settings in this process: SMTP to Mailpit. Outbox dispatch stays with the
    API process (it drains on its next commit)."""
    smtp_port, web = mailpit
    monkeypatch.setenv("PATHCREATORS_EMAIL_TRANSPORT", "smtp")
    monkeypatch.setenv("PATHCREATORS_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("PATHCREATORS_SMTP_PORT", str(smtp_port))
    monkeypatch.setenv("PATHCREATORS_AUTH_PUBLIC_BASE_URL", demo.api)
    get_settings.cache_clear()
    load_jobs()

    async def later(database: Database) -> None:
        return None

    outbox.set_dispatch_trigger(later)
    yield web
    outbox.set_dispatch_trigger(None)
    get_settings.cache_clear()


def test_demo_close_an_event_prompts_fail_and_the_reminders_are_in_mailpit(
    demo: Demo, worker_env: str
) -> None:
    out = sys.stdout.write
    web = worker_env
    event = f"/api/events/{demo.event_id}"

    # 1. Lamplight is approved (it gets its AI budget); Maya signs in her laptop and works.
    manager_does(demo, f"/api/teams/{demo.team_id}/approve")
    demo.token = sign_in_device(demo)
    for _ in range(50):  # the API's outbox creates the team's quota
        if prompt(demo).get("is_error") is False:
            break
        time.sleep(0.2)
    works(demo)
    out("\nMaya works with Claude Code through the gateway.\n")

    # 2. The close reminders: the day before, then the last hour; never twice.
    run_job(demo, "event_close.reminders")
    run_job(demo, "event_close.reminders")
    day = "AI access for Build Night Beirut ends "
    for who in (demo.lina_email, demo.maya_email):
        subjects = mailpit_subjects(web, who)
        assert len(subjects) == 1, subjects
        assert subjects[0].startswith(day), subjects
    sql(
        demo,
        "UPDATE events SET window_closes_at = now() + interval '50 minutes' WHERE id = :e",
        e=demo.event_id,
    )  # fast-forward: 50 minutes before the close
    run_job(demo, "event_close.reminders")
    run_job(demo, "event_close.reminders")
    hour = "1 hour left: AI access for Build Night Beirut ends at "
    for who in (demo.lina_email, demo.maya_email):
        subjects = mailpit_subjects(web, who)
        assert len(subjects) == 2, subjects
        assert subjects[0].startswith(hour), subjects
        assert subjects[1].startswith(day), subjects
    body = mailpit_text(web, demo.maya_email, hour)
    for words in (
        "(Asia/Beirut time)",
        "Commit and push your changes",
        "your repository stays in FaithTech's GitHub",
        "choose Board, then Export",
        "Your team page shows what happens next",
        f"{demo.api}/teams/{demo.team_id}",
    ):
        assert words in body, (words, body)
    # The close policy (E13.S2) is on: the reminder says what happens after the event.
    for words in (
        "move it to their own GitHub account within 30 days",
        "It stays online for 14 days after the event",
        "We delete the database 30 days after the event.",
    ):
        assert words in body, (words, body)
    out(f"Mailpit has 2 reminders each for Lina and Maya: {subjects}\n")

    # 3. The manager closes AI access early: refused at once. The worker's close job runs, but
    #    signs nobody out within the grace period (an extension then just restores access).
    manager_does(demo, f"{event}/window/close", {"reason": "Venue is closing"})
    message = refused(demo, CLOSED)
    out(f"Closed. Claude Code said: {message}\n")
    run_job(demo, "event_close.cut_off")
    assert sql(
        demo, "SELECT revoked_at FROM builder_tokens WHERE event_id = :e", e=demo.event_id
    ) == [(None,)]

    # Fast-forward past the grace period (by moving the close back); the job revokes her token,
    # and the gateway still says "event closed" for it, not "sign in again".
    sql(
        demo,
        "UPDATE events SET window_closes_at = now() - interval '61 minutes',"
        " window_closed_early_at = now() - interval '61 minutes' WHERE id = :e",
        e=demo.event_id,
    )
    run_job(demo, "event_close.cut_off")
    revoked = sql(
        demo,
        "SELECT t.revoked_reason, c.closure_id IS NOT NULL FROM builder_tokens t LEFT JOIN"
        " closed_builder_tokens c ON c.token_id = t.id WHERE t.event_id = :e",
        e=demo.event_id,
    )
    assert [tuple(r) for r in revoked] == [("event_closed", True)]
    message = refused(demo, CLOSED)
    assert "gateway.token_revoked_at_close" in demo.gateway_log()  # the revoked-token path
    out(f"Cut off after the grace period. Claude Code said: {message}\n")
    run_job(demo, "event_close.cut_off")  # safe to re-run: nothing more happens
    assert sql(
        demo, "SELECT tokens_revoked FROM access_closures WHERE event_id = :e", e=demo.event_id
    ) == [(1,)]

    # 4. The manager extends AI access: the old sign-in stays revoked, and Claude Code says to
    #    run `creator login`. After signing in again, Maya continues.
    info, _ = browser(demo, demo.manager_email)
    try:
        ends_at = datetime.fromisoformat(info.get(event).json()["ends_at"])
    finally:
        info.close()
    manager_does(demo, f"{event}/window/extend", {"closes_at": ends_at.isoformat()})
    message = refused(demo, SIGN_IN_AGAIN)
    out(f"Extended. Claude Code said: {message}\n")
    demo.token = sign_in_device(demo)
    works(demo)
    out("Maya signed in again and continues.\n\n")

    actions = [
        r[0]
        for r in sql(
            demo,
            "SELECT action FROM audit_events WHERE event_id = :e ORDER BY seq",
            e=demo.event_id,
        )
    ]
    for expected in (
        "event.close_reminder_sent",
        "event.window_closed_early",
        "builder_token.revoked",
        "event.access_closed",
        "event.window_extended",
    ):
        assert expected in actions, actions
    assert actions.count("event.close_reminder_sent") == 4
    types = [
        r[0]
        for r in sql(
            demo, "SELECT type FROM outbox_events WHERE event_id = :e ORDER BY seq", e=demo.event_id
        )
    ]
    assert types.count("event.access_closed") == 1, types
    assert demo.trap_log.read_text() == "", "Claude Code tried to reach the internet"
