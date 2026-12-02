"""E07.S2 end to end on a real database: the leader creates the team repository and everyone is
invited (GIT-01 … GIT-06, D-14, ADR-004).

GitHub is the fake GitHub over HTTP with real git repositories behind it, talked to by the
real githubkit client; the starter template is ``templates/team-repo``. The hosting space is
made by the real namespace reconciler on the in-memory Kubernetes API (so the deploy
ServiceAccount and its token are real objects there); the database part is scripted. Webhooks
are the deliveries the fake GitHub signed with the App's secret, replayed into the API.

The story demo is ``test_demo_leader_creates_the_repository_and_everyone_is_invited``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest
import yaml
from httpx2 import Response
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.integrations.github import GitHubAppClient
from pathcreators.integrations.github.webhooks import sign
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.integrations.kubernetes.team_namespace import TeamNamespaceSettings
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.reconcilers.repository import RepositoryReconciler
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import TeamRepoCollaborator, TeamRepository
from pathcreators.team_repos.settings import TeamRepoSettings
from pathcreators.team_repos.sync import ENVIRONMENT_VARIABLE, VARIABLES, RepositoryWorker
from tests.db._auth_support import AuthHarness
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    DANIEL,
    LEADER,
    MAYA,
    SAM,
    STRANGER,
    auth,
    make_manager,
    people,
    team_with_members,
)
from tests.db.test_teams_api import People, _db, ok, problem, send
from tests.fakes.github import FakeGitHub, Limits, running_fake_github
from tests.fakes.github.hooks import Delivery

TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "templates" / "team-repo"
TEMPLATE = "pathcreators-template"
LOGINS = {LEADER: "lena-leads", MAYA: "maya-makes", DANIEL: "daniel-pcdemo-x9"}


@pytest.fixture(autouse=True)
async def quiet_outbox(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    get_settings.cache_clear()
    yield
    await outbox.stop_scheduled_retry()


@pytest.fixture(autouse=True)
def _no_local_orchestrator() -> Iterator[None]:
    yield
    service.set_local_orchestrator(None)


def fake_github(tmp_path: Path, **kw: Any) -> Any:
    return running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, **kw)


@pytest.fixture
def gh(tmp_path: Path) -> Iterator[FakeGitHub]:
    with fake_github(tmp_path) as fake:
        yield fake


@dataclass
class World:
    auth: AuthHarness
    people: People
    gh: FakeGitHub
    github: GitHubAppClient
    k8s: FakeKubernetesApi
    orch: Orchestrator
    repo_part: RepositoryReconciler
    event_id: str
    team_id: str

    @property
    def base(self) -> str:
        return f"/api/team-repository/teams/{self.team_id}"

    async def as_(self, email: str) -> AuthHarness:
        return await self.people(email)

    async def overview(self, email: str = LEADER) -> dict[str, Any]:
        result: dict[str, Any] = await ok(await self.as_(email), "GET", self.base)
        return result

    async def run_job(self) -> None:
        await self.orch.reconcile_team(uuid.UUID(self.team_id))

    async def env(self) -> TeamEnvironment:
        async with (await _db(self.auth)).session() as db:
            return (
                await db.scalars(
                    select(TeamEnvironment).where(
                        TeamEnvironment.team_id == uuid.UUID(self.team_id)
                    )
                )
            ).one()

    async def repo_row(self) -> TeamRepository:
        async with (await _db(self.auth)).session() as db:
            return (
                await db.scalars(
                    select(TeamRepository).where(TeamRepository.team_id == uuid.UUID(self.team_id))
                )
            ).one()

    def members(self, overview: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {m["display_name"]: m for m in overview["members"]}

    async def verify_username(self, email: str) -> None:
        saved = await ok(
            await self.as_(email),
            "PATCH",
            f"/api/intake/teams/{self.team_id}/me",
            {"github_username": LOGINS[email]},
        )
        assert saved["answers"]["github"]["verified"] is True

    async def deliver(self, delivery: Delivery) -> Response:
        """GitHub POSTs a webhook delivery to the API."""
        return await self.auth.client.post(
            "/api/github/webhook", content=delivery.body, headers=delivery.headers
        )

    async def create(self, name: str | None = None) -> Response:
        if name is None:
            name = (await self.overview())["suggested_name"]
        return await send(await self.as_(LEADER), "POST", self.base, {"name": name})


async def make_world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    *,
    verified: tuple[str, ...] = (LEADER, MAYA),
    max_attempts: int = 5,
    environments: Literal["required", "off"] = "required",
) -> AsyncIterator[World]:
    """Lena leads, Maya is a participant, Daniel a builder. The verified ones gave their GitHub
    username in the intake; the team is approved and its environment is at AwaitingRepo."""
    monkeypatch.setenv("PATHCREATORS_GITHUB_WEBHOOK_SECRET", gh.webhook_secret)
    monkeypatch.setenv("PATHCREATORS_GITHUB_ORG", gh.org)
    get_settings.cache_clear()
    github = GitHubAppClient(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url=gh.api_url,
        max_rate_limit_wait=0,
        mutation_interval=0,
    )
    previous = getattr(auth.app.state, "github", None)
    auth.app.state.github = github
    for login in LOGINS.values():
        gh.add_user(login)
    event_id, team_id = await team_with_members(auth, people)
    w_people = people
    database = await _db(auth)
    k8s = FakeKubernetesApi()
    settings = TeamRepoSettings(
        team_repo_apps_domain="apps.e07s2.localtest.me", team_repo_populate_timeout_seconds=10
    )
    worker = RepositoryWorker(
        github, k8s, settings, org=gh.org, template=TEMPLATE, environments=environments
    )
    repo_part = RepositoryReconciler(worker=worker, settings=settings)
    namespace = NamespaceReconciler(
        api=k8s, settings=TeamNamespaceSettings(team_namespace_manage_cluster_policies=True)
    )
    orch = Orchestrator(
        database,
        RecordingRunner(),
        [
            namespace,
            Scripted("database", ("namespace",)),
            Scripted("web_address", ("namespace",)),  # E07.S4; every registered part has a row
            repo_part,
        ],
        OrchestratorSettings(orchestrator_max_attempts=max_attempts),
        clock=Clock(),
    )
    orch.install()
    world = World(auth, w_people, gh, github, k8s, orch, repo_part, event_id, team_id)
    for email in verified:
        await world.verify_username(email)

    manager = await people(SAM)
    await make_manager(auth, SAM, event_id)
    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    await outbox.drain(database)  # team.approved: the environment row
    await world.run_job()  # the worker: hosting space and database
    assert (await world.env()).state == "awaiting_repo"
    try:
        yield world
    finally:
        auth.app.state.github = previous
        await github.aclose()


@pytest.fixture
async def world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[World]:
    async for w in make_world(auth, people, gh, monkeypatch):
        yield w


def git(
    *args: str, cwd: Path | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed program, test-made arguments
        ["git", "-c", "credential.helper=", *args],  # noqa: S607
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
        env={
            "GIT_TERMINAL_PROMPT": "0",
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(cwd or Path.cwd()),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        },
    )


def clone_url(gh: FakeGitHub, full_name: str, user: str, token: str) -> str:
    host = gh.root_url.removeprefix("http://")
    return f"http://{user}:{token}@{host}/{full_name}.git"


def accept_invitation(gh: FakeGitHub, login: str) -> int:
    """The person opens GitHub's email and accepts (with their own token)."""
    token = gh.state.get_user(login).token
    with httpx.Client(base_url=gh.api_url, timeout=10) as c:
        mine = c.get("/user/repository_invitations", headers={"Authorization": f"token {token}"})
        [invitation] = mine.json()
        accepted = c.patch(
            f"/user/repository_invitations/{invitation['id']}",
            headers={"Authorization": f"token {token}"},
        )
    assert accepted.status_code == 204
    return int(invitation["id"])


