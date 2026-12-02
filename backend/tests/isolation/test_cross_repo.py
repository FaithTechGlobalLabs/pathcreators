"""Cross-repo isolation (NFR-02, GIT-04): team A's builders can't reach team B's repository.

Two teams of one event on the fake GitHub (real git over smart HTTP, its permission checks,
the real GitHub App client, the real repository reconciler and webhooks), built the way
E07.S2's tests build one (``tests/db/test_team_repository.py``):

* A, Lamplight: Lena leads, Maya takes part, Daniel builds (Lena and Maya gave GitHub names);
* B, Orbit: Grace leads, Omar takes part (both gave GitHub names).

Both leaders create their repositories and their members accept GitHub's invitations. Then A's
people try B's repository with their own GitHub credentials (clone, push, REST), and the
credentials PathCreators wrote into each repository and namespace are checked to name only
their own team.
"""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from sqlalchemy import select

from pathcreators import outbox
from pathcreators.deployments.oidc import set_verifier
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import TeamRepository
from tests.db._auth_support import AuthHarness
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    DANIEL,
    LEADER,
    MAYA,
    auth,
    people,
)
from tests.db.test_team_repository import (  # noqa: F401 - pytest fixtures
    World,
    _no_local_orchestrator,
    accept_invitation,
    clone_url,
    fake_github,
    gh,
    git,
    make_world,
    quiet_outbox,
    world,
)
from tests.db.test_teams_api import People, _db, accept, invite, ok, register, send
from tests.fakes.actions import FakeActionsOidc, RunClaims

__all__ = ["auth", "people"]

GRACE = "grace@example.org"
OMAR = "omar@example.org"
B_LOGINS = {GRACE: "grace-pcdemo-x9", OMAR: "omar-pcdemo-x9"}
A_LOGINS = {LEADER: "lena-leads", MAYA: "maya-makes"}
SAM = "sam.manager@example.org"


@dataclass
class Two:
    a: World
    b: World
    a_repo: TeamRepository
    b_repo: TeamRepository


async def _verify(w: World, email: str, login: str) -> None:
    saved = await ok(
        await w.as_(email), "PATCH", f"/api/intake/teams/{w.team_id}/me", {"github_username": login}
    )
    assert saved["answers"]["github"]["verified"] is True


async def _created(w: World, leader: str) -> TeamRepository:
    suggested = (await ok(await w.as_(leader), "GET", w.base))["suggested_name"]
    created = await send(await w.as_(leader), "POST", w.base, {"name": suggested})
    assert created.status_code == 200, created.text
    await w.run_job()
    assert (await w.env()).state == "ready"
    return await w.repo_row()


@pytest.fixture
async def two(world: World, people: People) -> Two:  # noqa: F811
    """A is E07.S2's world; B joins the same event, is approved and gets its repository."""
    a = world
    for login in B_LOGINS.values():
        a.gh.add_user(login)
    grace = await people(GRACE)
    b_id = (await register(grace, a.event_id, name="Orbit"))["id"]
    b = World(a.auth, people, a.gh, a.github, a.k8s, a.orch, a.repo_part, a.event_id, b_id)
    token = await invite(a.auth, grace, b_id, OMAR)
    assert (await accept(await people(OMAR), token)).status_code == 200
    for email, login in B_LOGINS.items():
        await _verify(b, email, login)
    sam = await people(SAM)  # made a manager of the event by make_world
    await ok(sam, "POST", f"/api/teams/{b_id}/approve", {})
    await outbox.drain(await _db(a.auth))
    await b.run_job()
    assert (await b.env()).state == "awaiting_repo"

    a_repo = await _created(a, LEADER)
    b_repo = await _created(b, GRACE)
    for login in (*A_LOGINS.values(), *B_LOGINS.values()):
        accept_invitation(a.gh, login)
    return Two(a, b, a_repo, b_repo)


def _collaborators(w: World, repo: TeamRepository) -> set[str]:
    return set(w.gh.state.get_repo(w.gh.org, repo.name).collaborators)


def _token(w: World, login: str) -> str:
    token: str = w.gh.state.get_user(login).token
    return token


async def test_each_repository_has_only_its_own_team(two: Two) -> None:
    hub = two.a.gh
    assert two.a_repo.name != two.b_repo.name
    a_people = _collaborators(two.a, two.a_repo)
    b_people = _collaborators(two.b, two.b_repo)
    assert set(A_LOGINS.values()) <= a_people
    assert set(B_LOGINS.values()) <= b_people
    assert not a_people & set(B_LOGINS.values())
    assert not b_people & set(A_LOGINS.values())
    # Nobody was even invited across teams.
    for invitation in hub.state.invitations.values():
        if invitation.repo == two.b_repo.full_name:
            assert invitation.invitee not in A_LOGINS.values()
        if invitation.repo == two.a_repo.full_name:
            assert invitation.invitee not in B_LOGINS.values()


