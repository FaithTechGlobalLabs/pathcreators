"""The E12.S4 demo, scripted: rotate the upstream credential mid-session; the builder doesn't
notice.

A Claude Code session runs through the gateway. While it works, the admin does what a key
rotation takes at a provider and in PathCreators:

1. the provider issues a new key (the fake now accepts the old and the new one);
2. the admin rotates the stored credential through the admin API (write-only);
3. the provider revokes the old key **at once** (the fake accepts only the new one).

The session finishes every step with no error and no retry, every request is recorded as
served, and the fake's log (key fingerprints only) shows the old key up to the rotation and
the new key from then on: never the old key after the new one arrived.

Every piece is the production code path, run as processes: the API (credentials, the routing
admin API, approval, the device flow), the gateway (database-backed access pipeline, Redis
health and routing version, upstreams and policy from Postgres, keys from the encrypted
store, metering) and the installed ``claude``. Only the model is fake (``anthropic_key_ring``).

Sealed like the other demos: throwaway HOME and Claude Code config, ``HTTP(S)_PROXY`` at an
egress trap that must stay empty, keys generated per run. No fixed port: the API, the gateway
and the fake provider are handed sockets this test bound to port 0 (``--fd``), so no port is
picked twice; only the shared egress trap binds a port the OS reported free. The demo touches
only its own rows: its upstream, credential and routing policy are removed afterwards.
Skipped without ``claude``.

    cd backend && uv run pytest tests/db/test_credential_rotation_demo.py -v -s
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
from tests.gateway.fakes.anthropic_upstream import fingerprint

BACKEND = Path(__file__).resolve().parents[2]
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
TAG = uuid.uuid4().hex[:6]
UPSTREAM = f"rotation-key-{TAG}"
CREDENTIAL = f"anthropic-rot-{TAG}"
GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"
STEPS = 8

pytestmark = pytest.mark.skipif(
    CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs the Claude Code CLI",
)


def free_port() -> int:
    """A port the OS says is free right now (never a fixed one: suites run in parallel). Only
    for the egress trap, which binds by number; everything else gets a ``listener``."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def listener() -> socket.socket:
    """A socket bound to a port the OS picked and listening, to hand to a child (``--fd``)."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.set_inheritable(True)
    return sock


def write_atomic(path: Path, content: str) -> None:
    """Replace ``path`` in one step, so the fake provider never reads half a key list."""
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}")
    temp.write_text(content)
    os.replace(temp, path)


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
    keys_file: Path
    upstream_log: Path
    trap_log: Path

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
                " VALUES (:t, :e, 'Olive', :l, 'pending')"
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


async def _cleanup(owner_url: str, event_id: uuid.UUID) -> None:
    """Remove the rows only this demo created in the shared routing tables."""
    engine = create_async_engine(owner_url)
    async with engine.begin() as db:
        await db.execute(text("DELETE FROM routing_policies WHERE event_id = :e"), {"e": event_id})
        await db.execute(text("DELETE FROM upstreams WHERE name = :n"), {"n": UPSTREAM})
        await db.execute(text("DELETE FROM org_credentials WHERE name = :n"), {"n": CREDENTIAL})
    await engine.dispose()


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory,
    migrated_database_url: str,
    app_database_url: str,
    redis_url: str,
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("rotation-demo")
    for sub in ("home", "claude-config", "secrets", "logs", "work"):
        (run / sub).mkdir()
    logs = run / "logs"
    secrets_dir = run / "secrets"
    (secrets_dir / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (secrets_dir / "credentials_master_key").write_text(base64.b64encode(os.urandom(32)).decode())
    keys_file = run / "provider_keys"
    write_atomic(keys_file, "")
    admin = f"amal-{TAG}@example.org"
    manager = f"sam-{TAG}@example.org"
    builder = f"daniel-{TAG}@example.org"
    event_id, team_id = asyncio.run(_seed(migrated_database_url, admin, manager, builder))
    sockets = {name: listener() for name in ("api", "gateway", "upstream")}
    api_port, gw_port, up_port = (s.getsockname()[1] for s in sockets.values())
    trap_port = free_port()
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
        keys_file=keys_file,
        upstream_log=logs / "upstream.jsonl",
        trap_log=logs / "trap.jsonl",
    )
    py = [sys.executable, "-m"]
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--no-access-log", "--factory"]
    fd = {name: str(s.fileno()) for name, s in sockets.items()}
    commands = {
        up_port: ([*py, "tests.gateway.fakes.anthropic_key_ring", "--fd", fd["upstream"],
                   "--name", UPSTREAM, "--keys-file", str(keys_file),
                   "--log", str(demo.upstream_log), "--chunk-delay", "0.1"], sockets["upstream"]),
        trap_port: ([*py, "tests.gateway.fakes.egress_trap", "--port", str(trap_port),
                     "--log", str(demo.trap_log)], None),
        api_port: ([*uvicorn, "--fd", fd["api"], "pathcreators.app:create_app"], sockets["api"]),
        gw_port: ([*uvicorn, "--fd", fd["gateway"], "pathcreators.gateway.app:create_app"],
                  sockets["gateway"]),
    }  # fmt: skip
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for port, (argv, sock) in commands.items():
            log = logs / f"{port}.log"
            with log.open("wb") as out:
                proc = subprocess.Popen(  # noqa: S603
                    argv,
                    cwd=BACKEND,
                    env=server_env,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    pass_fds=(sock.fileno(),) if sock else (),
                )
            if sock is not None:
                sock.close()  # the child holds it now
            procs.append(proc)
            wait_for_port(port, proc, log)
        yield demo
    finally:
        for sock in sockets.values():
            sock.close()
        asyncio.run(_cleanup(migrated_database_url, demo.event_id))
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


def test_rotating_the_upstream_key_mid_session_goes_unnoticed(demo: Demo) -> None:
    old_key = "sk-ant-fake-" + secrets.token_hex(16)
    new_key = "sk-ant-fake-" + secrets.token_hex(16)
    write_atomic(demo.keys_file, old_key + "\n")  # the provider issued the first key
    admin, admin_csrf = browser(demo, demo.admin)
    manager, manager_csrf = browser(demo, demo.manager)
    try:
        # 1. The admin stores the key (write-only), registers the upstream and routes the
        #    event through it.
        stored = admin.post(
            "/api/admin/credentials",
            json={"name": CREDENTIAL, "kind": "anthropic_api_key", "value": old_key},
            headers=admin_csrf,
        )
        assert stored.status_code == 201, stored.text
        credential_id = stored.json()["id"]
        added = admin.post(
            "/api/admin/routing/upstreams",
            json={"name": UPSTREAM, "type": "anthropic_api", "base_url": demo.upstream_url,
                  "credential": CREDENTIAL},
            headers=admin_csrf,
        )  # fmt: skip
        assert added.status_code == 201, added.text
        policy = admin.put(
            f"/api/admin/routing/events/{demo.event_id}/policy",
            json={"tiers": [[UPSTREAM]]},
            headers=admin_csrf,
        )
        assert policy.status_code == 200, policy.text

        # 2. The manager approves the team; the builder signs in on the device.
        approved = manager.post(f"/api/teams/{demo.team_id}/approve", json={}, headers=manager_csrf)
        assert approved.status_code == 200, approved.text
        manager.close()
        token_file = demo.run / "token"
        token_file.write_text(builder_token(demo))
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

        # 4. Mid-session, once two model requests were answered with the first key, the key
        #    is rotated: new key at the provider, rotate in PathCreators, revoke the old one.
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            answered = [r for r in _lines(demo.upstream_log) if r.get("model")]
            if len(answered) >= 2:
                break
            assert session.poll() is None, session.communicate()
            time.sleep(0.05)
        write_atomic(demo.keys_file, f"{old_key}\n{new_key}\n")
        rotated = admin.post(
            f"/api/admin/credentials/{credential_id}/rotate",
            json={"value": new_key},
            headers=admin_csrf,
        )
        assert rotated.status_code == 200, rotated.text
        assert rotated.json()["version"] == 2
        assert new_key not in rotated.text
        write_atomic(demo.keys_file, new_key + "\n")  # the old key stops working at once
        revoked_at = time.time()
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

    # 6. At the provider: the old key until the rotation, the new key from then on.
    log = [r for r in _lines(demo.upstream_log) if r.get("path") == "/v1/messages"]
    served = [r for r in log if not r.get("rejected")]
    keys = [r["x_api_key_sha256"] for r in served]
    old, new = fingerprint(old_key), fingerprint(new_key)
    print(  # noqa: T201 - the demo's visible evidence
        "key per answered request:", ["old" if k == old else "new" for k in keys],
        "| refused and retried with the new key:", sum(1 for r in log if r.get("rejected")),
    )  # fmt: skip
    assert set(keys) == {old, new}
    first_new = keys.index(new)
    assert keys.count(old) >= 2
    assert keys.count(new) >= 2
    assert old not in keys[first_new:], keys  # never back to the old key
    assert all(r["x_api_key_sha256"] == new for r in served if r["ts"] > revoked_at)
    rejected = [r for r in log if r.get("rejected")]
    assert all(r["x_api_key_sha256"] == old for r in rejected)
    # The gateways hear of the rotation within about a second (the credential store's version
    # in Redis): at most the request or two already on their way meet the revoked key.
    assert len(rejected) <= 2, rejected

    # 7. Every request of the session is on record as served (none failed or failed over).
    time.sleep(1.5)  # the gateway flushes usage every 0.5 s in this run
    viewer, _ = browser(demo, demo.manager)
    try:
        usage = viewer.get(f"/api/admin/routing/events/{demo.event_id}/usage?limit=100")
        assert usage.status_code == 200, usage.text
        recent = [r for r in usage.json()["recent"] if r["route"] == "/v1/messages"]
    finally:
        viewer.close()
    assert len(recent) == len(served)
    assert {r["outcome"] for r in recent} == {"ok"}
    assert {r["upstream"] for r in recent} == {UPSTREAM}
    # A request that met the revoked key shows the retry with the new one as an attempt.
    attempts = [a for r in recent for a in r["attempts"]]
    assert all(a in (f"{UPSTREAM}:ok", f"{UPSTREAM}:key_rotated") for a in attempts), attempts
    assert attempts.count(f"{UPSTREAM}:key_rotated") == len(rejected)
    assert demo.trap_log.read_text() == "", "Claude Code tried to reach the internet"