async def wait_for_delivery(gh: FakeGitHub, event: str, action: str, count: int = 1) -> Delivery:
    for _ in range(200):
        found = [d for d in gh.deliveries(event) if d.action == action]
        if len(found) >= count:
            return found[count - 1]
        await asyncio.sleep(0.02)
    raise AssertionError(f"no {event}.{action} delivery")


async def audit_actions(harness: AuthHarness, team_id: str) -> list[str]:
    async with (await _db(harness)).session() as db:
        rows = await db.execute(
            text("SELECT action FROM audit_events WHERE team_id = :t ORDER BY seq"),
            {"t": uuid.UUID(team_id)},
        )
        return [r[0] for r in rows.all()]


# --- the demo ---------------------------------------------------------------------------------


async def test_demo_leader_creates_the_repository_and_everyone_is_invited(
    world: World, tmp_path: Path
) -> None:
    w, gh = world, world.gh

    # 1. An approved team, environment at AwaitingRepo: the leader sees the button, the name
    #    suggestion and the builder who hasn't given a GitHub username yet.
    before = await w.overview(LEADER)
    assert before["stage"] == "can_create"
    assert before["can_create"] is True
    assert before["suggested_name"].endswith(uuid.UUID(w.team_id).hex[:6])
    assert [(m["display_name"], m["reason"]) for m in before["missing_usernames"]] == [
        ("Daniel", "missing")
    ]
    assert (await w.overview(MAYA))["can_create"] is False  # only the leader clicks

    # 2. The leader clicks: recorded, the environment is CreatingRepo, the worker is queued.
    clicked = await w.create()
    assert clicked.status_code == 200, clicked.text
    assert clicked.json()["stage"] == "creating"
    assert (await w.env()).state == "creating_repo"

    # 3. The worker's job: the repository is created and members are invited.
    await w.run_job()
    env = await w.env()
    assert env.state == "ready"  # 5. ... the environment reaches Ready
    row = await w.repo_row()
    name = before["suggested_name"]
    assert row.full_name == f"{gh.org}/{name}"
    assert env.repo_url == row.html_url
    fake_repo = gh.state.get_repo(gh.org, name)
    assert fake_repo.private
    assert fake_repo.template_full_name == f"{gh.org}/{TEMPLATE}"

    # "Create from template" gives a clonable repository with the template's files.
    token = next(iter(gh.state.tokens))
    dest = tmp_path / "clone"
    git("clone", "--quiet", clone_url(gh, row.full_name or "", "x-access-token", token), str(dest))
    for path in ("README.md", "CLAUDE.md", "Dockerfile", "app/main.py", "deploy/deploy.sh"):
        assert (dest / path).is_file(), path
    assert (dest / ".github/workflows/deploy.yml").is_file()

    # The deploy workflow is wired: the namespace's deploy kubeconfig as a secret of the
    # main-only "live" environment, the rest as variables (what a workflow run would receive).
    with gh.control() as c:
        run_env = c.get(
            f"/_fake/repos/{gh.org}/{name}/actions", params={"environment": "live"}
        ).json()
        # F-03: a run on any other branch gets nothing (GitHub refuses the job), and a job
        # outside the environment gets no PC_KUBECONFIG.
        other = c.get(
            f"/_fake/repos/{gh.org}/{name}/actions",
            params={"environment": "live", "ref": "refs/heads/steal"},
        )
        assert other.status_code == 409
        assert c.get(f"/_fake/repos/{gh.org}/{name}/actions").json()["secrets"] == {}
    assert set(run_env["secrets"]) == {"PC_KUBECONFIG"}
    kubeconfig = yaml.safe_load(run_env["secrets"]["PC_KUBECONFIG"])
    assert kubeconfig["contexts"][0]["context"]["namespace"] == env.namespace
    assert kubeconfig["users"][0]["user"]["token"].startswith(f"fake-token-{env.namespace}-deploy")
    assert w.k8s.tokens == [(env.namespace, "deploy", 72 * 3600)]
    # Plus the environment the template's job runs in (mode required).
    assert set(run_env["variables"]) == {*VARIABLES, ENVIRONMENT_VARIABLE}
    assert run_env["variables"][ENVIRONMENT_VARIABLE] == "live"
    assert run_env["variables"]["PC_IMAGE"] == f"ghcr.io/{gh.org}/{name}"
    assert run_env["variables"]["PC_NAMESPACE"] == env.namespace
    assert run_env["variables"]["PC_APP_HOST"].endswith(".apps.e07s2.localtest.me")

    # Every member with a verified username is invited as an outside collaborator with write.
    invited = {i.invitee: i.permission for i in gh.state.invitations.values()}
    assert invited == {"lena-leads": "push", "maya-makes": "push"}
    after = await w.overview(MAYA)
    assert after["stage"] == "ready"
    assert after["repository"]["url"] == row.html_url
    status = {n: m["status"] for n, m in w.members(after).items()}
    assert status == {"Lena Leader": "pending", "Maya": "pending", "Daniel": "no_username"}

    # 4. Maya accepts on GitHub; GitHub's signed member.added webhook flips her to accepted.
    accept_invitation(gh, "maya-makes")
    delivery = await wait_for_delivery(gh, "member", "added")
    assert (await w.deliver(delivery)).status_code == 202
    maya = w.members(await w.overview(LEADER))["Maya"]
    assert (maya["status"], maya["accepted_login"]) == ("accepted", "maya-makes")
    assert maya["can_resend"] is False
    # The same delivery again changes nothing.
    assert (await w.deliver(delivery)).json()["detail"] == "duplicate delivery ignored"
    # Maya can push; someone not on the team can't even read.
    maya_token = gh.state.get_user("maya-makes").token
    work = tmp_path / "maya"
    git("clone", "--quiet", clone_url(gh, row.full_name or "", "maya-makes", maya_token), str(work))
    (work / "docs" / "PLAN.md").write_text("# Our plan\n\nFor the people at the night shelter.\n")
    git(
        "-c",
        "user.name=Maya",
        "-c",
        "user.email=m@example.invalid",
        "commit",
        "-qam",
        "plan",
        cwd=work,
    )
    git("push", "--quiet", "origin", "HEAD:main", cwd=work)
    outsider = gh.add_user("not-on-the-team")
    denied = git(
        "clone",
        "--quiet",
        clone_url(gh, row.full_name or "", outsider.login, outsider.token),
        str(tmp_path / "nope"),
        check=False,
    )
    assert denied.returncode != 0

    # 6. Daniel verifies his username later: the sync job back-fills his invitation.
    await w.verify_username(DANIEL)
    await w.repo_part.sync_job(w.orch)
    assert "daniel-pcdemo-x9" in {i.invitee for i in gh.state.invitations.values()}
    final = await w.overview(LEADER)
    assert final["missing_usernames"] == []
    assert w.members(final)["Daniel"]["status"] == "pending"
    assert (await w.env()).state == "ready"

    actions = await audit_actions(w.auth, w.team_id)
    for action in (
        "team_repository.requested",
        "team_environment.part_requested",
        "team_repository.created",
        "team_repository.wired",
        "team_repository.member_invited",
        "team_environment.ready",
        "team_repository.invite_accepted",
    ):
        assert action in actions, action
    details = await audit_details_text(w.auth, w.team_id)
    assert "fake-token" not in details  # the deploy token never reaches the audit log


