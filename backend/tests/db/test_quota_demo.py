"""The E06.S3 demo, scripted: a manager approves the team, which gives it an AI budget; the
budget is set tiny; the builder runs a few prompts with the real Claude Code CLI; ``creator
status`` shows the bar fill; then Claude reports that the team quota is reached.

Every piece is the production code path, run as processes: the API (approval, device flow,
``/api/ai-usage``), the gateway (database-backed access pipeline, **Redis** quota counters,
metering into Postgres, upstream from the ``upstreams`` table with its key from the encrypted
store), the outbox subscriber that creates the quota, the quota admin command, the built
``creator`` binary and the installed ``claude``. Only the model is fake (the fake Anthropic
API) and the browser steps are done over HTTP with the dev sign-in (local only).

Sealed like ``test_creator_demo.py``: throwaway HOME / config dirs, Creator's file store,
``HTTP(S)_PROXY`` at an egress trap that must stay empty, fake keys generated per run.

Skipped without ``go`` or ``claude``. Ports are chosen at runtime (``tests/ports.py``).

    cd backend && uv run pytest tests/db/test_quota_demo.py -v -s
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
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
from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import pytest
from redis import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import get_or_create_user, grant_role
from pathcreators.spend.costs import fixed_costs_of
from pathcreators.spend.model import DEFAULT_PRICES, ai_budget_micros
from tests.ports import free_ports, wait_for_port

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
GO = shutil.which("go")
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
TAG = uuid.uuid4().hex[:6]  # unique names: other tests share the database
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # a credential name, not a key
UPSTREAM = f"anthropic-quota-{TAG}"
_WINDOW = datetime(2030, 1, 1, tzinfo=UTC)
EXPECTED_BUDGET_MICROS = ai_budget_micros(
    50,
    fixed_costs_of(
        SimpleNamespace(
            window_opens_at=_WINDOW,
            window_closes_at=_WINDOW + timedelta(hours=5),
            ends_at=_WINDOW + timedelta(hours=6),  # the event ends an hour after AI access
            quota_design_requests=200,
            spend_cap_usd=50,
        ),
        DEFAULT_PRICES,
    ),
)
"""E13.S3: the spend cap (50 USD) minus a team's fixed costs from set-up to teardown, for the
demo's 5-hour window in an event that ends an hour later (the team is approved after set-up
starts, so only the window and the end matter)."""
EXPECTED_BUDGET_TEXT = (
    f"${round(EXPECTED_BUDGET_MICROS / 1e6, 4):.2f}"  # as `creator status` shows it
)

pytestmark = pytest.mark.skipif(
    GO is None or CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs go (to build creator) and the Claude Code CLI",
)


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
    gateway: str
    creator: Path
    builder_email: str
    manager_email: str
    team_id: uuid.UUID
    trap_port: int
    upstream_log: Path
    trap_log: Path
    logs: Path
    server_env: dict[str, str]
    owner_url: str
    redis_url: str

    def device_env(self) -> dict[str, str]:
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(self.run / "home"),
            "XDG_CONFIG_HOME": str(self.run / "home" / ".config"),
            "CLAUDE_CONFIG_DIR": str(self.run / "home" / ".claude"),
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            "PATH": f"{self.run / 'bin'}:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }


async def _seed(owner_url: str, builder: str, manager: str) -> uuid.UUID:
    """An event whose AI window is open, and a *pending* team with one builder. The event's
    defaults: 2M tokens, 2000 requests, spend cap 50 USD."""
    engine = create_async_engine(owner_url)
    team_id, event_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    async with AsyncSession(engine) as session:
        ids = []
        for email in (f"lead-{team_id.hex[:8]}@example.org", builder, manager):
            user = await get_or_create_user(
                session, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
            ids.append(user.id)
        await session.commit()
    lead_id, builder_id, manager_id = ids
    async with engine.begin() as db:
        # Only this demo's upstream serves: other tests in the session registered theirs.
        await db.execute(text("UPDATE upstreams SET enabled = false"))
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
                "s": now - timedelta(hours=1),
                "e": now + timedelta(hours=5),
                "b": now - timedelta(minutes=30),
                "wc": now + timedelta(hours=4),
            },
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:t, :e, 'Lamplight', :l, 'pending')"
            ),
            {"t": team_id, "e": event_id, "l": lead_id},
        )
        for uid, role, is_builder in ((lead_id, "leader", False), (builder_id, "member", True)):
            await db.execute(
                text(
                    "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
                    " VALUES (:t, :e, :u, :r, :b)"
                ),
                {"t": team_id, "e": event_id, "u": uid, "r": role, "b": is_builder},
            )
    async with AsyncSession(engine) as session:
        await grant_role(session, manager_id, Role.EVENT_MANAGER, event_id=event_id)
        await session.commit()
    await engine.dispose()
    return team_id


async def _scalar(owner_url: str, sql: str, **params: Any) -> Any:
    engine = create_async_engine(owner_url)
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text(sql), params)).scalar()
    finally:
        await engine.dispose()


def scalar(demo: Demo, sql: str, **params: Any) -> Any:
    return asyncio.run(_scalar(demo.owner_url, sql, **params))


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory,
    migrated_database_url: str,
    app_database_url: str,
    redis_url: str,
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("quota-demo")
    for sub in ("home", "secrets", "logs", "work", "bin"):
        (run / sub).mkdir()
    assert CLAUDE is not None
    (run / "bin" / "claude").symlink_to(Path(CLAUDE).resolve())
    logs = run / "logs"
    secrets_dir = run / "secrets"
    (secrets_dir / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (secrets_dir / "credentials_master_key").write_text(base64.b64encode(os.urandom(32)).decode())
    (run / "pool_key").write_text("sk-ant-fake-" + secrets.token_hex(16))

    creator = run / "creator"
    subprocess.run(  # noqa: S603
        [GO or "go", "build", "-o", str(creator), "."], cwd=REPO / "cli", check=True, timeout=300
    )
    builder_email = f"daniel-{uuid.uuid4().hex[:8]}@example.org"
    manager_email = f"sam-{uuid.uuid4().hex[:8]}@example.org"
    team_id = asyncio.run(_seed(migrated_database_url, builder_email, manager_email))
    api_port, gw_port, up_port, trap_port = free_ports(4)
    server_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("PATHCREATORS", "ANTHROPIC"))},
        "PATHCREATORS_SECRETS_DIR": str(secrets_dir),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_REDIS_URL": redis_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_AUTH_DEV_LOGIN_ENABLED": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": f"http://127.0.0.1:{api_port}",
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_GATEWAY_PUBLIC_URL": f"http://127.0.0.1:{gw_port}",
        "PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP": "false",
        # Shorter than the defaults (5 s, 10 s) only to keep the demo quick.
        "PATHCREATORS_METERING_FLUSH_SECONDS": "0.5",
        "PATHCREATORS_QUOTA_CACHE_SECONDS": "1",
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
        manager_email=manager_email,
        team_id=team_id,
        trap_port=trap_port,
        upstream_log=logs / "upstream.jsonl",
        trap_log=logs / "trap.jsonl",
        logs=logs,
        server_env=server_env,
        owner_url=migrated_database_url,
        redis_url=redis_url,
    )
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--no-access-log", "--factory"]
    commands = {
        up_port: [*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(up_port),
                  "--key-file", str(run / "pool_key"), "--log", str(demo.upstream_log)],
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


def creator(demo: Demo, *args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(demo.creator), *args],
        env=demo.device_env(),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def quota_cli(demo: Demo, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pathcreators.gateway.quota", *args],
        cwd=BACKEND,
        env=demo.server_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return done.stdout


def sign_in(demo: Demo) -> None:
    log = demo.logs / "login.log"
    with log.open("w") as out:
        login = subprocess.Popen(  # noqa: S603
            [str(demo.creator), "login", "--server", demo.api],
            env=demo.device_env(),
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
        )
    code = ""
    for _ in range(100):
        found = re.search(r"\b[B-Z]{4}-[B-Z]{4}\b", log.read_text())
        if found:
            code = found.group(0)
            break
        time.sleep(0.1)
    assert code, log.read_text()
    page, csrf = browser(demo, demo.builder_email)
    try:
        assert page.post(
            "/api/creator/device/lookup", json={"user_code": code}, headers=csrf
        ).is_success
        approved = page.post(
            "/api/creator/device/approve",
            json={"user_code": code, "team_id": str(demo.team_id)},
            headers=csrf,
        )
        assert approved.status_code == 200, approved.text
    finally:
        page.close()
    assert login.wait(timeout=60) == 0, log.read_text()


def prompt(demo: Demo, n: int) -> dict[str, Any]:
    """One Claude Code prompt (writes a file through the gateway); its final result event."""
    assert CLAUDE is not None
    target = demo.run / "work" / f"step-{n}.txt"
    session = subprocess.run(  # noqa: S603
        [CLAUDE, "-p", f"MOCK:WRITE path={target} content=step {n}", "--allowedTools", "Write",
         "--output-format", "stream-json", "--verbose"],
        cwd=demo.run / "work",
        env=demo.device_env(),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )  # fmt: skip
    results = [
        e for e in map(json.loads, filter(None, session.stdout.splitlines()))
        if e.get("type") == "result"
    ]  # fmt: skip
    assert results, session.stdout[-2000:] + session.stderr[-2000:]
    result: dict[str, Any] = results[-1]
    return result


def status(demo: Demo) -> dict[str, Any]:
    time.sleep(1.5)  # the gateway flushes usage every 0.5 s in this run
    done = creator(demo, "status", "--json")
    assert done.returncode == 0, done.stderr
    body: dict[str, Any] = json.loads(done.stdout)
    return body


def test_demo_tiny_quota_fills_until_claude_says_team_quota_reached(demo: Demo) -> None:
    # 1. The event manager approves the team: the outbox gives it an AI budget from the
    #    event's defaults (spend cap 50 USD minus a team's fixed costs, E13.S3).
    manager, csrf = browser(demo, demo.manager_email)
    try:
        approved = manager.post(f"/api/teams/{demo.team_id}/approve", json={}, headers=csrf)
        assert approved.status_code == 200, approved.text
        budget = None
        for _ in range(50):
            budget = scalar(
                demo, "SELECT budget_micros FROM team_quotas WHERE team_id = :t", t=demo.team_id
            )
            if budget is not None:
                break
            time.sleep(0.2)
        assert budget == EXPECTED_BUDGET_MICROS
        page = manager.get(f"/api/ai-usage/teams/{demo.team_id}").json()
        assert (page["budget_usd"], page["percent_used"]) == (
            round(EXPECTED_BUDGET_MICROS / 1e6, 4),
            0,
        )
    finally:
        manager.close()

    # 2. The builder signs in and sets up Claude Code with Creator.
    sign_in(demo)
    assert creator(demo, "setup", "--yes").returncode == 0
    first = creator(demo, "status")
    assert f"AI budget   [....................]   0% used  ($0.00 of {EXPECTED_BUDGET_TEXT})" in (
        first.stdout
    ), first.stdout

    # 3. One prompt shows what a prompt costs here; then the manager sets the budget tiny:
    #    about three more prompts' worth.
    assert prompt(demo, 0).get("is_error") is False
    used = status(demo)["used_usd"]
    assert used > 0
    tiny = round(used * 4, 6)
    shown = quota_cli(demo, "set", str(demo.team_id), "--budget-usd", str(tiny))
    assert "Lamplight: Your team has used 2" in shown, shown  # ~25 % of the tiny budget
    time.sleep(1.5)  # the gateway's quota cache (1 s in this run)

    # 4. A few prompts: the bar fills ...
    percents = [status(demo)["percent_used"]]
    refusal: dict[str, Any] | None = None
    for n in range(1, 9):
        result = prompt(demo, n)
        if result.get("is_error"):
            refusal = result
            break
        percents.append(status(demo)["percent_used"])
    sys.stdout.write(f"\nThe bar after each prompt (% of the tiny budget): {percents}\n")
    assert percents == sorted(percents), percents
    assert len(set(percents)) >= 3, f"the bar should visibly fill: {percents}"

    # 5. ... until Claude reports that the team quota is reached.
    assert refusal is not None, f"never refused; percents {percents}"
    message = str(refusal.get("result"))
    assert "Request rejected (429)" in message
    assert "PathCreators: team quota reached." in message
    # The refused prompt's first request went through and pushed the live counter past the
    # budget; its usage reaches Postgres (what "creator status" shows) at the next flush.
    deadline = time.monotonic() + 15
    while status(demo)["percent_used"] < 100 and time.monotonic() < deadline:
        pass
    final = creator(demo, "status")
    sys.stdout.write(f"Claude Code said: {message}\n\n$ creator status\n{final.stdout}\n")
    assert "[####################] 100% used" in final.stdout, final.stdout
    assert "AI is paused" in final.stdout
    calls = len(demo.upstream_log.read_text().splitlines())
    again = prompt(demo, 99)
    assert again.get("is_error") is True
    assert len(demo.upstream_log.read_text().splitlines()) == calls, "refused before upstream"

    # Usage is in Postgres (per builder, team, event and upstream) and the live counters in
    # Redis; nothing left the machine.
    rows = scalar(
        demo,
        "SELECT count(*) FROM ai_usage_records WHERE team_id = :t AND upstream = :u"
        " AND builder_id IS NOT NULL AND cost_micros > 0",
        t=demo.team_id,
        u=UPSTREAM,
    )
    assert rows >= len(percents)
    live = Redis.from_url(demo.redis_url).hget(f"pc:gw:quota:{{{demo.team_id}}}", "used")
    assert live is not None
    assert int(live) >= tiny * 1_000_000 * 0.99
    assert demo.trap_log.read_text() == ""
