"""The E06.S6 demo, scripted: Maya types ``creator``. She sees the FaithTech banner, the
pre-flight passes, and the real Claude Code starts in her team's repository with the FaithTech
plugin (pinned for the event), the session settings and the status line; the welcome hook
fires; ``/team-status`` shows the team's AI budget; and plain ``claude`` also works through the
gateway with the same plugin and skill.

Every piece is the production code path, run as processes: the API (device flow,
``/api/creator/session``, the signed plugin channel built by ``creator-plugin/package.sh``), the
gateway (builder-token check, upstream from the ``upstreams`` table, key from the encrypted
store), the built ``creator`` binary and the installed ``claude``. Only the model is fake (the
fake Anthropic API, which also keeps request bodies so the test can see what reached the
model) and the browser approval is done over HTTP with the dev sign-in (local only).

Sealed like ``test_creator_demo.py``: throwaway HOME / XDG / CLAUDE_CONFIG_DIR, Creator's file
store, ``HTTP(S)_PROXY`` at an egress trap that must stay empty, fake keys generated per run.
Claude Code runs in print mode (``-p``), which is what automation can drive; the interactive
TUI uses the same settings, plugin and status line command.

Skipped without ``go``, ``claude``, ``git`` or ``openssl``. Ports: 59620-59639 (E06.S6 block).

    cd backend && uv run pytest tests/db/test_creator_terminal_demo.py -v -s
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
from typing import Any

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
GIT = shutil.which("git")
OPENSSL = shutil.which("openssl")
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
PORTS = range(59620, 59640)
TAG = uuid.uuid4().hex[:6]
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # a credential name, not a key
UPSTREAM = f"anthropic-crt-{TAG}"
REPO_NAME = f"lamplight-{TAG}"
PROJECT = "A prayer-request wall for our church's youth group, so nobody's request gets lost."

pytestmark = pytest.mark.skipif(
    not (GO and GIT and OPENSSL and CLAUDE) or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs go, git, openssl and the Claude Code CLI",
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
    raise RuntimeError("no free ports in 59620-59639")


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
    logs: Path
    api_log: Path
    gateway_log: Path
    upstream_log: Path
    bodies: Path
    trap_log: Path
    trap_port: int

    @property
    def home(self) -> Path:
        return self.run / "home"

    def device_env(self) -> dict[str, str]:
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            # creator (as installed) and claude (a link to the installed CLI), plus system tools.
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


async def _seed(owner_url: str, builder_email: str) -> uuid.UUID:
    """An event whose window is open, an approved team (Lamplight) with its AI quota, its
    repository and project, and Maya: a builder who has never built (intake)."""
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
            text("INSERT INTO team_projects (team_id, summary) VALUES (:t, :s)"),
            {"t": team_id, "s": PROJECT},
        )
        await db.execute(
            text(
                "INSERT INTO team_repositories (id, team_id, event_id, name, full_name, html_url,"
                " requested_at) VALUES (:id, :t, :e, :n, :f, :h, now())"
            ),
            {"id": uuid.uuid4(), "t": team_id, "e": event_id, "n": REPO_NAME,
             "f": f"faithtech-pc/{REPO_NAME}", "h": f"https://github.com/faithtech-pc/{REPO_NAME}"},
        )  # fmt: skip
    async with AsyncSession(engine) as session:
        await ensure_team_quota(session, team_id)
        await session.commit()
    await engine.dispose()
    return team_id


def _public_key_b64(private_pem: Path) -> str:
    der = subprocess.run(  # noqa: S603
        [OPENSSL or "openssl", "pkey", "-in", str(private_pem), "-pubout", "-outform", "DER"],
        capture_output=True,
        check=True,
    ).stdout
    return base64.b64encode(der).decode()


@pytest.fixture(scope="module")
def demo(
    tmp_path_factory: pytest.TempPathFactory, migrated_database_url: str, app_database_url: str
) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("creator-terminal-demo")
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

    # The plugin channel signed with a release key made for this run, and Creator "installed"
    # in the builder's PATH (as install.sh does), built like a release: version 1.0.0, with
    # that key's public half built in, so nothing trusts the server for the key.
    subprocess.run(  # noqa: S603
        [str(REPO / "creator-plugin" / "package.sh"), str(run / "plugin-channel")],
        env={**os.environ, "CREATOR_RELEASE_KEY_DIR": str(run / "key")},
        check=True,
        capture_output=True,
        timeout=120,
    )
    public_key = _public_key_b64(run / "key" / "signing-key.pem")
    creator = run / "bin" / "creator"
    pkg = "github.com/faithtech/pathcreators/cli/internal"
    ldflags = f"-X {pkg}/version.Version=1.0.0 -X {pkg}/release.SigningKey={public_key}"
    subprocess.run(  # noqa: S603
        [GO or "go", "build", "-ldflags", ldflags, "-o", str(creator), "."],
        cwd=REPO / "cli",
        check=True,
        timeout=300,
    )

    builder_email = f"maya-{uuid.uuid4().hex[:8]}@example.org"
    team_id = asyncio.run(_seed(migrated_database_url, builder_email))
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
        "PATHCREATORS_CREATOR_PLUGIN_DIR": str(run / "plugin-channel"),
        "PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY": public_key,
        "PATHCREATORS_CREATOR_RELEASE_DIR": str(run / "no-release"),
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
        api_log=logs / f"{api_port}.log",
        gateway_log=logs / f"{gw_port}.log",
        upstream_log=logs / "upstream.jsonl",
        bodies=logs / "bodies.jsonl",
        trap_log=logs / "trap.jsonl",
        trap_port=trap_port,
    )
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--factory"]
    commands = {
        up_port: [*py, "tests.fakes.creator_upstream", "--port", str(up_port),
                  "--key-file", str(run / "pool_key"), "--log", str(demo.upstream_log),
                  "--bodies", str(demo.bodies)],
        trap_port: [*py, "tests.gateway.fakes.egress_trap", "--port", str(trap_port),
                    "--log", str(demo.trap_log)],
        # With the access log: the test counts status requests.
        api_port: [*uvicorn, "--port", str(api_port), "pathcreators.app:create_app"],
        gw_port: [*uvicorn, "--no-access-log", "--port", str(gw_port),
                  "pathcreators.gateway.app:create_app"],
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


def creator(
    demo: Demo, *args: str, cwd: Path | None = None, stdin: str = "", timeout: float = 120
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(demo.creator), *args],
        env=demo.device_env(),
        cwd=cwd or demo.home,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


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
    with httpx.Client(base_url=demo.api, timeout=15) as browser:
        csrf = browser.get("/api/auth/session").json()["csrf_token"]
        signed = browser.post(
            "/api/auth/dev-login",
            json={"email": demo.builder_email},
            headers={"X-CSRF-Token": csrf},
        )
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
    raise AssertionError(
        f"no event {match} in {[(e.get('type'), e.get('subtype')) for e in found]}"
    )


def bodies_since(demo: Demo, mark: int) -> str:
    """What reached the model since line ``mark`` of the body log, as one string."""
    lines = demo.bodies.read_text().splitlines() if demo.bodies.exists() else []
    return "\n".join(lines[mark:])


def body_mark(demo: Demo) -> int:
    return len(demo.bodies.read_text().splitlines()) if demo.bodies.exists() else 0


def session_requests(demo: Demo) -> int:
    return demo.api_log.read_text().count('"path": "/api/creator/session", "status": 200')


def test_demo_maya_types_creator(demo: Demo) -> None:
    # Before: Maya signs in and runs setup, which installs the plugin for plain claude too.
    sign_in(demo)
    setup = creator(demo, "setup", "--yes")
    assert setup.returncode == 0, setup.stdout + setup.stderr
    assert "Install the FaithTech plugin for Claude Code" in setup.stdout
    assert "FaithTech plugin v1.0.0 installed." in setup.stdout
    settings = json.loads((demo.home / ".claude" / "settings.json").read_text())
    assert settings["enabledPlugins"] == {"faithtech@pathcreators": True}
    marketplace = settings["extraKnownMarketplaces"]["pathcreators"]["source"]
    assert marketplace["source"] == "directory"
    plugins_dir = Path(marketplace["path"])
    assert (plugins_dir / "faithtech" / ".claude-plugin" / "plugin.json").is_file()
    doctor = creator(demo, "doctor")
    assert (
        "FaithTech plugin and skill v1.0.0 (tonight's version), for Creator and plain claude"
        in (doctor.stdout)
    ), doctor.stdout

    # Her team's code is already on her laptop, where E07.S3's setup step clones it.
    clone = demo.home / "PathCreators" / REPO_NAME
    clone.mkdir(parents=True)
    git = [GIT or "git", "-C", str(clone)]
    subprocess.run([*git, "init", "-q"], check=True)  # noqa: S603
    subprocess.run(  # noqa: S603
        [*git, "remote", "add", "origin", f"https://github.com/faithtech-pc/{REPO_NAME}.git"],
        check=True,
    )

    # 1. `creator` (from her home folder): banner, pre-flight, Claude Code in the team repo,
    #    within 5 seconds. Print mode stands in for the interactive session.
    mark, before = body_mark(demo), session_requests(demo)
    started = time.monotonic()
    proc = subprocess.Popen(  # noqa: S603
        [str(demo.creator), "--", "-p", "hello", "--output-format", "stream-json", "--verbose"],
        env=demo.device_env(),
        cwd=demo.home,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    init: dict[str, Any] | None = None
    seen: list[dict[str, Any]] = []
    for line in proc.stdout:
        if line.startswith("{"):
            event = json.loads(line)
            seen.append(event)
            if event.get("type") == "system" and event.get("subtype") == "init" and init is None:
                init = event
                launched_in = time.monotonic() - started
    out, err = proc.communicate(timeout=180)
    seen += events(out)
    assert proc.returncode == 0, err
    assert init is not None, err
    sys.stdout.write(f"\n$ creator\n{err}\nClaude Code session ready in {launched_in:.2f} s\n")
    assert launched_in < 5, f"Claude Code took {launched_in:.1f} s to start"
    assert "PathCreators · Creator" in err
    assert "Team Lamplight · Build Night Beirut" in err
    assert re.search(r"3 h 5\d m left · AI budget 0% used", err), err
    assert "runs Claude Code" in err
    assert "powered by" not in err.lower()
    assert "no built-in release key" not in err, "the built-in key is used"
    assert "✓ FaithTech plugin v1.0.0 (tonight's version)." in err
    assert f"✓ Team code: ~/PathCreators/{REPO_NAME}" in err
    assert init["cwd"] == str(clone), "Claude Code starts in the team repository"
    faithtech = [p for p in init["plugins"] if p["name"] == "faithtech"]
    assert len(faithtech) == 1, init["plugins"]
    assert faithtech[0]["version"] == "1.0.0", init["plugins"]
    assert faithtech[0]["path"] == str(plugins_dir / "faithtech"), "the pinned copy, loaded once"
    assert init["output_style"] == "faithtech:FaithTech", "the style for a new builder"
    assert {"faithtech:team-status", "faithtech:help-me"} <= set(init["slash_commands"])
    result = first(seen, type="result")
    assert result.get("is_error") is False, result

    # 2. The welcome hook fired, with her name, team, purpose and skill level, and Claude got it.
    welcome = first(seen, type="system", subtype="hook_response", hook_event="SessionStart")
    hook_out = json.loads(welcome["output"])
    assert hook_out["systemMessage"].startswith("Welcome, Maya. Team Lamplight · 3 h 5"), hook_out
    context = hook_out["hookSpecificOutput"]["additionalContext"]
    assert "ask who this is for and why it matters to them" in context
    assert PROJECT in context
    assert "never built software before" in context
    reached = bodies_since(demo, mark)
    assert "FaithTech PathCreators session. The builder is Maya" in reached
    assert "FaithTech PathCreators voice" in reached, "the output style reached the model"
    assert "Welcome, Maya. Team Lamplight is building tonight." in json.dumps(
        json.loads((demo.home / ".cache" / "pathcreators" / "session-settings.json").read_text())
    )
    # The banner, pre-flight and hook shared one status request (cached for a minute).
    assert session_requests(demo) - before == 1

    # 3. The status line command Claude Code runs (session settings) prints the right line,
    #    from the cache: many refreshes, no new request within the minute.
    session_settings = json.loads(
        (demo.home / ".cache" / "pathcreators" / "session-settings.json").read_text()
    )
    assert session_settings["statusLine"]["command"] == f"{demo.creator} statusline"
    assert session_settings["apiKeyHelper"] == f"{demo.creator} token"
    assert session_settings["env"]["ANTHROPIC_BASE_URL"] == demo.gateway
    stdin = json.dumps({"session_id": "s1", "model": {"display_name": "Opus"}, "cwd": str(clone)})
    lines = [creator(demo, "statusline", stdin=stdin).stdout.strip() for _ in range(5)]
    sys.stdout.write(f"Status line: {lines[0]}\n")
    assert re.fullmatch(
        r"PathCreators · Team Lamplight · AI budget 0% used · 3 h 5\d m left · runs Claude Code",
        lines[0],
    ), lines[0]
    assert session_requests(demo) - before == 1, "the status line reads the cache (<= 1/min)"

    # 4. /team-status inside the session shows the team's AI budget (the CRT-04 /status; the
    #    name /status is Claude Code's own, see docs/engineering/creator.md).
    mark = body_mark(demo)
    status = creator(
        demo, "--", "-p", "/team-status", "--output-format", "stream-json", "--verbose",
        cwd=clone,
    )  # fmt: skip
    assert status.returncode == 0, status.stderr
    assert first(events(status.stdout), type="result").get("is_error") is False
    reached = bodies_since(demo, mark)
    assert "faithtech:team-status" in reached
    for shown in ("Team        Lamplight", "AI budget   0% used", "Time left   3 h 5"):
        assert shown in reached.replace("\\n", "\n"), shown
    assert "Your team has used 0% of its AI budget." in reached

    # 4b. /help-me sends a help request with the doctor report (E11.S2's API).
    mark = body_mark(demo)
    helped = creator(
        demo, "--", "-p", "/help-me", "--output-format", "stream-json", "--verbose", cwd=clone
    )
    assert helped.returncode == 0, helped.stderr
    assert '"path": "/api/help/creator", "status": 201' in demo.api_log.read_text()
    reached = bodies_since(demo, mark)
    assert "Sent. Your event's organisers have your request and this report." in reached

    # 5. Plain `claude` in the repo: the same gateway, plugin and skill, configured by setup.
    mark = body_mark(demo)
    calls = len(demo.upstream_log.read_text().splitlines())
    assert CLAUDE is not None
    plain = subprocess.run(  # noqa: S603
        [CLAUDE, "-p", "hello", "--output-format", "stream-json", "--verbose"],
        cwd=clone,
        env=demo.device_env(),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert plain.returncode == 0, plain.stdout[-2000:] + plain.stderr[-2000:]
    found = events(plain.stdout)
    plain_init = first(found, type="system", subtype="init")
    ours = [p for p in plain_init["plugins"] if p["name"] == "faithtech"]
    assert len(ours) == 1, plain_init["plugins"]
    assert ours[0]["source"] == "faithtech@pathcreators", plain_init["plugins"]
    assert ours[0]["path"] == str(plugins_dir / "faithtech")
    assert "faithtech:pathcreators-guide" in json.dumps(plain_init), "the FaithTech skill"
    first(found, type="system", subtype="hook_response", hook_event="SessionStart")
    assert first(found, type="result").get("is_error") is False
    assert "FaithTech PathCreators session. The builder is Maya" in bodies_since(demo, mark)
    requests = [json.loads(line) for line in demo.upstream_log.read_text().splitlines()]
    assert len(requests) > calls, "plain claude reached the model through the gateway"
    assert {r["x_api_key_sha256"] for r in requests} == {fingerprint(demo.pool_key)}
    assert '"event": "gateway.request"' in demo.gateway_log.read_text()

    # Session metadata only (CRT-09): start/stop, versions, pre-flight; no prompts or code.
    log = (demo.home / ".cache" / "pathcreators" / "sessions.jsonl").read_text()
    records = [json.loads(line) for line in log.splitlines()]
    assert {r["event"] for r in records} >= {"start", "stop"}
    assert records[0]["preflight"]["plugin"] == "ok"
    assert "hello" not in log
    assert "team-status" not in log
    assert set().union(*(r.keys() for r in records)) <= {
        "event", "at", "creator_version", "plugin_version", "preflight", "reason",
    }  # fmt: skip

    # Nothing left the machine, and no upstream key is on the builder's computer.
    assert demo.trap_log.read_text() == ""
    for path in demo.home.rglob("*"):
        if path.is_file():
            assert demo.pool_key not in path.read_text(errors="ignore"), path