async def audit_details_text(harness: AuthHarness, team_id: str) -> str:
    async with (await _db(harness)).session() as db:
        rows = await db.execute(
            text("SELECT details::text FROM audit_events WHERE team_id = :t"),
            {"t": uuid.UUID(team_id)},
        )
        return "\n".join(r[0] for r in rows.all())


# --- who may do what ----------------------------------------------------------------------------


async def test_only_the_leader_creates_and_only_once(world: World) -> None:
    w = world
    stranger = await w.as_(STRANGER)
    problem(await send(stranger, "GET", w.base), 404, "not_found")
    problem(await send(stranger, "POST", w.base, {"name": "bn1-x"}), 404, "not_found")
    maya = await w.as_(MAYA)
    problem(await send(maya, "POST", w.base, {"name": "maya-repo"}), 403, "leader_only")
    problem(await w.create("No Spaces Allowed"), 422, "invalid_name")
    problem(await w.create("-edge-"), 422, "invalid_name")
    problem(await w.create(TEMPLATE), 422, "invalid_name")
    manager_view = await w.overview(SAM)  # managers read it, but don't click
    assert manager_view["can_create"] is False
    assert (await w.create("lamplight-repo")).status_code == 200
    problem(await w.create("lamplight-repo"), 409, "already_requested")
    await w.run_job()
    problem(await w.create("lamplight-repo"), 409, "already_requested")
    assert (await w.overview())["can_create"] is False  # the button disappears (GIT-01)