async def test_team_a_cant_clone_or_push_team_b(two: Two, tmp_path: Path) -> None:
    hub = two.a.gh
    lena = _token(two.a, "lena-leads")
    grace = _token(two.b, "grace-pcdemo-x9")
    # Controls: each leader clones their own repository.
    own = git("clone", "--quiet", clone_url(hub, two.a_repo.full_name or "", "lena-leads", lena),
              str(tmp_path / "a"), check=False)  # fmt: skip
    assert own.returncode == 0, own.stderr
    b_clone = tmp_path / "b"
    b_url = clone_url(hub, two.b_repo.full_name or "", "grace-pcdemo-x9", grace)
    theirs = git("clone", "--quiet", b_url, str(b_clone), check=False)
    assert theirs.returncode == 0, theirs.stderr
    # Lena (and Maya) can't read B's repository...
    for login in A_LOGINS.values():
        url = clone_url(hub, two.b_repo.full_name or "", login, _token(two.a, login))
        assert git("ls-remote", url, check=False).returncode != 0, login
        refused = git("clone", "--quiet", url, str(tmp_path / f"x-{login}"), check=False)
        assert refused.returncode != 0, login
    # ...or push to it, even from a real clone of it.
    git("-C", str(b_clone), "-c", "user.name=Lena", "-c", "user.email=l@example.org",
        "commit", "--allow-empty", "-m", "from team A")  # fmt: skip
    push = git("-C", str(b_clone), "push",
               clone_url(hub, two.b_repo.full_name or "", "lena-leads", lena), "HEAD:main",
               check=False)  # fmt: skip
    assert push.returncode != 0
    assert any(w in push.stderr.lower() for w in ("denied", "not found", "403")), push.stderr
    # B's history is untouched.
    assert all(c.message != "from team A" for c in hub.store.log(hub.org, two.b_repo.name))


async def test_team_a_cant_see_team_b_on_the_github_api(two: Two) -> None:
    hub = two.a.gh
    async with httpx.AsyncClient(base_url=hub.api_url, timeout=10) as c:
        for login, repo, expected in (
            ("lena-leads", two.a_repo, 200),  # control
            ("lena-leads", two.b_repo, 404),
            ("maya-makes", two.b_repo, 404),
            ("grace-pcdemo-x9", two.a_repo, 404),
        ):
            auth = {"Authorization": f"token {_token(two.a, login)}"}
            r = await c.get(f"/repos/{repo.full_name}", headers=auth)
            assert r.status_code == expected, (login, repo.full_name, r.status_code)


async def test_team_a_cant_drive_team_b_repository_through_pathcreators(two: Two) -> None:
    lena = await two.a.as_(LEADER)
    grace_id = two.b.members(await two.b.overview(GRACE))["Grace"]["user_id"]
    for method, path, body in (
        ("GET", two.b.base, None),
        ("POST", two.b.base, {"name": "lamplight-takes-orbit"}),
        ("POST", f"{two.b.base}/members/{grace_id}/resend", None),
    ):
        r = await send(lena, method, path, body)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
    assert (await send(lena, "GET", two.a.base)).status_code == 200  # control


async def test_credentials_written_for_each_team_name_only_that_team(two: Two) -> None:
    """The deploy kubeconfig (a secret of the repository's main-only ``live`` environment,
    F-03) and the image pull secret (namespace) each reach one team: a workflow in A's
    repository holds nothing that opens B's namespace."""
    hub = two.a.gh
    namespaces = {}
    for w, repo in ((two.a, two.a_repo), (two.b, two.b_repo)):
        env = await w.env()
        namespaces[w.team_id] = env.namespace
        with hub.control() as c:
            actions = c.get(
                f"/_fake/repos/{hub.org}/{repo.name}/actions", params={"environment": "live"}
            ).json()
        kubeconfig = yaml.safe_load(actions["secrets"]["PC_KUBECONFIG"])
        assert {ctx["context"]["namespace"] for ctx in kubeconfig["contexts"]} == {env.namespace}
        pull = w.k8s.find("Secret", "ghcr-pull", env.namespace)
        login = json.loads(base64.b64decode(pull["data"][".dockerconfigjson"]))["auths"]["ghcr.io"]
        scoped = hub.state.tokens[login["password"]]
        assert scoped.repositories == [repo.name]
        assert scoped.permissions == {"packages": "read"}
    assert len(set(namespaces.values())) == 2


@pytest.fixture
def oidc(monkeypatch: pytest.MonkeyPatch, gh: Any) -> Any:  # noqa: F811
    fake = FakeActionsOidc().start()
    monkeypatch.setenv("PATHCREATORS_DEPLOYMENTS_OIDC_ISSUER", fake.issuer)
    get_settings.cache_clear()
    set_verifier(None)
    yield fake
    fake.stop()
    set_verifier(None)
    get_settings.cache_clear()


async def test_a_deploy_report_from_team_a_lands_on_team_a_only(
    two: Two,
    oidc: FakeActionsOidc,
    auth: AuthHarness,
) -> None:
    async with (await _db(auth)).session() as db:
        repos = {
            r.team_id: r
            for r in (
                await db.scalars(
                    select(TeamRepository).where(
                        TeamRepository.team_id.in_(
                            [uuid.UUID(two.a.team_id), uuid.UUID(two.b.team_id)]
                        )
                    )
                )
            ).all()
        }
        envs = (await db.scalars(select(TeamEnvironment))).all()
    a_repo = repos[uuid.UUID(two.a.team_id)]
    assert a_repo.github_id is not None
    # A workflow run of A's repository, whatever it names in its claims' readable fields.
    run = RunClaims(
        repository=a_repo.full_name or "",
        repository_id=a_repo.github_id,
        sha="a" * 40,
        run_id=int(datetime.now(UTC).timestamp()),
    )
    r = await auth.client.post(
        "/api/deployments/report",
        json={"status": "started"},
        headers={"Authorization": f"Bearer {oidc.sign(run, 'pathcreators-deploy')}"},
    )
    assert r.status_code == 202, r.text
    a_page = await ok(await two.a.as_(LEADER), "GET", f"/api/deployments/teams/{two.a.team_id}")
    b_page = await ok(await two.b.as_(GRACE), "GET", f"/api/deployments/teams/{two.b.team_id}")
    assert len(a_page["recent"]) == 1
    assert b_page["recent"] == []
    assert len(envs) >= 2
