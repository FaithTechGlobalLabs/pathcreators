"""The E06.S2 demo, scripted: ``creator login`` → ``creator setup`` → a real Claude Code
session through the gateway writes a file. Nothing on this computer's real accounts is used.

Every piece is the production code path, run as processes: the API (device flow, client
config), the gateway (real builder-token check, upstream from the ``upstreams`` table, key
from the encrypted credential store), the built ``creator`` binary and the installed
``claude`` CLI. Only the model is fake (the fake Anthropic API) and the browser approval is
done over HTTP with the dev sign-in (local only).

Sealed like the E02.S1 spike: a throwaway HOME, XDG_CONFIG_HOME and CLAUDE_CONFIG_DIR; the
builder token in Creator's file store (never the real keyring); HTTP(S)_PROXY pointing at an
egress trap that must stay empty; fake keys generated per run. Not isolated in a network
namespace (the proxy variables are the seal; see test_claude_code_cli.py).

Skipped without ``go`` or ``claude``. Ports come from this story's block (59220-59239).

    cd backend && uv run pytest tests/db/test_creator_demo.py -v -s
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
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

import httpx2 as httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user
from pathcreators.gateway.quota.provision import ensure_team_quota

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
GO = shutil.which("go")
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
PORTS = range(59220, 59240)
TAG = uuid.uuid4().hex[:6]  # unique names: other tests share the database
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # the stored credential's name, not a key
UPSTREAM = f"anthropic-{TAG}"

pytestmark = pytest.mark.skipif(
    GO is None or CLAUDE is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs go (to build creator) and the Claude Code CLI",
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
    raise RuntimeError("no free ports in 59220-59239")


def wait_for_port(port: int, proc: subprocess.Popen[bytes], log: Path) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"process for port {port} exited:\n{log.read_text()[-3000:]}")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise RuntimeError(f"nothing listening on {port}:\n{log.read_text()[-3000:]}")


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


@dataclass
class Demo:
    run: Path
    api: str
    gateway: str
    creator: Path
    builder_email: str
    team_id: uuid.UUID
    pool_key: str
    upstream_log: Path
    trap_log: Path
    logs: Path

    def device_env(self) -> dict[str, str]:
        """The builder's computer: a sandboxed home, Creator's file store, no real accounts."""
        assert CLAUDE is not None
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(self.run / "home"),
            "XDG_CONFIG_HOME": str(self.run / "home" / ".config"),
            "CLAUDE_CONFIG_DIR": str(self.run / "home" / ".claude"),
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            # Only `claude` (a link to the installed CLI) plus the system tools.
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

    trap_port: int = 0


def seed(owner_url: str, builder_email: str) -> uuid.UUID:
    """An event whose AI window is open now, and an approved team with one builder."""
    return asyncio.run(_seed(owner_url, builder_email))


async def _seed(owner_url: str, builder_email: str) -> uuid.UUID:
    engine = create_async_engine(owner_url)
    team_id, event_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    async with AsyncSession(engine) as session:
        # Through the users service, with an email identity, as a real sign-in creates them.
        ids = []
        for email in (f"lead-{team_id.hex[:8]}@example.org", builder_email):
            user = await get_or_create_user(
                session, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
            ids.append(user.id)
        await session.commit()
    lead_id, builder_id = ids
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
                "INSERT INTO teams (id, event_id, name, leader_user_id, status, decided_at)"
                " VALUES (:t, :e, 'Lamplight', :l, 'approved', now())"
            ),
            {"t": team_id, "e": event_id, "l": lead_id},
        )
        for uid, role, builder in ((lead_id, "leader", False), (builder_id, "member", True)):
            await db.execute(
                text(
                    "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
                    " VALUES (:t, :e, :u, :r, :b)"
                ),
                {"t": team_id, "e": event_id, "u": uid, "r": role, "b": builder},
            )
    async with AsyncSession(engine) as session:
        # Approval gives a team its AI quota (E06.S3); this seed approves directly.
        await ensure_team_quota(session, team_id)
        await session.commit()
    await engine.dispose()
    return team_id


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory, migrated_database_url: str, app_database_url: str
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("creator-demo")
    for sub in ("home", "secrets", "logs", "work", "bin"):
        (run / sub).mkdir()
    assert CLAUDE is not None
    (run / "bin" / "claude").symlink_to(Path(CLAUDE).resolve())
    logs = run / "logs"
    secrets_dir = run / "secrets"
    # Server-side secrets for this run only (never real values).
    (secrets_dir / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (secrets_dir / "credentials_master_key").write_text(base64.b64encode(os.urandom(32)).decode())
    pool_key = "sk-ant-fake-" + secrets.token_hex(16)
    (run / "pool_key").write_text(pool_key)

    creator = run / "creator"
    subprocess.run(  # noqa: S603
        [GO or "go", "build", "-o", str(creator), "."], cwd=REPO / "cli", check=True, timeout=300
    )

    builder_email = f"daniel-{uuid.uuid4().hex[:8]}@example.org"
    team_id = seed(migrated_database_url, builder_email)
    api_port, gw_port, up_port, trap_port = free_ports(4)
    server_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("PATHCREATORS", "ANTHROPIC"))},
        "PATHCREATORS_SECRETS_DIR": str(secrets_dir),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_AUTH_DEV_LOGIN_ENABLED": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": f"http://127.0.0.1:{api_port}",
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_GATEWAY_PUBLIC_URL": f"http://127.0.0.1:{gw_port}",
        "PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP": "false",
        # Shorter than the 10 s default only to keep the logout check quick.
        "PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS": "2",
    }
    # An admin stores the pool key (encrypted) and registers the upstream: no deploy.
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
        upstream_log=logs / "upstream.jsonl",
        trap_log=logs / "trap.jsonl",
        logs=logs,
        trap_port=trap_port,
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
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def creator(demo: Demo, *args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(demo.creator), *args],
        env=demo.device_env(),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def approve_in_the_browser(demo: Demo, user_code: str) -> None:
    """What the builder does on the approval page, over HTTP (dev sign-in, local only)."""
    with httpx.Client(base_url=demo.api, timeout=15) as browser:
        csrf = browser.get("/api/auth/session").json()["csrf_token"]
        signed = browser.post(
            "/api/auth/dev-login",
            json={"email": demo.builder_email},
            headers={"X-CSRF-Token": csrf},
        )
        assert signed.status_code == 200, signed.text
        csrf = signed.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf}
        shown = browser.post(
            "/api/creator/device/lookup", json={"user_code": user_code}, headers=headers
        )
        assert shown.status_code == 200, shown.text
        approved = browser.post(
            "/api/creator/device/approve",
            json={"user_code": user_code, "team_id": str(demo.team_id)},
            headers=headers,
        )
        assert approved.status_code == 200, approved.text


def test_demo_login_setup_and_a_claude_code_session_through_the_gateway(demo: Demo) -> None:
    # 1. creator login: shows a code, the builder approves it in the browser.
    login_log = demo.logs / "login.log"
    with login_log.open("w") as out:
        login = subprocess.Popen(  # noqa: S603
            [str(demo.creator), "login", "--server", demo.api],
            env=demo.device_env(),
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
        )
    code = ""
    for _ in range(100):
        found = re.search(r"\b[B-Z]{4}-[B-Z]{4}\b", login_log.read_text())
        if found:
            code = found.group(0)
            break
        time.sleep(0.1)
    assert code, login_log.read_text()
    approve_in_the_browser(demo, code)
    assert login.wait(timeout=60) == 0, login_log.read_text()
    assert "Lamplight" in creator(demo, "whoami").stdout

    # 2. creator setup: preview, then apply.
    preview = creator(demo, "setup", "--dry-run")
    assert preview.returncode == 0, preview.stderr
    assert "Already done: Make sure Claude Code is installed" in preview.stdout  # it is, here
    assert "Would do: Point Claude Code at the PathCreators AI gateway" in preview.stdout
    assert f"set env.ANTHROPIC_BASE_URL to: {demo.gateway}" in preview.stdout
    settings_file = demo.run / "home" / ".claude" / "settings.json"
    assert not settings_file.exists()
    asked = creator(demo, "setup")  # no terminal to ask on: it needs --yes
    assert asked.returncode == 1
    assert "creator setup --yes" in asked.stderr
    assert not settings_file.exists()
    setup = creator(demo, "setup", "--yes")
    assert setup.returncode == 0, setup.stdout + setup.stderr
    assert "Your computer is ready." in setup.stdout
    settings = json.loads(settings_file.read_text())
    assert settings["env"] == {"ANTHROPIC_BASE_URL": demo.gateway}
    assert settings["apiKeyHelper"] == f"{demo.creator} token"
    again = creator(demo, "setup")  # safe to run again: nothing to ask about
    # Five steps: sign-in (E06.S5), Claude Code, settings, the team repository (E07.S3),
    # which has nothing to get yet: the team hasn't created its repository, and the FaithTech
    # plugin (E06.S6), done at once when the server offers none.
    assert again.stdout.count("Already done") == 5, again.stdout
    assert "nothing to get yet" in again.stdout

    # 3. Plain `claude`, configured only by setup: a session writes a file via the gateway.
    target = demo.run / "work" / "hello.txt"
    assert CLAUDE is not None
    session = subprocess.run(  # noqa: S603
        [CLAUDE, "-p", f"MOCK:WRITE path={target} content=built through PathCreators",
         "--allowedTools", "Write", "--output-format", "stream-json", "--verbose",
         "--include-partial-messages"],
        cwd=demo.run / "work",
        env=demo.device_env(),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )  # fmt: skip
    assert session.returncode == 0, session.stdout + session.stderr
    assert target.read_text() == "built through PathCreators\n"
    streamed = [
        e
        for e in map(json.loads, filter(None, session.stdout.splitlines()))
        if e.get("type") == "stream_event" and e["event"].get("type") == "content_block_delta"
    ]
    assert len(streamed) > 3, "the answer streamed in pieces through the gateway"

    # The upstream saw only the pool key from the encrypted store; nothing left the machine;
    # the builder's computer holds no upstream credential.
    requests = [json.loads(line) for line in demo.upstream_log.read_text().splitlines()]
    assert requests
    assert {r["x_api_key_sha256"] for r in requests} == {fingerprint(demo.pool_key)}
    assert demo.trap_log.read_text() == ""
    for path in (demo.run / "home").rglob("*"):
        if path.is_file():
            assert demo.pool_key not in path.read_text(errors="ignore"), path

    # 4. Undo puts Claude Code's settings back (setup created the file, so it goes).
    undo = creator(demo, "setup", "--undo")
    assert undo.returncode == 0, undo.stdout + undo.stderr
    assert not settings_file.exists()
    assert shutil.which("claude", path=demo.device_env()["PATH"])  # Claude Code is kept

    # 5. creator logout revokes the token: the gateway refuses it.
    token_file = demo.run / "home" / ".config" / "pathcreators" / "credentials.json"
    token = re.search(r"pcb_[A-Za-z0-9_\-]+", token_file.read_text())
    assert token is not None
    assert creator(demo, "logout").returncode == 0
    time.sleep(2.5)  # the gateway's token cache (2 s in this run) runs out
    refused = httpx.post(
        f"{demo.gateway}/v1/messages",
        json={"model": "claude-sonnet-4-5", "max_tokens": 5, "messages": []},
        headers={"x-api-key": token.group(0)},
        timeout=15,
    )
    assert refused.status_code == 401