async def test_a_name_another_team_has_is_refused(world: World) -> None:
    async with (await _db(world.auth)).session() as db:
        other = (await db.execute(text("SELECT id FROM events LIMIT 1"))).scalar_one()
        other_team = uuid.uuid4()
        leader = (await db.execute(text("SELECT id FROM users LIMIT 1"))).scalar_one()
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:id, :e, 'Other', :l, 'approved')"
            ),
            {"id": other_team, "e": other, "l": leader},
        )
        await db.execute(
            text(
                "INSERT INTO team_repositories (team_id, event_id, name, requested_at)"
                " VALUES (:t, :e, 'taken-name', now())"
            ),
            {"t": other_team, "e": other},
        )
        await db.commit()
    problem(await world.create("taken-name"), 409, "name_taken")
    assert (await world.env()).state == "awaiting_repo"


async def test_the_button_waits_for_the_environment(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
) -> None:
    _, team_id = await team_with_members(auth, people)
    leader = await people(LEADER)
    view = await ok(leader, "GET", f"/api/team-repository/teams/{team_id}")
    assert view["stage"] == "not_approved"  # pending approval
    assert view["can_create"] is False
    response = await send(leader, "POST", f"/api/team-repository/teams/{team_id}", {"name": "abc"})
    problem(response, 409, "team_not_approved")


# --- GitHub's answers -----------------------------------------------------------------------------


async def test_a_name_github_has_for_something_else_gets_a_suffix(world: World) -> None:
    w = world
    name = (await w.overview())["suggested_name"]
    w.gh.state.add_repo(w.gh.org, name, private=False)  # someone made it by hand
    await w.create(name)
    await w.run_job()
    assert (await w.env()).state == "ready"
    assert (await w.repo_row()).name == f"{name}-2"
    assert (await w.overview())["repository"]["name"] == f"{name}-2"


