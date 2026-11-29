"""E07.S3: the builder gets the team repository on their laptop (INS-06, INS-10).

``GET /api/creator/repository`` and ``POST /api/creator/repository/resend`` with a builder
token, on the E07.S2 world (the fake GitHub with real git repositories, the real githubkit
client, webhooks replayed into the API).

The story demo is ``test_demo_pending_invite_accept_clone_and_doctor``: the real ``creator``
binary in a sandboxed home folder against the API and the AI gateway run as processes, the
fake GitHub's git server for the repository, and a local git credential helper standing in
for the builder's GitHub sign-in. Ports are chosen at runtime (``tests/ports.py``).

    cd backend && uv run pytest tests/db/test_creator_repository.py -v -s
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text

from pathcreators.domain.users.service import find_user_by_email
from pathcreators.security.device.service import (
    approve,
    builder_options,
    find_by_user_code,
    issue_token,
)
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.security.device.tokens import normalise_user_code
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    DANIEL,
    LEADER,
    MAYA,
    auth,
    people,
)
from tests.db.test_team_repository import (  # noqa: F401 - pytest fixtures
    LOGINS,
    World,
    _no_local_orchestrator,
    accept_invitation,
    audit_actions,
    gh,
    make_world,
    quiet_outbox,
    wait_for_delivery,
)
from tests.db.test_teams_api import People, _db, send
from tests.fakes.github import FakeGitHub
from tests.ports import free_ports, wait_for_port

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
GO = shutil.which("go")
GIT = shutil.which("git")
URL = "/api/creator/repository"


@pytest.fixture
async def world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    isolated_settings: Path,
) -> AsyncIterator[World]:
    """The E07.S2 world with Daniel, the builder, verified too, and Creator sign-in on."""
    (isolated_settings / "builder_token_pepper").write_text(secrets.token_urlsafe(32))
    get_settings.cache_clear()
    async for w in make_world(auth, people, gh, monkeypatch, verified=(LEADER, MAYA, DANIEL)):
        yield w


async def user_id(w: World, email: str) -> uuid.UUID:
    async with (await _db(w.auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        return user.id


async def builder_token(w: World, email: str = DANIEL) -> str:
    """What ``creator login`` ends with: a builder token for the team (issued directly)."""
    settings = get_settings(DeviceAuthSettings)
    pepper = settings.pepper()
    assert pepper is not None
    uid = await user_id(w, email)
    now = datetime.now(UTC)
    async with (await _db(w.auth)).session() as db:
        choices, _ = await builder_options(db, uid, now=now, grace=settings.grace())
        token, _ = await issue_token(
            db,
            pepper=pepper,
            settings=settings,
            user_id=uid,
            choice=choices[0],
            client_name="Creator test on Linux (amd64)",
            device_name=None,
            now=now,
        )
        await db.commit()
    return token


async def creator_get(w: World, token: str | None) -> Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return await w.auth.client.get(URL, headers=headers)


async def creator_resend(w: World, token: str) -> Response:
    return await w.auth.client.post(f"{URL}/resend", headers={"Authorization": f"Bearer {token}"})


async def test_creator_reads_the_repository_and_its_own_invitation(world: World) -> None:
    w, fake = world, world.gh
    token = await builder_token(w)

    # Before the leader creates it: nothing to clone yet, and Creator can tell why.
    before = await creator_get(w, token)
    assert before.status_code == 200, before.text
    assert before.headers["cache-control"] == "no-store"
    body = before.json()
    assert body["stage"] == "can_create"
    assert body["repository"] is None
    assert body["invite"]["status"] == "not_invited"
    assert body["invite"]["github_login"] == LOGINS[DANIEL]

    assert (await w.create()).status_code == 200
    await w.run_job()
    body = (await creator_get(w, token)).json()
    full = f"{fake.org}/{body['repository']['name']}"
    assert body["stage"] == "ready"
    assert body["repository"] == {
        "name": body["repository"]["name"],
        "full_name": full,
        "url": f"{fake.root_url}/{full}",
        "clone_url": f"{fake.root_url}/{full}.git",
        "invitation_url": f"{fake.root_url}/{full}/invitations",
    }
    assert body["invite"]["status"] == "pending"
    assert body["invite"]["can_resend"] is True

    # Daniel accepts on GitHub; the webhook reaches PathCreators; Creator sees it.
    accept_invitation(fake, LOGINS[DANIEL])
    delivery = await wait_for_delivery(fake, "member", "added")
    assert (await w.deliver(delivery)).status_code == 202
    body = (await creator_get(w, token)).json()
    assert body["invite"]["status"] == "accepted"
    assert body["invite"]["accepted_login"] == LOGINS[DANIEL]
    assert body["invite"]["can_resend"] is False
    assert "token" not in json.dumps(body).lower()  # no credential of any kind


async def test_a_builder_token_is_required(world: World) -> None:
    for token in (None, "pcb_" + secrets.token_urlsafe(32), "not-a-token"):
        r = await creator_get(world, token)
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "not_signed_in"
        assert r.headers["www-authenticate"].startswith("Bearer")
    r = await world.auth.client.post(f"{URL}/resend")
    assert r.status_code == 401


async def test_a_builder_resends_their_own_invitation_within_the_daily_limit(
    world: World,
) -> None:
    w, fake = world, world.gh
    token = await builder_token(w)
    assert (await w.create()).status_code == 200
    await w.run_job()
    [first] = [i for i in fake.state.invitations.values() if i.invitee == LOGINS[DANIEL]]

    resent = await creator_resend(w, token)
    assert resent.status_code == 200, resent.text
    assert resent.json()["invite"]["status"] == "pending"
    mine = [i for i in fake.state.invitations.values() if i.invitee == LOGINS[DANIEL]]
    assert len(mine) == 1
    assert mine[0].id != first.id  # the old one was withdrawn, a new one sent
    assert "team_repository.invite_resent" in await audit_actions(w.auth, w.team_id)

    for _ in range(2):
        assert (await creator_resend(w, token)).status_code == 200
    limited = await creator_resend(w, token)
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "resend_limit"
    assert (await creator_get(w, token)).json()["invite"]["can_resend"] is False


async def test_the_team_page_lets_a_member_resend_only_their_own(world: World) -> None:
    w = world
    assert (await w.create()).status_code == 200
    await w.run_job()
    daniel = await w.as_(DANIEL)
    rows = {m["display_name"]: m for m in (await w.overview(DANIEL))["members"]}
    assert rows["Daniel"]["can_resend"] is True
    assert rows["Maya"]["can_resend"] is False
    maya_id, daniel_id = rows["Maya"]["user_id"], rows["Daniel"]["user_id"]
    other = await send(daniel, "POST", f"{w.base}/members/{maya_id}/resend")
    assert other.status_code == 403
    assert other.json()["detail"]["code"] == "leader_only"
    own = await send(daniel, "POST", f"{w.base}/members/{daniel_id}/resend")
    assert own.status_code == 200, own.text


# --- the story demo: the real creator, the real API and gateway, the fake GitHub's git ----------


@contextmanager
def servers(
    run: Path, secrets_dir: Path, github: FakeGitHub, app_database_url: str
) -> Iterator[str]:
    """The API and the AI gateway as processes on free ports; yields the API URL."""
    api_port, gw_port = free_ports(2)
    github.write_secrets(secrets_dir)  # the GitHub App's credentials, as the platform reads them
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("PATHCREATORS", "ANTHROPIC"))},
        "PATHCREATORS_SECRETS_DIR": str(secrets_dir),
        "PATHCREATORS_DATABASE_URL": app_database_url,
        "PATHCREATORS_ENVIRONMENT": "local",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": f"http://127.0.0.1:{api_port}",
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_GATEWAY_PUBLIC_URL": f"http://127.0.0.1:{gw_port}",
        "PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP": "false",
        "PATHCREATORS_GITHUB_API_URL": github.api_url,
        "PATHCREATORS_GITHUB_ORG": github.org,
    }
    uvicorn = [sys.executable, "-m", "uvicorn", "--host", "127.0.0.1", "--no-access-log"]
    commands = {
        api_port: [*uvicorn, "--port", str(api_port), "--factory", "pathcreators.app:create_app"],
        gw_port: [
            *uvicorn,
            "--port",
            str(gw_port),
            "--factory",
            "pathcreators.gateway.app:create_app",
        ],
    }
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for port, argv in commands.items():
            log = run / f"server-{port}.log"
            with log.open("wb") as out:
                proc = subprocess.Popen(  # noqa: S603 - fixed program, test-made arguments
                    argv, cwd=BACKEND, env=env, stdout=out, stderr=subprocess.STDOUT
                )
            procs.append(proc)
            wait_for_port(port, proc, log, timeout=45)
        yield f"http://127.0.0.1:{api_port}"
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


class Laptop:
    """Daniel's computer: a sandboxed home, Creator's file store, a stand-in ``claude``, git
    whose only GitHub sign-in is a local credential helper (his fake GitHub token)."""

    def __init__(self, run: Path, api: str, github_token: str, github_url: str) -> None:
        self.run = run
        self.home = run / "home"
        self.bin = run / "bin"
        for d in (self.home / ".config", self.home / ".claude", self.bin, run / "tmp"):
            d.mkdir(parents=True, exist_ok=True)
        self.creator = self.bin / "creator"
        subprocess.run(  # noqa: S603
            [GO or "go", "build", "-o", str(self.creator), "."],
            cwd=REPO / "cli",
            env={**os.environ, "CGO_ENABLED": "0"},
            check=True,
            timeout=300,
        )
        claude = self.bin / "claude"
        # --version, and "claude mcp add-json / remove --scope user" for the design MCP step
        # (E10.S1): the one server setup adds is kept in .claude.json (shell built-ins only: the
        # sandbox PATH has no rm).
        claude.write_text(
            "#!/bin/sh\n"
            '[ "$1" = --version ] && echo "2.1.332 (Claude Code)" && exit 0\n'
            'cfg="${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json"\n'
            '[ "$1 $2" = "mcp add-json" ] && printf \'{"mcpServers":{"%s":%s}}\\n\' "$5" "$6"'
            ' > "$cfg" && exit 0\n'
            '[ "$1 $2" = "mcp remove" ] && printf "{}\\n" > "$cfg" && exit 0\n'
            "exit 1\n"
        )
        claude.chmod(0o755)
        # Only what Creator needs: no GitHub CLI, Credential Manager or SSH from this machine.
        for tool in ("git", "sh", "cat"):
            found = shutil.which(tool)
            assert found, tool
            (self.bin / tool).symlink_to(found)
        helper = self.home / "github-sign-in"
        helper.write_text(
            "#!/bin/sh\n"
            'test "$1" = get || exit 0\n'
            "cat >/dev/null\n"
            f"printf 'username=%s\\npassword=%s\\n' '{LOGINS[DANIEL]}' '{github_token}'\n"
        )
        helper.chmod(0o700)
        (self.home / ".gitconfig").write_text(f"[credential]\n\thelper = {helper}\n")
        self.env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
            "PATH": str(self.bin),
            "PATHCREATORS_URL": api,
            # The fake GitHub instead of github.com (refused unless it and the API are local).
            "CREATOR_GITHUB_URL": github_url,
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "TMPDIR": str(run / "tmp"),
            "LANG": "C.UTF-8",
        }

    def creator_cmd(self, *args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(  # noqa: S603
            [str(self.creator), *args],
            env=self.env,
            cwd=self.home,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        sys.stdout.write(
            f"\n$ creator {' '.join(args)}   (exit {result.returncode})\n"
            f"{result.stdout}{result.stderr}"
        )
        return result


async def approve_code(w: World, user_code: str, email: str) -> None:
    """The builder approves the sign-in code in the browser (as approve.py does, E06.S5)."""
    settings = get_settings(DeviceAuthSettings)
    pepper, code = settings.pepper(), normalise_user_code(user_code)
    assert pepper is not None
    assert code is not None
    uid = await user_id(w, email)
    now = datetime.now(UTC)
    async with (await _db(w.auth)).session() as db:
        row = await find_by_user_code(db, pepper, code, now=now, for_update=True)
        assert not isinstance(row, str), row
        choices, _ = await builder_options(
            db, uid, now=now, grace=settings.grace(), hard_cap=settings.hard_cap()
        )
        await approve(db, row, user_id=uid, choice=choices[0], now=now)
        await db.commit()


async def sign_in(w: World, laptop: Laptop) -> None:
    log = laptop.run / "login.log"
    with log.open("w") as out:
        login = subprocess.Popen(  # noqa: S603, ASYNC220 - runs while we approve
            [str(laptop.creator), "login"],
            env=laptop.env,
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
        )
    code = ""
    for _ in range(150):
        found = re.search(r"\b[B-Z]{4}-[B-Z]{4}\b", log.read_text())
        if found:
            code = found.group(0)
            break
        await asyncio.sleep(0.1)
    assert code, log.read_text()
    await approve_code(w, code, DANIEL)
    for _ in range(600):
        if login.poll() is not None:
            break
        await asyncio.sleep(0.1)
    assert login.wait(timeout=5) == 0, log.read_text()


async def open_the_ai_window(w: World) -> None:
    """Event day: the AI window is open."""
    now = datetime.now(UTC)
    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = :s, build_starts_at = :s, window_opens_at = :s,"
                " window_closes_at = :c, ends_at = :e WHERE id = :id"
            ),
            {
                "s": now - timedelta(hours=1),
                "c": now + timedelta(hours=4),
                "e": now + timedelta(hours=5),
                "id": uuid.UUID(w.event_id),
            },
        )
        await db.commit()


def origin_of(folder: Path) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-C", str(folder), "config", "--get", "remote.origin.url"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def doctor_statuses(laptop: Laptop) -> tuple[int, dict[str, Any], dict[str, str]]:
    result = laptop.creator_cmd("doctor", "--json")
    report = json.loads(result.stdout)
    return result.returncode, report, {c["id"]: c["status"] for c in report["checks"]}


@pytest.mark.skipif(GO is None or GIT is None, reason="needs go (to build creator) and git")
async def test_demo_pending_invite_accept_clone_and_doctor(
    world: World, tmp_path: Path, isolated_settings: Path, app_database_url: str
) -> None:
    w, fake = world, world.gh
    assert (await w.create()).status_code == 200
    await w.run_job()  # the repository exists; everyone's invitation is pending
    row = await w.repo_row()
    full = row.full_name or ""
    clone_url = f"{fake.root_url}/{full}.git"
    github_token = fake.state.get_user(LOGINS[DANIEL]).token
    await open_the_ai_window(w)  # event day (doctor's gateway line needs the window open)

    with servers(tmp_path, isolated_settings, fake, app_database_url) as api:
        laptop = Laptop(tmp_path, api, github_token, fake.root_url)
        await sign_in(w, laptop)
        folder = laptop.home / "PathCreators" / row.name

        # 1. A builder with a pending invite runs setup and is told to accept.
        first = laptop.creator_cmd("setup", "--yes")
        said = first.stdout + first.stderr
        assert first.returncode == 1
        for words in (
            f"Accept your invitation to {full} on GitHub first",
            f"Open {fake.root_url}/{full}/invitations, signed in to GitHub as {LOGINS[DANIEL]}",
            "creator repo resend-invite",
            "Then run creator setup again",
        ):
            assert words in said, words
        assert not folder.exists()
        code, _, checks = doctor_statuses(laptop)
        assert code == 1
        assert checks["github-invite"] == "fail"

        # The offer: a new invitation (the old one is withdrawn).
        resent = laptop.creator_cmd("repo", "resend-invite")
        assert resent.returncode == 0, resent.stderr
        assert f"new invitation to {LOGINS[DANIEL]}" in resent.stdout

        # 2. Accept in the fake GitHub; its signed webhook reaches PathCreators; re-run.
        accept_invitation(fake, LOGINS[DANIEL])
        delivery = await wait_for_delivery(fake, "member", "added")
        assert (await w.deliver(delivery)).status_code == 202
        second = laptop.creator_cmd("setup", "--yes")
        assert second.returncode == 0, second.stdout + second.stderr
        assert f"Your team's code is in {folder}" in second.stdout
        assert "Your computer is ready." in second.stdout
        assert origin_of(folder) == clone_url
        for name in ("README.md", "CLAUDE.md", "app/main.py"):
            assert (folder / name).is_file(), name
        for path in laptop.home.rglob("*"):  # Creator kept no GitHub credential anywhere
            if path.is_file() and path.name != "github-sign-in":
                assert github_token not in path.read_text(errors="ignore"), path

        # 3. doctor is green.
        code, report, checks = doctor_statuses(laptop)
        assert code == 0, report
        for check in ("github-invite", "repo-access", "repo-clone", "repo-branch"):
            assert checks[check] == "ok", (check, report)
        # The one warning: this local gateway serves the built-in fake Mobbin (no key), and
        # doctor says so (E10.S1); everything else is green.
        warned = {c["id"]: c["message"] for c in report["checks"] if c["status"] == "warn"}
        assert set(warned) == {"design-gateway"}, report
        assert "made-up examples" in warned["design-gateway"]
        assert not [c for c in report["checks"] if c["status"] == "fail"], report
        assert "Design inspiration (Mobbin)" in laptop.creator_cmd("doctor").stdout

        # Setup again changes nothing; undo forgets the clone but keeps every file.
        again = laptop.creator_cmd("setup", "--yes")
        assert "Everything was already set up. Nothing was changed." in again.stdout
        undo = laptop.creator_cmd("setup", "--undo")
        assert undo.returncode == 0, undo.stdout + undo.stderr
        assert f"Your team's repository stays in {folder}" in undo.stdout
        assert (folder / "README.md").is_file()
