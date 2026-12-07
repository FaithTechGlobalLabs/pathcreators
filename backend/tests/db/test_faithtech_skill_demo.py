"""The E09.S1 demo, scripted: Maya, who has never built, asks Claude "I have an idea, where do
I start?" and the FaithTech skill guides her.

* ``creator-plugin/package.sh`` packages the FaithTech plugin with the skill (``skill/faithtech``)
  into the signed plugin channel, at the plugin's version. A newer bundle is packaged after it,
  so the channel's default is *not* the version the event pins: the event pins the current
  version (``PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS``) and ``creator setup`` must install that
  one (SKL-04, INS-04).
* ``creator doctor`` passes its ``faithtech-skill`` check: the skill is there, intact, at
  tonight's version.
* The real Claude Code CLI, in print mode, in her team's repository (a copy of the template),
  both through ``creator`` and as plain ``claude``: the skill is listed, its description reaches
  the model in the first request, and when the (scripted, fake) model calls the ``Skill`` tool,
  Claude Code sends the skill's instructions (``SKILL.md``) back to the model.

Every piece is the production code path, run as processes: the API (device flow, session
status, the signed plugin channel), the gateway, the built ``creator`` and the installed
``claude``. Only the model is fake (``tests.fakes.skill_upstream``, which keeps request bodies).
Sealed like ``test_creator_terminal_demo.py``: throwaway HOME / XDG / CLAUDE_CONFIG_DIR, Creator's
file store, ``HTTP(S)_PROXY`` at an egress trap that must stay empty, fake keys generated per run.
Every server binds a free port chosen at run time.

Skipped without ``go``, ``claude``, ``git`` or ``openssl``.

    cd backend && uv run pytest tests/db/test_faithtech_skill_demo.py -v -s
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
from tests.fakes.github import FakeGitHub, running_fake_github
from tests.fakes.skill_upstream import COMMIT_MESSAGE, NEW_HEADING, OLD_HEADING, SHIPPED
from tests.ports import free_port, free_ports, wait_for_port

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
SKILL_SRC = REPO / "skill" / "faithtech"
TEMPLATE = REPO / "templates" / "team-repo"
ORG = "faithtech-pc"
BUILDER_LOGIN = "maya-builds"
GO = shutil.which("go")
GIT = shutil.which("git")
OPENSSL = shutil.which("openssl")
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
TAG = uuid.uuid4().hex[:6]
POOL_KEY_NAME = f"anthropic-pool-{TAG}"  # a credential name, not a key
UPSTREAM = f"anthropic-skl-{TAG}"
REPO_NAME = f"lamplight-{TAG}"
PROMPT = "I have an idea, where do I start?"
SKILL = "faithtech:faithtech"
SHIP_PROMPT = "Please change the heading to Lamplight prayer wall, then commit it and put it live."
# What Maya says yes to in an interactive session; print mode needs them allowed up front.
SHIP_ALLOWED = ["Read", "Edit", "Bash(git add:*)", "Bash(git commit:*)", "Bash(git push:*)"]

pytestmark = pytest.mark.skipif(
    not (GO and GIT and OPENSSL and CLAUDE) or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="needs go, git, openssl and the Claude Code CLI",
)


def plugin_version(plugin_dir: Path) -> str:
    return str(json.loads((plugin_dir / ".claude-plugin" / "plugin.json").read_text())["version"])


VERSION = plugin_version(REPO / "creator-plugin")
NEWER = f"{int(VERSION.split('.')[0]) + 1}.0.0"


def skill_frontmatter() -> dict[str, str]:
    head = SKILL_SRC.joinpath("SKILL.md").read_text().split("---")[1]
    out = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        if key and not key.startswith(" "):
            out[key] = value.strip()
    return out


@dataclass
class Demo:
    run: Path
    api: str
    creator: Path
    builder_email: str
    team_id: uuid.UUID
    logs: Path
    bodies: Path
    trap_log: Path
    trap_port: int
    gh: FakeGitHub
    git_auth: str  # an http.extraHeader for Maya's (fake, generated) GitHub token

    @property
    def home(self) -> Path:
        return self.run / "home"

    @property
    def remote(self) -> str:
        return f"{self.gh.root_url}/{ORG}/{REPO_NAME}.git"

    def device_env(self) -> dict[str, str]:
        trap = f"http://127.0.0.1:{self.trap_port}"
        return {
            "HOME": str(self.home),
            # Through a symlink, so Creator's folder path holds one (the read rule resolves it).
            "XDG_CONFIG_HOME": str(self.run / "config-link"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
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


async def _seed(owner_url: str, builder_email: str) -> tuple[uuid.UUID, uuid.UUID]:
    """An open event, an approved team (Lamplight) with its AI quota and repository, and Maya:
    a builder who has never built (intake)."""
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
    return team_id, event_id


def _package(run: Path) -> None:
    """The plugin channel: this repository's plugin and skill at VERSION, then a NEWER copy
    (packaged last, so it is the channel's default), both signed with a key made for this run."""
    env = {**os.environ, "CREATOR_RELEASE_KEY_DIR": str(run / "key")}
    channel = str(run / "plugin-channel")
    subprocess.run(  # noqa: S603
        [str(REPO / "creator-plugin" / "package.sh"), channel],
        env=env, check=True, capture_output=True, timeout=120,
    )  # fmt: skip
    newer = run / "newer-repo"
    shutil.copytree(REPO / "creator-plugin", newer / "creator-plugin")
    shutil.copytree(SKILL_SRC, newer / "skill" / "faithtech")
    manifest = newer / "creator-plugin" / ".claude-plugin" / "plugin.json"
    manifest.write_text(manifest.read_text().replace(f'"{VERSION}"', f'"{NEWER}"', 1))
    subprocess.run(  # noqa: S603
        [str(newer / "creator-plugin" / "package.sh"), channel],
        env=env, check=True, capture_output=True, timeout=120,
    )  # fmt: skip
    sums = (run / "plugin-channel" / "SHA256SUMS").read_text()
    assert sums.startswith(f"version {NEWER}\n"), sums
    assert f"faithtech-plugin_{VERSION}.tar.gz" in sums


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
    run = tmp_path_factory.mktemp("faithtech-skill-demo")
    for sub in ("home", "secrets", "logs", "bin", "key", "plugin-channel"):
        (run / sub).mkdir()
    (run / "home" / ".config").mkdir()
    (run / "config-link").symlink_to(run / "home" / ".config")
    if sys.platform == "darwin":
        # Creator's folder is under ~/Library/Application Support there, whatever
        # XDG_CONFIG_HOME says: make that the link instead.
        (run / "app-support").mkdir()
        (run / "home" / "Library").mkdir()
        (run / "home" / "Library" / "Application Support").symlink_to(run / "app-support")
    assert CLAUDE is not None
    (run / "bin" / "claude").symlink_to(Path(CLAUDE).resolve())
    logs = run / "logs"
    secrets_dir = run / "secrets"
    (secrets_dir / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    (secrets_dir / "credentials_master_key").write_text(base64.b64encode(os.urandom(32)).decode())
    (run / "pool_key").write_text("sk-ant-fake-" + secrets.token_hex(16))

    _package(run)
    public_key = _public_key_b64(run / "key" / "signing-key.pem")
    creator = run / "bin" / "creator"
    pkg = "github.com/estephanbe/pathcreators/cli/internal"
    ldflags = f"-X {pkg}/version.Version=1.0.0 -X {pkg}/release.SigningKey={public_key}"
    subprocess.run(  # noqa: S603
        [GO or "go", "build", "-ldflags", ldflags, "-o", str(creator), "."],
        cwd=REPO / "cli",
        check=True,
        timeout=300,
    )

    builder_email = f"maya-{uuid.uuid4().hex[:8]}@example.org"
    team_id, event_id = asyncio.run(_seed(migrated_database_url, builder_email))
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
        # The event pins tonight's version, although the channel's default is newer.
        "PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS": json.dumps({str(event_id): VERSION}),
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

    stack = contextlib.ExitStack()
    # The team's repository on a fake GitHub (git over HTTP, a free port): the template, and
    # Maya with push access and a personal token, as after she accepted the invite.
    gh = stack.enter_context(running_fake_github(run / "github", org=ORG))
    team_repo = gh.state.add_repo(ORG, REPO_NAME)
    gh.store.init_bare(ORG, REPO_NAME)
    gh.store.import_directory(ORG, REPO_NAME, TEMPLATE, "Initial commit")
    maya = gh.add_user(BUILDER_LOGIN, name="Maya Haddad")
    team_repo.collaborators[BUILDER_LOGIN] = "push"
    basic = base64.b64encode(f"{BUILDER_LOGIN}:{maya.token}".encode()).decode()

    demo = Demo(
        run=run,
        api=f"http://127.0.0.1:{api_port}",
        creator=creator,
        builder_email=builder_email,
        team_id=team_id,
        logs=logs,
        bodies=logs / "bodies.jsonl",
        trap_log=logs / "trap.jsonl",
        trap_port=trap_port,
        gh=gh,
        git_auth=f"Authorization: Basic {basic}",
    )
    uvicorn = [*py, "uvicorn", "--host", "127.0.0.1", "--factory", "--no-access-log"]
    commands = {
        up_port: [*py, "tests.fakes.skill_upstream", "--port", str(up_port),
                  "--key-file", str(run / "pool_key"), "--log", str(logs / "upstream.jsonl"),
                  "--bodies", str(demo.bodies)],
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
        stack.close()
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def creator(
    demo: Demo, *args: str, cwd: Path | None = None, timeout: float = 180
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(demo.creator), *args],
        env=demo.device_env(),
        cwd=cwd or demo.home,
        stdin=subprocess.DEVNULL,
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


def strings(value: Any) -> list[str]:
    """Every string inside a decoded request body (system prompt, tools, messages)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def requests_since(demo: Demo, mark: int) -> list[str]:
    """What reached the model since line ``mark`` of the body log: one text per request."""
    lines = demo.bodies.read_text().splitlines() if demo.bodies.exists() else []
    return ["\n".join(strings(json.loads(line))) for line in lines[mark:]]


def body_mark(demo: Demo) -> int:
    return len(demo.bodies.read_text().splitlines()) if demo.bodies.exists() else 0


def ask(
    demo: Demo, argv: list[str], cwd: Path, prompt: str = PROMPT, extra: tuple[str, ...] = ()
) -> tuple[list[dict[str, Any]], list[str]]:
    """Run Claude Code in print mode with prompt; its stream events and what reached the model."""
    mark = body_mark(demo)
    done = subprocess.run(  # noqa: S603
        [*argv, "-p", prompt, "--output-format", "stream-json", "--verbose", *extra],
        env=demo.device_env(), cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, timeout=180, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return events(done.stdout), requests_since(demo, mark)


def assert_skill_loaded(
    found: list[dict[str, Any]], reached: list[str], plugins_dir: Path
) -> dict[str, Any]:
    """The evidence that the FaithTech skill was discovered and loaded. Returns a summary."""
    init = first(found, type="system", subtype="init")
    ours = [p for p in init["plugins"] if p["name"] == "faithtech"]
    assert len(ours) == 1, init["plugins"]
    assert ours[0]["version"] == VERSION, "tonight's pinned version, not the newer default"
    assert ours[0]["path"] == str(plugins_dir / "faithtech")
    # 1. Discoverable: Claude Code lists the skill.
    assert SKILL in init["skills"], init["skills"]

    # 2. The first request offers it to the model, with its description.
    description = skill_frontmatter()["description"]
    assert description in reached[0], "the skill's description is in the first request"
    assert PROMPT in reached[0]

    # 3. The model calls the Skill tool; Claude Code loads SKILL.md and sends it back.
    calls = [
        b
        for e in found
        if e.get("type") == "assistant"
        for b in e["message"]["content"]
        if b.get("type") == "tool_use"
    ]
    assert calls[0]["name"] == "Skill", calls
    assert calls[0]["input"] == {"skill": SKILL}, calls
    results = [
        b
        for e in found
        if e.get("type") == "user"
        for b in e["message"]["content"]
        if b.get("type") == "tool_result"
    ]
    assert f"Launching skill: {SKILL}" in str(results[0]["content"]), results
    base = plugins_dir / "faithtech" / "skills" / "faithtech"
    loaded = reached[1]
    assert f"Base directory for this skill: {base}" in loaded
    body = SKILL_SRC.joinpath("SKILL.md").read_text().split("---", 2)[2]
    for line in ("# FaithTech build guide", "## Start by finding where they are", "## The journey",
                 "**The purpose thread.**", "## How each step goes"):  # fmt: skip
        assert line in body, line
        assert line in loaded, line

    # 4. Progressive disclosure: the model reads idea.md from the skill's folder, and Claude
    #    Code reads it without asking (setup's allow rule), so it reaches the model.
    read = [c for c in calls if c["name"] == "Read"]
    assert read, calls
    assert read[0]["input"]["file_path"] == f"{base}/idea.md", calls
    assert "requested permissions" not in str(results[1]["content"]), results
    assert not first(found, type="result").get("permission_denials"), "nothing was refused"
    assert "# Stage 1: Idea" in reached[2]
    assert "**Goal:** one sentence" in reached[2]
    assert "Who is this for, and why does it matter to them?" in json.dumps(
        first(found, type="result")
    )
    return {"skills": [s for s in init["skills"] if s.startswith("faithtech:")],
            "plugin": ours[0], "topic_file_read": True}  # fmt: skip


def git(demo: Demo, *args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(  # noqa: S603
        [GIT or "git", *args], cwd=cwd, env=demo.device_env(), capture_output=True, text=True,
        timeout=60, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return done.stdout


def clone(demo: Demo, into: Path) -> None:
    """Clone the team repository from the fake GitHub, as Maya (E07.S3's setup step does this
    with her GitHub sign-in; here her fake token rides in a header, never in the URL)."""
    git(demo, "-c", f"http.extraHeader={demo.git_auth}", "clone", "-q", demo.remote, str(into))
    git(demo, "-C", str(into), "config", f"http.{demo.gh.root_url}/.extraHeader", demo.git_auth)
    git(demo, "-C", str(into), "config", "user.name", "Maya Haddad")
    git(demo, "-C", str(into), "config", "user.email", demo.builder_email)


def skill_check(demo: Demo) -> dict[str, Any]:
    report = json.loads(creator(demo, "doctor", "--json").stdout)
    return dict(next(c for c in report["checks"] if c["id"] == "faithtech-skill"))


def tool_calls(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        b
        for e in found
        if e.get("type") == "assistant"
        for b in e["message"]["content"]
        if b.get("type") == "tool_use"
    ]


def show_page(demo: Demo, checkout: Path) -> str:
    """Run the app from checkout (no database, like ``python -m app.main`` on a laptop) on a free
    port and return its home page."""
    port = free_port()
    log = demo.logs / "app.log"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(demo.home), "PORT": str(port),
           "TEAM_NAME": "Lamplight"}  # fmt: skip
    with log.open("wb") as out:
        app = subprocess.Popen(
            [sys.executable, "-m", "app.main"], cwd=checkout, env=env, stdout=out,
            stderr=subprocess.STDOUT,
        )  # fmt: skip
    try:
        wait_for_port(port, app, log)
        page = httpx.get(f"http://127.0.0.1:{port}/", timeout=10)
        assert page.status_code == 200, page.text
        return page.text
    finally:
        app.terminate()
        app.wait(timeout=10)


def test_demo_maya_is_guided_by_the_faithtech_skill(demo: Demo) -> None:
    # Setup installs the version the event pins (not the channel's newer default), with the
    # skill inside it at that version, and enables it for plain claude.
    sign_in(demo)
    setup = creator(demo, "setup", "--yes")
    assert setup.returncode == 0, setup.stdout + setup.stderr
    assert f"FaithTech plugin v{VERSION} installed." in setup.stdout, setup.stdout
    settings = json.loads((demo.home / ".claude" / "settings.json").read_text())
    assert settings["enabledPlugins"] == {"faithtech@pathcreators": True}
    plugins_dir = Path(settings["extraKnownMarketplaces"]["pathcreators"]["source"]["path"])
    installed = plugins_dir / "faithtech"
    assert plugin_version(installed) == VERSION
    skill_dir = installed / "skills" / "faithtech"
    shipped = sorted(p.name for p in skill_dir.iterdir())
    # Left out: the files for people, listed once for package.sh and the tests.
    for_people = {
        line.strip().removeprefix("./")
        for line in (SKILL_SRC / ".not-for-claude").read_text().splitlines()
        if line.strip()
    }
    assert {"OUTLINE.md", "REVIEW-REQUEST.md", "dry-runs"} <= for_people
    assert shipped == sorted(p.name for p in SKILL_SRC.iterdir() if p.name not in for_people)
    assert {"SKILL.md", "idea.md", "troubleshooting.md"} <= set(shipped)
    assert f'  version: "{VERSION}"' in (skill_dir / "SKILL.md").read_text()
    # Claude may read the skill's topic files without asking: exactly that folder, no wider.
    # Creator's folder is reached through a symlink here, so the rule names the folder both as
    # Claude Code sees it (the path it matches reads against) and by its real path.
    real_skills = skill_dir.parent.resolve()
    assert real_skills != skill_dir.parent
    rules = [f"Read(/{skill_dir.parent}/**)", f"Read(/{real_skills}/**)"]
    assert settings["permissions"] == {"allow": rules}, settings.get("permissions")

    # creator doctor: the skill check passes at tonight's version.
    check = skill_check(demo)
    assert check["status"] == "ok", check
    assert check["message"] == f"v{VERSION} (tonight's version).", check
    plain_doctor = creator(demo, "doctor")
    line = next(ln for ln in plain_doctor.stdout.splitlines() if "FaithTech skill" in ln)
    sys.stdout.write(f"\n$ creator doctor\n...\n{line}\n...\n")

    # Doctor's advice repairs: the skill goes missing, doctor says to run setup --repair, and
    # that brings tonight's bundle back.
    shutil.rmtree(skill_dir)
    check = skill_check(demo)
    assert check["status"] == "warn", check
    assert "creator setup --repair" in check["fix"], check
    repaired = creator(demo, "setup", "--repair", "--yes")
    assert repaired.returncode == 0, repaired.stdout + repaired.stderr
    assert f"Reinstalling the FaithTech plugin v{VERSION}" in repaired.stdout, repaired.stdout
    assert (skill_dir / "SKILL.md").is_file()
    assert skill_check(demo)["status"] == "ok"

    # Her team's repository, cloned from the (fake) GitHub: the template.
    repo = demo.home / "PathCreators" / REPO_NAME
    clone(demo, repo)

    # 1. In Creator: "I have an idea, where do I start?"
    found, reached = ask(demo, [str(demo.creator), "--"], cwd=repo)
    evidence = assert_skill_loaded(found, reached, plugins_dir)
    first_request = reached[0]
    assert "FaithTech PathCreators voice" in first_request, "the new-builder output style"
    assert "They have never built software before" in first_request, "her level, for adapting"
    sys.stdout.write(f"Creator session, skill evidence: {json.dumps(evidence)}\n")

    # 2. Plain claude in the repository loads it too, through the enabled plugin.
    assert CLAUDE is not None
    found, reached = ask(demo, [CLAUDE], cwd=repo)
    evidence = assert_skill_loaded(found, reached, plugins_dir)
    plain_init = first(found, type="system", subtype="init")
    ours = next(p for p in plain_init["plugins"] if p["name"] == "faithtech")
    assert ours["source"] == "faithtech@pathcreators"
    sys.stdout.write(f"Plain claude, skill evidence: {json.dumps(evidence)}\n")

    # 3. A live change: the (scripted) model follows the skill through one small build-and-ship
    #    step in Creator: edit the home page, commit, push to main on the team's remote.
    found, reached = ask(
        demo, [str(demo.creator), "--"], cwd=repo, prompt=SHIP_PROMPT,
        extra=("--allowedTools", *SHIP_ALLOWED),
    )  # fmt: skip
    calls = tool_calls(found)
    names = [c["name"] for c in calls]
    assert names == ["Skill", "Read", "Edit", "Bash", "Bash", "Bash"], json.dumps(found)[-3000:]
    assert [c["input"].get("command") for c in calls[3:]] == [
        "git add app/page.html", f'git commit -m "{COMMIT_MESSAGE}"', "git push origin main"
    ]  # fmt: skip
    result = first(found, type="result")
    assert result.get("is_error") is False, result
    assert not result.get("permission_denials"), result
    assert SHIPPED in json.dumps(result)
    assert "Never push, publish or delete without asking first." in reached[1], "SKILL.md loaded"
    # The commit is on main in the team's repository, by Maya, with exactly that change.
    bare = demo.gh.store.path(ORG, REPO_NAME)
    head = git(demo, f"--git-dir={bare}", "log", "-1", "--format=%an|%s", "main").strip()
    assert head == f"Maya Haddad|{COMMIT_MESSAGE}", head
    diff = git(demo, f"--git-dir={bare}", "show", "--format=", "main")
    assert f"-      {OLD_HEADING}" in diff, diff
    assert f"+      {NEW_HEADING}" in diff, diff
    changed = [ln for ln in diff.splitlines() if ln[:1] in "+-" and ln[:3] not in ("+++", "---")]
    assert len(changed) == 2, changed  # one line out, one line in
    # Show the change: a fresh copy of what was pushed, run like on a laptop.
    pushed = demo.run / "pushed"
    clone(demo, pushed)
    page = show_page(demo, pushed)
    assert NEW_HEADING in page, page
    sys.stdout.write(f"Pushed to main: {head}; the page now shows {NEW_HEADING}\n")

    # 4. Uninstall takes the read rule out again, with the rest of Creator's settings.
    removed = creator(demo, "uninstall", "--yes")
    assert removed.returncode == 0, removed.stdout + removed.stderr
    settings_file = demo.home / ".claude" / "settings.json"
    left = json.loads(settings_file.read_text()) if settings_file.exists() else {}
    assert "permissions" not in left, left

    # Nothing left the machine.
    assert demo.trap_log.read_text() == ""