async def test_a_failed_creation_can_be_tried_again_by_the_leader(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async for w in make_world(auth, people, gh, monkeypatch, max_attempts=1):
        gh.fail_next("server_error", path_prefix="/repos/", count=10)
        await w.create()
        await w.run_job()
        assert (await w.env()).state == "failed"
        failed = await w.overview()
        assert failed["stage"] == "failed"
        assert "GitHub didn't answer" in failed["error"]
        assert failed["can_create"] is True
        gh.state.faults.clear()
        assert (await w.create(failed["suggested_name"])).status_code == 200
        await w.run_job()
        assert (await w.env()).state == "ready"
        assert (await w.overview())["stage"] == "ready"


async def test_a_missing_app_permission_stops_without_retrying(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    perms = {"administration": "write", "contents": "read", "metadata": "read", "secrets": "write"}
    with fake_github(tmp_path, permissions=perms) as gh:
        async for w in make_world(auth, people, gh, monkeypatch):
            await w.create()
            await w.run_job()  # variables need the Variables permission
            assert (await w.env()).state == "failed"
            assert "missing a permission" in (await w.overview())["error"]


async def test_a_missing_template_is_reported_plainly(world: World) -> None:
    w = world
    template = w.gh.state.get_repo(w.gh.org, TEMPLATE)
    del w.gh.state.repos[template.full_name.lower()]
    await w.create()
    await w.run_job()
    assert (await w.env()).state == "failed"  # no retries: it won't fix itself
    assert "starter template" in (await w.overview())["error"]


# --- membership follows the team (GIT-04) --------------------------------------------------------


async def test_a_member_who_leaves_loses_access(world: World, tmp_path: Path) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))

    leader = await w.as_(LEADER)
    maya_id = w.members(await w.overview())["Maya"]["user_id"]
    removed = await send(leader, "DELETE", f"/api/teams/{w.team_id}/members/{maya_id}")
    assert removed.status_code in (200, 204), removed.text
    await outbox.drain(await _db(w.auth))  # team.member_removed: marked for removal
    async with (await _db(w.auth)).session() as db:
        statuses = (await db.scalars(select(TeamRepoCollaborator.status))).all()
    assert "removing" in statuses

    await w.repo_part.sync_job(w.orch)
    row = await w.repo_row()
    assert "maya-makes" not in gh.state.get_repo(gh.org, row.name).collaborators
    # GitHub says so too; the webhook finds nothing left to do.
    assert (await w.deliver(await wait_for_delivery(gh, "member", "removed"))).status_code == 202
    names = {m["display_name"] for m in (await w.overview())["members"]}
    assert "Maya" not in names
    maya_token = gh.state.get_user("maya-makes").token
    lost = git(
        "clone",
        "--quiet",
        clone_url(gh, row.full_name or "", "maya-makes", maya_token),
        str(tmp_path / "gone"),
        check=False,
    )
    assert lost.returncode != 0
    assert "team_repository.member_removed" in await audit_actions(w.auth, w.team_id)


async def test_an_owner_removing_someone_on_github_is_shown(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "lena-leads")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    row = await w.repo_row()
    async with httpx.AsyncClient(base_url=gh.api_url, timeout=10) as c:  # an owner, on GitHub
        owner_token = gh.state.issue_installation_token(gh.installation_id).value
        await c.delete(
            f"/repos/{row.full_name}/collaborators/lena-leads",
            headers={"Authorization": f"token {owner_token}"},
        )
    assert (await w.deliver(await wait_for_delivery(gh, "member", "removed"))).status_code == 202
    lena = w.members(await w.overview())["Lena Leader"]
    assert lena["status"] == "removed_on_github"
    assert lena["can_resend"] is True
    await w.repo_part.sync_job(w.orch)  # not invited again on its own
    assert "lena-leads" not in {i.invitee for i in gh.state.invitations.values()}


# --- status from polling, and resend (GIT-05) -----------------------------------------------------


async def test_polling_catches_missed_webhooks_and_resend_works(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "lena-leads")  # the webhook never arrives
    maya_invitation = next(i for i in gh.state.invitations.values() if i.invitee == "maya-makes")
    with gh.control() as c:
        c.post(f"/_fake/invitations/{maya_invitation.id}/expire")
    await w.repo_part.poll_job(w.orch)
    view = w.members(await w.overview())
    assert view["Lena Leader"]["status"] == "accepted"
    assert view["Maya"]["status"] == "expired"
    assert view["Maya"]["can_resend"] is True

    url = f"{w.base}/members/{view['Maya']['user_id']}/resend"
    for _ in range(3):
        resent = await send(await w.as_(LEADER), "POST", url)
        assert resent.status_code == 200, resent.text
    assert w.members(resent.json())["Maya"]["status"] == "pending"
    open_for_maya = [i for i in gh.state.invitations.values() if i.invitee == "maya-makes"]
    assert len(open_for_maya) == 1  # the old one was withdrawn each time
    assert open_for_maya[0].id != maya_invitation.id
    problem(await send(await w.as_(LEADER), "POST", url), 429, "resend_limit")
    lena_url = f"{w.base}/members/{view['Lena Leader']['user_id']}/resend"
    # A member may resend only their own invitation (E07.S3), under the same daily limit.
    problem(await send(await w.as_(MAYA), "POST", url), 429, "resend_limit")
    problem(await send(await w.as_(MAYA), "POST", lena_url), 403, "leader_only")
    problem(await send(await w.as_(LEADER), "POST", lena_url), 409, "already_accepted")
    daniel_url = f"{w.base}/members/{view['Daniel']['user_id']}/resend"
    problem(await send(await w.as_(SAM), "POST", daniel_url), 409, "no_verified_username")
    assert "team_repository.invite_resent" in await audit_actions(w.auth, w.team_id)


