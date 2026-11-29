"""The E06.S7 demo, scripted: a Claude Code session runs; the admin disables the primary
upstream mid-session; the next answers come from the fallback; the console data shows which
upstream served each request.

Every piece is the production code path, run as processes: the API (credentials, the routing
admin API, approval, the device flow, the console's usage view), the gateway (database-backed
access pipeline, Redis health, quota counters and the routing version, the upstream list and
the event's routing policy from Postgres, keys from the encrypted store, metering into
Postgres) and the installed ``claude``. Upstreams: the fake Anthropic API as the primary (tier
1) and fake **Amazon Bedrock** as the fallback (tier 2; the gateway signs with SigV4 and the
fake verifies it). Only the models are fake.

Sealed like the other demos: throwaway HOME and Claude Code config, ``HTTP(S)_PROXY`` at an
egress trap that must stay empty, fake keys generated per run.

Skipped without ``claude``. Ports come from this story's block (59680-59699).

    cd backend && uv run pytest tests/db/test_routing_demo.py -v -s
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

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
PORTS = range(59680, 59700)
TAG = uuid.uuid4().hex[:6]
PRIMARY = f"demo-primary-{TAG}"
FALLBACK = f"demo-bedrock-{TAG}"
BEDROCK_MODEL = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"
STEPS = 8

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs the Claude Code CLI",
)


def free_ports(count: int) -> list[int]:
    found = []
    for port in PORTS:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        found.append(port)
        if len(found) == count:
            return found
    raise RuntimeError("no free ports left in 59680-59699")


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
    event_id: uuid.UUID
    team_id: uuid.UUID
    admin: str
    manager: str
    builder: str
    trap_port: int
    upstream_url: str
    bedrock_url: str
    primary_log: Path
    bedrock_log: Path
    trap_log: Path
    pool_key: str
    bedrock_credential: str

    def device_env(self) -> dict[str, str]:
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(self.run / "home"),
            "CLAUDE_CONFIG_DIR": str(self.run / "claude-config"),
            "PATH": f"{Path(CLAUDE or 'claude').resolve().parent}:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "ANTHROPIC_BASE_URL": self.gateway,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }


async def _seed(
    owner_url: str, admin: str, manager: str, builder: str
) -> tuple[uuid.UUID, uuid.UUID]:
    engine = create_async_engine(owner_url)
    team_id, event_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    async with AsyncSession(engine) as session:
        ids = []
        for email in (f"lead-{team_id.hex[:8]}@example.org", builder, manager, admin):
            user = await get_or_create_user(
                session, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
            ids.append(user.id)
        await session.commit()
    lead_id, builder_id, manager_id, admin_id = ids
    async with engine.begin() as db:
        # Only this demo's upstreams serve: other tests in the session registered theirs.
        await db.execute(text("UPDATE upstreams SET enabled = false"))
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Amman', 'Asia/Amman', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000,"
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
                " VALUES (:t, :e, 'Cedar', :l, 'pending')"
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
        await grant_role(session, admin_id, Role.ADMIN)
        await session.commit()
    await engine.dispose()
    return event_id, team_id


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory,
    migrated_database_url: str,
    app_database_url: str,
    redis_url: str,
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("routing-demo")
    for sub in ("home", "claude-config", "secrets", "logs", "work"):
        (run / sub).mkdir()
    logs = run / "logs"
    secrets_dir = run / "secrets"
    (secrets_dir / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (secrets_dir / "credentials_master_key").write_text(base64.b64encode(os.urandom(32)).decode())
    pool_key = "sk-ant-fake-" + secrets.token_hex(16)
    bedrock_credential = json.dumps(
        {
            "access_key_id": "AKIA" + secrets.token_hex(8).upper(),
            "secret_access_key": secrets.token_urlsafe(30),
        }
    )
    (run / "pool_key").write_text(pool_key)
    (run / "bedrock_credential").write_text(bedrock_credential)
    admin = f"amal-{TAG}@example.org"
    manager = f"sam-{TAG}@example.org"
    builder = f"daniel-{TAG}@example.org"
    event_id, team_id = asyncio.run(_seed(migrated_database_url, admin, manager, builder))
    api_port, gw_port, up_port, bedrock_port, trap_port = free_ports(5)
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
        "PATHCREATORS_METERING_FLUSH_SECONDS": "0.5",
        "PATHCREATORS_QUOTA_CACHE_SECONDS": "1",
    }
    demo = Demo(
        run=run,
        api=f"http://127.0.0.1:{api_port}",
        gateway=f"http://127.0.0.1:{gw_port}",
        event_id=event_id,
        team_id=team_id,
        admin=admin,
        manager=manager,
        builder=builder,
        trap_port=trap_port,
        upstream_url=f"http://127.0.0.1:{up_port}",
        bedrock_url=f"http://127.0.0.1:{bedrock_port}",
        primary_log=logs / "primary.jsonl",
        bedrock_log=logs / "bedrock.jsonl",
        trap_log=logs / "trap.jsonl",
        pool_key=pool_key,
        bedrock_credential=bedrock_credential,
    )
    py = [sys.executable, "-m"]
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--no-access-log", "--factory"]
    commands = {
        up_port: [*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(up_port),
                  "--name", PRIMARY, "--key-file", str(run / "pool_key"),
                  "--log", str(demo.primary_log), "--chunk-delay", "0.1"],
        bedrock_port: [*py, "tests.gateway.fakes.bedrock_upstream", "--port", str(bedrock_port),
                       "--name", FALLBACK, "--credential-file", str(run / "bedrock_credential"),
                       "--log", str(demo.bedrock_log), "--chunk-delay", "0.1"],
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


def builder_token(demo: Demo) -> str:
    """The device flow over HTTP, as ``creator login`` does it."""
    started = httpx.post(
        f"{demo.api}/api/creator/device/code",
        data={"client_id": "creator", "client_name": "demo", "device_name": "laptop"},
        timeout=15,
    )
    assert started.status_code == 200, started.text
    page, csrf = browser(demo, demo.builder)
    try:
        code = started.json()["user_code"]
        assert page.post("/api/creator/device/lookup", json={"user_code": code}, headers=csrf)
        approved = page.post(
            "/api/creator/device/approve",
            json={"user_code": code, "team_id": str(demo.team_id)},
            headers=csrf,
        )
        assert approved.status_code == 200, approved.text
    finally:
        page.close()
    token = httpx.post(
        f"{demo.api}/api/creator/device/token",
        data={
            "grant_type": GRANT_TYPE,
            "device_code": started.json()["device_code"],
            "client_id": "creator",
        },
        timeout=15,
    )
    assert token.status_code == 200, token.text
    value: str = token.json()["access_token"]
    return value


def _lines(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_disabling_the_primary_mid_session_the_next_answer_comes_from_the_fallback(
    demo: Demo,
) -> None:
    admin, admin_csrf = browser(demo, demo.admin)
    manager, manager_csrf = browser(demo, demo.manager)
    try:
        # 1. The admin stores both credentials (write-only), registers the two upstreams and
        #    gives the event its routing policy: the Anthropic key first, Bedrock as fallback.
        for name, kind, value in (
            (f"anthropic-{TAG}", "anthropic_api_key", demo.pool_key),
            (f"aws-{TAG}", "cloud_credential", demo.bedrock_credential),
        ):
            stored = admin.post(
                "/api/admin/credentials",
                json={"name": name, "kind": kind, "value": value},
                headers=admin_csrf,
            )
            assert stored.status_code == 201, stored.text
        for body in (
            {"name": PRIMARY, "type": "anthropic_api", "base_url": demo.upstream_url,
             "credential": f"anthropic-{TAG}"},
            {"name": FALLBACK, "type": "cloud_claude", "base_url": demo.bedrock_url,
             "credential": f"aws-{TAG}", "tier": 2, "model_map": {"*": BEDROCK_MODEL},
             "settings": {"provider": "bedrock", "region": "us-east-1"}},
        ):  # fmt: skip
            added = admin.post("/api/admin/routing/upstreams", json=body, headers=admin_csrf)
            assert added.status_code == 201, added.text
        policy = admin.put(
            f"/api/admin/routing/events/{demo.event_id}/policy",
            json={"tiers": [[PRIMARY], [FALLBACK]]},
            headers=admin_csrf,
        )
        assert policy.status_code == 200, policy.text
        tiers = {e["upstream"]: e["tier"] for e in policy.json()["effective"] if e["serves"]}
        assert tiers == {PRIMARY: 1, FALLBACK: 2}

        # 2. The manager approves the team; the builder signs in on the device.
        approved = manager.post(f"/api/teams/{demo.team_id}/approve", json={}, headers=manager_csrf)
        assert approved.status_code == 200, approved.text
        token = builder_token(demo)
        token_file = demo.run / "token"
        token_file.write_text(token)
        helper = demo.run / "token_helper.sh"
        helper.write_text(f"#!/bin/sh\ncat '{token_file}'\n")
        helper.chmod(0o700)
        (demo.run / "claude-config" / "settings.json").write_text(
            json.dumps({"apiKeyHelper": str(helper)})
        )

        # 3. A Claude Code session: STEPS tool steps, each a model request.
        work = demo.run / "work"
        assert CLAUDE is not None
        session = subprocess.Popen(  # noqa: S603
            [CLAUDE, "-p", f"MOCK:LONG steps={STEPS} dir={work}", "--allowedTools", "Bash",
             "Write", "--output-format", "stream-json", "--verbose"],
            cwd=work,
            env=demo.device_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )  # fmt: skip

        # 4. Mid-session, once the primary has answered two model requests, the admin
        #    disables it.
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            answered = [r for r in _lines(demo.primary_log) if r.get("model")]
            if len(answered) >= 2:
                break
            assert session.poll() is None, session.communicate()
            time.sleep(0.05)
        disabled = admin.patch(
            f"/api/admin/routing/upstreams/{PRIMARY}", json={"enabled": False}, headers=admin_csrf
        )
        assert disabled.status_code == 200, disabled.text
        out, err = session.communicate(timeout=240)
    finally:
        admin.close()

    # 5. The session finished, all steps done, and the builder saw nothing.
    events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    result = events[-1]
    assert result.get("type") == "result", err[-2000:]
    assert result.get("is_error") is False, out[-3000:]
    assert (work / "long-done.txt").read_text() == f"completed {STEPS} steps\n"
    assert len((work / "long.log").read_text().splitlines()) == STEPS
    assert not any(e.get("subtype") == "api_retry" for e in events)

    # 6. The primary served the start, Bedrock the rest, signed with SigV4.
    bedrock_requests = [r for r in _lines(demo.bedrock_log) if r["action"] != "count-tokens"]
    assert bedrock_requests, "the fallback never served"
    assert all(r["signed"] for r in bedrock_requests)
    assert {r["model"] for r in bedrock_requests} == {BEDROCK_MODEL}

    # 7. The console's data shows which upstream served each request.
    time.sleep(1.5)  # the gateway flushes usage every 0.5 s in this run
    try:
        usage = manager.get(f"/api/admin/routing/events/{demo.event_id}/usage?limit=100")
        assert usage.status_code == 200, usage.text
        body = usage.json()
    finally:
        manager.close()
    requests = [r for r in reversed(body["recent"]) if r["route"] == "/v1/messages"]
    served = [r["upstream"] for r in requests]
    print("upstream per request:", served)  # noqa: T201 - the demo's visible evidence
    assert served.count(PRIMARY) >= 2, served
    assert served.count(FALLBACK) >= 2, served
    first_fallback = served.index(FALLBACK)
    assert PRIMARY not in served[first_fallback:], served  # never back to the disabled one
    after = requests[first_fallback:]
    assert all(r["outcome"] == "ok" for r in after)
    assert all(not any(a.startswith(PRIMARY) for a in r["attempts"]) for r in after)
    assert {r["served_model"] for r in after} == {BEDROCK_MODEL}
    by = {u["upstream"]: u for u in body["by_upstream"]}
    assert by[FALLBACK]["cost_usd"] > 0  # priced as Claude Sonnet 4.5, not the fallback row
    assert demo.trap_log.read_text() == "", "Claude Code tried to reach the internet"