async def test_a_declined_invitation_is_not_sent_again_automatically(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    declined = next(i for i in gh.state.invitations.values() if i.invitee == "maya-makes")
    del gh.state.invitations[declined.id]  # Maya declines on GitHub
    await w.repo_part.poll_job(w.orch)
    maya = w.members(await w.overview())["Maya"]
    assert maya["status"] == "failed"
    assert "declined" in maya["error"]
    await w.repo_part.sync_job(w.orch)
    assert "maya-makes" not in {i.invitee for i in gh.state.invitations.values()}


async def test_the_invitation_limit_is_shown_per_member(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with fake_github(tmp_path, limits=Limits(invitations_per_repo_per_day=1)) as gh:
        async for w in make_world(auth, people, gh, monkeypatch):
            await w.create()
            await w.run_job()
            assert (await w.env()).state == "ready"  # one refusal doesn't stop the rest
            view = w.members(await w.overview())
            assert view["Lena Leader"]["status"] == "pending"
            assert view["Maya"]["status"] == "failed"
            assert "limits how many people" in view["Maya"]["error"]


# --- withdrawn before the event -------------------------------------------------------------------


async def test_a_withdrawn_team_loses_access_but_keeps_the_repository(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'withdrawn', withdrawn_at = now() WHERE id = :t"),
            {"t": uuid.UUID(w.team_id)},
        )
        await db.commit()
    await w.run_job()  # teardown, part by part (the repository first)
    row = await w.repo_row()
    fake_repo = gh.state.get_repo(gh.org, row.name)
    assert fake_repo.collaborators == {}
    assert not [i for i in gh.state.invitations.values() if i.repo == fake_repo.full_name]
    async with (await _db(w.auth)).session() as db:
        assert (await db.scalars(select(TeamRepoCollaborator))).all() == []


# --- the webhook receiver -------------------------------------------------------------------------


async def post_webhook(
    harness: AuthHarness, body: bytes, headers: dict[str, str] | dict[str, str | bytes]
) -> Response:
    raw = [(k.encode(), v if isinstance(v, bytes) else v.encode()) for k, v in headers.items()]
    return await harness.client.post("/api/github/webhook", content=body, headers=raw)


async def test_webhooks_must_be_signed_with_our_secret(world: World) -> None:
    w, gh = world, world.gh
    body = b'{"zen": "Keep it logically awesome.", "hook_id": 1}'
    base = {"X-GitHub-Event": "ping", "X-GitHub-Delivery": str(uuid.uuid4())}
    good = sign(gh.webhook_secret, body)
    cases: dict[str, dict[str, str | bytes]] = {
        "missing": {},
        "malformed": {"X-Hub-Signature-256": "sha256=nothex"},
        "sha1": {"X-Hub-Signature-256": "sha1=" + "0" * 40},
        "wrong": {"X-Hub-Signature-256": sign("not-the-secret", body)},
        "non-ascii": {"X-Hub-Signature-256": ("sha256=" + "é" * 64).encode()},
    }
    for name, extra in cases.items():
        response = await post_webhook(w.auth, body, {**base, **extra})
        assert response.status_code == 401, name
    tampered = await post_webhook(w.auth, body + b" ", {**base, "X-Hub-Signature-256": good})
    assert tampered.status_code == 401
    ok_ping = await post_webhook(w.auth, body, {**base, "X-Hub-Signature-256": good})
    assert ok_ping.status_code == 202  # an event we don't act on is recorded and ignored
    again = await post_webhook(w.auth, body, {**base, "X-Hub-Signature-256": good})
    assert again.json()["detail"] == "duplicate delivery ignored"
    no_guid = await post_webhook(
        w.auth, body, {"X-GitHub-Event": "ping", "X-Hub-Signature-256": good}
    )
    assert no_guid.status_code == 400
    garbage = b'{"action": "added"}'
    bad_payload = await post_webhook(
        w.auth,
        garbage,
        {
            "X-GitHub-Event": "member",
            "X-GitHub-Delivery": str(uuid.uuid4()),
            "X-Hub-Signature-256": sign(gh.webhook_secret, garbage),
        },
    )
    assert bad_payload.status_code == 400


async def test_without_a_secret_the_receiver_refuses(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PATHCREATORS_GITHUB_WEBHOOK_SECRET")
    (tmp_path / "no-secrets").mkdir()
    monkeypatch.setenv("PATHCREATORS_SECRETS_DIR", str(tmp_path / "no-secrets"))
    get_settings.cache_clear()
    body = b"{}"
    response = await post_webhook(
        world.auth,
        body,
        {
            "X-GitHub-Event": "ping",
            "X-GitHub-Delivery": "x",
            "X-Hub-Signature-256": sign("anything", body),
        },
    )
    assert response.status_code == 503


async def test_a_failed_delivery_is_processed_when_redelivered(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    delivery = await wait_for_delivery(gh, "member", "added")

    from pathcreators.team_repos import webhooks

    real = webhooks._collaborator
    calls = {"n": 0}

    async def flaky(session: Any, event: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("the database hiccuped")
        await real(session, event)

    monkeypatch.setattr(webhooks, "_collaborator", flaky)
    assert (await w.deliver(delivery)).status_code == 500
    assert w.members(await w.overview())["Maya"]["status"] == "pending"
    assert (await w.deliver(delivery)).status_code == 202  # the redelivery is processed
    assert w.members(await w.overview())["Maya"]["status"] == "accepted"


# --- review fixes: credentials, re-approval, pull secret, accounts, removals ----------------


async def kubeconfig_token(w: World, name: str) -> str:
    """The deploy token a run on main gets, in the environment the template's job names
    (``vars.PC_DEPLOY_ENVIRONMENT``: ``live``, or none when the variable is unset)."""
    with w.gh.control() as c:
        path = f"/_fake/repos/{w.gh.org}/{name}/actions"
        environment = c.get(path).json()["variables"].get("PC_DEPLOY_ENVIRONMENT")
        params = {"environment": environment} if environment else {}
        run_env = c.get(path, params=params).json()
    token: str = yaml.safe_load(run_env["secrets"]["PC_KUBECONFIG"])["users"][0]["user"]["token"]
    return token


async def set_repo(w: World, **values: Any) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in values)
    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text(f"UPDATE team_repositories SET {sets} WHERE team_id = :t"),  # noqa: S608
            {**values, "t": uuid.UUID(w.team_id)},
        )
        await db.commit()


async def move_event(w: World, ends_at: datetime) -> None:
    starts = ends_at - timedelta(hours=6)
    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = :s, ends_at = :e, build_starts_at = :b,"
                " window_opens_at = :s, window_closes_at = :wc WHERE id = :id"
            ),
            {
                "s": starts,
                "e": ends_at,
                "b": starts + timedelta(minutes=30),
                "wc": starts + timedelta(hours=5),
                "id": uuid.UUID(w.event_id),
            },
        )
        await db.commit()


async def test_the_namespace_pulls_the_teams_own_package(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    env, row = await w.env(), await w.repo_row()
    secret = w.k8s.find("Secret", "ghcr-pull", env.namespace)
    assert secret["type"] == "kubernetes.io/dockerconfigjson"
    config = json.loads(base64.b64decode(secret["data"][".dockerconfigjson"]))
    login = config["auths"]["ghcr.io"]
    assert login["username"] == "x-access-token"
    scoped = gh.state.tokens[login["password"]]  # an installation token, limited to the repo
    assert scoped.repositories == [row.name]
    assert scoped.permissions == {"packages": "read"}
    account = w.k8s.find("ServiceAccount", "default", env.namespace)
    assert account["imagePullSecrets"] == [{"name": "ghcr-pull"}]
    assert account["automountServiceAccountToken"] is False  # the template's object, plus that
    now = datetime.now(UTC)
    assert row.pull_secret_expires_at is not None
    assert timedelta(minutes=50) < row.pull_secret_expires_at - now <= timedelta(hours=1)
    assert row.deploy_token_expires_at is not None
    assert timedelta(hours=71) < row.deploy_token_expires_at - now <= timedelta(hours=72)


async def test_credentials_are_renewed_until_the_grace_period_ends(world: World) -> None:
    w = world
    await w.create()
    await w.run_job()
    name = (await w.repo_row()).name
    first = await kubeconfig_token(w, name)
    now = datetime.now(UTC)

    # Nothing is due yet.
    await w.repo_part.renew_job(w.orch)
    assert len(w.k8s.tokens) == 1

    # Less than 24 h left on the deploy token, minutes on the pull Secret: both renewed.
    await set_repo(
        w,
        deploy_token_expires_at=now + timedelta(hours=2),
        pull_secret_expires_at=now + timedelta(minutes=10),
    )
    await w.repo_part.renew_job(w.orch)
    assert len(w.k8s.tokens) == 2
    assert await kubeconfig_token(w, name) != first
    row = await w.repo_row()
    assert row.deploy_token_expires_at is not None
    assert row.deploy_token_expires_at - now > timedelta(hours=70)
    assert row.pull_secret_expires_at is not None
    assert row.pull_secret_expires_at - now > timedelta(minutes=50)
    assert "team_repository.renewed" in await audit_actions(w.auth, w.team_id)

    # The event ends in 10 hours: the token reaches the end plus 24 h of grace, no further, and
    # isn't re-issued again and again after that.
    await move_event(w, now + timedelta(hours=10))
    await set_repo(w, deploy_token_expires_at=now + timedelta(hours=1))
    await w.repo_part.renew_job(w.orch)
    assert len(w.k8s.tokens) == 3
    seconds = w.k8s.tokens[-1][2]
    assert 33.9 * 3600 < seconds <= 34 * 3600
    await w.repo_part.renew_job(w.orch)
    assert len(w.k8s.tokens) == 3

    # Past the grace period: nothing is renewed any more.
    await move_event(w, now - timedelta(hours=25))
    await set_repo(w, deploy_token_expires_at=now + timedelta(minutes=30))
    await w.repo_part.renew_job(w.orch)
    assert len(w.k8s.tokens) == 3


async def test_withdraw_reapprove_create_wires_the_new_namespace(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    row = await w.repo_row()
    first = await kubeconfig_token(w, row.name)

    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'withdrawn', withdrawn_at = now() WHERE id = :t"),
            {"t": uuid.UUID(w.team_id)},
        )
        await db.commit()
    await w.run_job()  # every part torn down; the environment row goes
    async with (await _db(w.auth)).session() as db:
        left = await db.scalar(
            select(TeamEnvironment.id).where(TeamEnvironment.team_id == uuid.UUID(w.team_id))
        )
    assert left is None
    forgotten = await w.repo_row()
    assert forgotten.wired_at is None
    assert forgotten.deploy_token_expires_at is None
    assert forgotten.github_id == row.github_id  # the repository itself stays

    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'approved', withdrawn_at = NULL WHERE id = :t"),
            {"t": uuid.UUID(w.team_id)},
        )
        await db.commit()
        await w.orch.ensure_environment(db, uuid.UUID(w.team_id))
        await db.commit()
    await w.run_job()
    assert (await w.env()).state == "awaiting_repo"
    view = await w.overview()
    assert view["stage"] == "can_create"
    assert (await w.create(view["suggested_name"])).status_code == 200
    await w.run_job()
    env = await w.env()
    assert env.state == "ready"
    assert env.repo_url == row.html_url  # recorded again, on the new environment
    assert await kubeconfig_token(w, row.name) != first  # the new namespace's credential
    assert [t[0] for t in w.k8s.tokens] == [env.namespace, env.namespace]
    assert w.k8s.find("Secret", "ghcr-pull", env.namespace) is not None
    assert {i.invitee for i in gh.state.invitations.values()} >= {"lena-leads", "maya-makes"}


async def test_a_gone_account_is_recorded_once_and_shown(world: World) -> None:
    w, gh = world, world.gh
    gh.state.delete_user("maya-makes")  # Maya deleted her GitHub account after verifying it
    await w.create()
    await w.run_job()
    maya = w.members(await w.overview())["Maya"]
    assert maya["status"] == "account_gone"
    assert "no longer exists" in maya["error"]
    assert maya["can_resend"] is False
    from pathcreators.team_repos.sync import teams_to_sync

    assert await teams_to_sync(await _db(w.auth)) == []  # the sync stops asking GitHub
    url = f"{w.base}/members/{maya['user_id']}/resend"
    problem(await send(await w.as_(LEADER), "POST", url), 409, "account_gone")


async def test_a_refused_removal_is_retried_with_backoff(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    row = await w.repo_row()
    leader = await w.as_(LEADER)
    maya_id = w.members(await w.overview())["Maya"]["user_id"]
    await send(leader, "DELETE", f"/api/teams/{w.team_id}/members/{maya_id}")
    await outbox.drain(await _db(w.auth))

    gh.fail_next("forbidden", path_prefix=f"/repos/{row.full_name}/collaborators/", method="DELETE")
    await w.repo_part.sync_job(w.orch)
    async with (await _db(w.auth)).session() as db:
        failed = (
            await db.scalars(
                select(TeamRepoCollaborator).where(TeamRepoCollaborator.status != "pending")
            )
        ).one()
    assert failed.status == "removal_failed"
    assert failed.attempts == 1
    assert failed.retry_at is not None
    assert failed.retry_at > datetime.now(UTC) + timedelta(minutes=14)
    from pathcreators.team_repos.sync import teams_to_sync

    assert await teams_to_sync(await _db(w.auth)) == []  # waiting for its next try
    async with (await _db(w.auth)).session() as db:
        await db.execute(text("UPDATE team_repo_collaborators SET retry_at = now()"))
        await db.commit()
    await w.repo_part.sync_job(w.orch)
    assert "maya-makes" not in gh.state.get_repo(gh.org, row.name).collaborators
    assert "team_repository.removal_failed" in await audit_actions(w.auth, w.team_id)


async def test_a_public_copy_of_the_template_is_not_adopted(world: World) -> None:
    w, gh = world, world.gh
    name = (await w.overview())["suggested_name"]
    public = gh.state.add_repo(gh.org, name, private=False)
    public.template_full_name = f"{gh.org}/{TEMPLATE}"
    await w.create(name)
    await w.run_job()
    assert (await w.env()).state == "failed"
    assert "public repository" in (await w.overview())["error"]


async def test_an_orphan_from_an_earlier_attempt_is_reported(world: World) -> None:
    w, gh = world, world.gh
    await w.create("first-name")
    # An earlier attempt made "first-name" on GitHub but never recorded it; the leader then
    # chose another name.
    orphan = gh.state.add_repo(gh.org, "first-name", private=True)
    orphan.template_full_name = f"{gh.org}/{TEMPLATE}"
    await set_repo(w, name="second-name", last_attempted_name="first-name")
    await w.run_job()
    assert (await w.env()).state == "ready"
    assert (await w.repo_row()).full_name == f"{gh.org}/second-name"
    assert (await w.overview(SAM))["orphaned_repository"] == f"{gh.org}/first-name"
    assert (await w.overview(LEADER))["orphaned_repository"] is None  # managers tidy up
    assert "team_repository.orphan_found" in await audit_actions(w.auth, w.team_id)


async def test_oversized_webhooks_are_refused_without_reading_them(world: World) -> None:
    big = b"x" * (1_000_001)
    declared = await world.auth.client.post("/api/github/webhook", content=big)
    assert declared.status_code == 413

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(20):
            yield b"y" * 100_000

    streamed = await world.auth.client.post("/api/github/webhook", content=chunks())
    assert streamed.status_code == 413
