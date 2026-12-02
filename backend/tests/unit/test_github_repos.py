"""``GitHubAppClient``'s repository methods (E07.S2, ADR-004 flow steps 2 to 7) against the fake
GitHub over HTTP, with real git repositories behind it: create from the template, the
asynchronous copy, Actions secrets and variables, invitations across pages, limits and access.
Never the real GitHub."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from pathcreators.integrations.github import (
    CollaboratorLimitError,
    GitHubAppClient,
    GitHubError,
    GitHubUnavailableError,
    InMemoryGitHubClient,
    PermissionMissingError,
    RepoNameTakenError,
    UnconfiguredGitHubClient,
)
from tests.fakes.github import FakeGitHub, Limits, running_fake_github
from tests.fakes.github.testing import APP_PERMISSIONS

TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "templates" / "team-repo"
TEMPLATE = "pathcreators-template"
_OPEN: list[GitHubAppClient] = []


@pytest.fixture(autouse=True)
async def _close_clients() -> AsyncIterator[None]:
    yield
    while _OPEN:
        await _OPEN.pop().aclose()


@pytest.fixture
def gh(tmp_path: Path) -> Iterator[FakeGitHub]:
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR) as fake:
        yield fake


def client_for(gh: FakeGitHub, **kw: Any) -> GitHubAppClient:
    kw.setdefault("mutation_interval", 0)
    client = GitHubAppClient(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url=gh.api_url,
        **kw,
    )
    _OPEN.append(client)
    return client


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


def authed(url: str, user: str, token: str) -> str:
    scheme, rest = url.split("://", 1)
    return f"{scheme}://{user}:{token}@{rest}"


def control(gh: FakeGitHub, method: str, path: str) -> httpx.Response:
    with gh.control() as c:
        return c.request(method, path)


def accept(gh: FakeGitHub, login: str, invitation_id: int) -> httpx.Response:
    token = gh.state.get_user(login).token
    with httpx.Client(base_url=gh.api_url, timeout=10) as c:
        return c.patch(
            f"/user/repository_invitations/{invitation_id}",
            headers={"Authorization": f"token {token}"},
        )


async def test_create_from_template_gives_a_clonable_private_repo(
    gh: FakeGitHub, tmp_path: Path
) -> None:
    client = client_for(gh)
    repo = await client.create_repo_from_template("bn1-lumen", template=TEMPLATE)
    assert repo.created
    assert repo.private
    assert repo.full_name == f"{gh.org}/bn1-lumen"
    assert repo.template_full_name == f"{gh.org}/{TEMPLATE}"
    head = await client.wait_until_populated("bn1-lumen")

    token = next(iter(gh.state.tokens))
    dest = tmp_path / "clone"
    git("clone", "--quiet", authed(repo.clone_url, "x-access-token", token), str(dest))
    for name in ("README.md", "Dockerfile", "app/main.py", ".github/workflows/deploy.yml"):
        assert (dest / name).is_file(), name
    log = git("log", "--format=%H %s", cwd=dest).stdout.strip().splitlines()
    assert log == [f"{head} Initial commit"]  # the template's files, a fresh history

    again = await client.create_repo_from_template("bn1-lumen", template=TEMPLATE)
    assert not again.created  # a retried job gets the same repository back
    assert again.id == repo.id
    assert await client.get_repo("bn1-lumen") == again
    assert await client.get_repo("no-such-repo") is None


async def test_a_name_taken_by_another_repo_is_refused(gh: FakeGitHub) -> None:
    gh.state.add_repo(gh.org, "website", private=False)
    with pytest.raises(RepoNameTakenError):
        await client_for(gh).create_repo_from_template("website", template=TEMPLATE)


async def test_the_template_copy_arrives_asynchronously(tmp_path: Path) -> None:
    limits = Limits(template_copy_delay=0.6)
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, limits=limits) as gh:
        client = client_for(gh)
        await client.create_repo_from_template("slow", template=TEMPLATE)
        t0 = time.monotonic()
        assert len(await client.wait_until_populated("slow", interval=0.1)) == 40
        assert time.monotonic() - t0 >= 0.4


async def test_waiting_gives_up_when_the_copy_never_arrives(tmp_path: Path) -> None:
    limits = Limits(template_copy_delay=30)
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, limits=limits) as gh:
        client = client_for(gh)
        await client.create_repo_from_template("stuck", template=TEMPLATE)
        with pytest.raises(GitHubUnavailableError, match="still empty"):
            await client.wait_until_populated("stuck", max_wait=0.3, interval=0.1)


async def test_secrets_and_variables_reach_the_workflow(gh: FakeGitHub) -> None:
    client = client_for(gh)
    await client.create_repo_from_template("wired", template=TEMPLATE)
    await client.set_actions_secret("wired", "PC_KUBECONFIG", "first")
    await client.set_actions_secret("wired", "PC_KUBECONFIG", "second")  # update
    await client.set_actions_variable("wired", "PC_IMAGE", "ghcr.io/x/wired")
    await client.set_actions_variable("wired", "PC_IMAGE", "ghcr.io/x/wired-2")  # update
    seen = control(gh, "GET", f"/_fake/repos/{gh.org}/wired/actions").json()
    assert seen["secrets"] == {"PC_KUBECONFIG": "second"}
    assert seen["variables"] == {"PC_IMAGE": "ghcr.io/x/wired-2"}


async def test_an_environment_secret_reaches_only_runs_on_its_branch(gh: FakeGitHub) -> None:
    """F-03: PC_KUBECONFIG lives in a main-only environment, and the repository-wide copy goes."""
    client = client_for(gh)
    await client.create_repo_from_template("envs", template=TEMPLATE)
    await client.set_actions_secret("envs", "PC_KUBECONFIG", "old-repo-wide")
    # Someone added another branch rule by hand: ensure_environment takes it back to main only.
    await client.ensure_environment("envs", "live", branch="main")
    env = gh.state.get_repo(gh.org, "envs").environments["live"]
    env.branch_policies[999] = ("*", "branch")
    await client.ensure_environment("envs", "live", branch="main")
    await client.ensure_environment("envs", "live", branch="main")  # idempotent
    assert list(env.branch_policies.values()) == [("main", "branch")]
    assert env.custom_branch_policies
    await client.set_environment_secret("envs", "live", "PC_KUBECONFIG", "first")
    await client.set_environment_secret("envs", "live", "PC_KUBECONFIG", "second")
    await client.delete_actions_secret("envs", "PC_KUBECONFIG")
    await client.delete_actions_secret("envs", "PC_KUBECONFIG")  # already gone: fine

    path = f"/_fake/repos/{gh.org}/envs/actions"
    with gh.control() as c:
        main = c.get(path, params={"environment": "live", "ref": "refs/heads/main"}).json()
        other = c.get(path, params={"environment": "live", "ref": "refs/heads/exfiltrate"})
        outside = c.get(path).json()
    assert main["secrets"] == {"PC_KUBECONFIG": "second"}
    assert other.status_code == 409  # GitHub refuses the job
    assert outside["secrets"] == {}  # a job outside the environment gets nothing


async def test_environments_need_their_own_permission(tmp_path: Path) -> None:
    perms = {k: v for k, v in APP_PERMISSIONS.items() if k != "environments"}
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, permissions=perms) as fake:
        client = client_for(fake)
        await client.create_repo_from_template("envs", template=TEMPLATE)
        await client.ensure_environment("envs", "live", branch="main")  # Administration
        with pytest.raises(PermissionMissingError):
            await client.set_environment_secret("envs", "live", "PC_KUBECONFIG", "x")


async def test_a_free_org_has_no_environments_on_private_repos(tmp_path: Path) -> None:
    """ADR-004's org is on GitHub Free: a private repository's environment calls are refused.
    The client doesn't guess why from the text (R-08): it is a GitHub error with the status, and
    PATHCREATORS_GITHUB_ENVIRONMENTS decides what the worker does. A public repository still
    gets environments."""
    limits = Limits(environments_on_private_repos=False)
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, limits=limits) as fake:
        client = client_for(fake)
        await client.create_repo_from_template("free", template=TEMPLATE, private=True)
        with pytest.raises(GitHubError) as refused:
            await client.ensure_environment("free", "live", branch="main")
        assert refused.value.status == 403
        with pytest.raises(GitHubError):
            await client.set_environment_secret("free", "live", "PC_KUBECONFIG", "x")
        await client.create_repo_from_template("open", template=TEMPLATE, private=False)
        await client.ensure_environment("open", "live", branch="main")
        # A job naming a missing environment still runs with the repository's secrets.
        await client.set_actions_secret("free", "PC_KUBECONFIG", "repo-wide")
        with fake.control() as c:
            seen = c.get(
                f"/_fake/repos/{fake.org}/free/actions", params={"environment": "live"}
            ).json()
        assert seen["secrets"] == {"PC_KUBECONFIG": "repo-wide"}
    perms = {k: v for k, v in APP_PERMISSIONS.items() if k != "administration"}
    with running_fake_github(tmp_path / "p", template_dir=TEMPLATE_DIR, permissions=perms) as fake:
        fake.state.add_repo(fake.org, "noperm", private=True)
        with pytest.raises(PermissionMissingError):
            await client_for(fake).ensure_environment("noperm", "live", branch="main")


async def test_direct_collaborators_are_listed(gh: FakeGitHub) -> None:
    """F-07: who is on a repository, whoever added them."""
    client = client_for(gh)
    alice = gh.add_user("alice-pcdemo-x9")
    await client.create_repo_from_template("listed", template=TEMPLATE)
    assert await client.list_collaborators("listed") == []
    gh.state.get_repo(gh.org, "listed").collaborators["alice-pcdemo-x9"] = "admin"
    [person] = await client.list_collaborators("listed")
    assert (person.login, person.id) == ("alice-pcdemo-x9", alice.id)


async def test_invite_accept_and_access(gh: FakeGitHub, tmp_path: Path) -> None:
    client = client_for(gh)
    alice, mallory = gh.add_user("alice-pcdemo-x9"), gh.add_user("mallory-pcdemo-x9")
    repo = await client.create_repo_from_template("team-a", template=TEMPLATE)
    await client.wait_until_populated("team-a")

    result = await client.invite_collaborator("team-a", "alice-pcdemo-x9")
    assert result.status == "invited"
    assert result.invitation_id
    again = await client.invite_collaborator("team-a", "alice-pcdemo-x9")
    assert again.invitation_id == result.invitation_id  # still the one open invitation
    assert not await client.is_collaborator("team-a", "alice-pcdemo-x9")
    [inv] = await client.list_invitations("team-a")
    assert (inv.id, inv.invitee_id, inv.expired) == (result.invitation_id, alice.id, False)

    clone = authed(repo.clone_url, "alice-pcdemo-x9", alice.token)
    assert git("clone", "--quiet", clone, str(tmp_path / "x"), check=False).returncode != 0

    assert accept(gh, "alice-pcdemo-x9", result.invitation_id).status_code == 204
    assert await client.is_collaborator("team-a", "alice-pcdemo-x9")
    assert await client.list_invitations("team-a") == []
    assert (
        await client.invite_collaborator("team-a", "alice-pcdemo-x9")
    ).status == "already_collaborator"

    work = tmp_path / "alice-pcdemo-x9"
    git("clone", "--quiet", clone, str(work))
    (work / "NOTES.md").write_text("hello\n")
    git("add", "NOTES.md", cwd=work)
    git("-c", "user.name=A", "-c", "user.email=a@example.invalid", "commit", "-qm", "n", cwd=work)
    git("push", "--quiet", "origin", "HEAD:main", cwd=work)
    outsider = authed(repo.clone_url, "mallory-pcdemo-x9", mallory.token)
    assert git("clone", "--quiet", outsider, str(tmp_path / "m"), check=False).returncode != 0

    await client.remove_collaborator("team-a", "alice-pcdemo-x9")
    await client.remove_collaborator("team-a", "alice-pcdemo-x9")  # already gone: fine
    assert not await client.is_collaborator("team-a", "alice-pcdemo-x9")
    assert git("clone", "--quiet", clone, str(tmp_path / "y"), check=False).returncode != 0


async def test_invitations_are_listed_across_pages_and_cancelled(tmp_path: Path) -> None:
    limits = Limits(invitations_per_repo_per_day=500)
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, limits=limits) as gh:
        client = client_for(gh)
        await client.create_repo_from_template("crowd", template=TEMPLATE)
        names = [f"builder-{n}" for n in range(105)]
        repo = gh.state.get_repo(gh.org, "crowd")
        for name in names:
            gh.add_user(name)
            gh.state.add_collaborator(repo, name, "push", "pathcreators[bot]")
        invitations = await client.list_invitations("crowd")
        assert sorted(i.invitee_login or "" for i in invitations) == sorted(names)  # 2 pages
        await client.cancel_invitation("crowd", invitations[0].id)
        await client.cancel_invitation("crowd", invitations[0].id)  # already gone: fine
        assert len(await client.list_invitations("crowd")) == 104


async def test_expired_invitations_are_reported(gh: FakeGitHub) -> None:
    client = client_for(gh)
    gh.add_user("dave-pcdemo-x9")
    await client.create_repo_from_template("team-c", template=TEMPLATE)
    inv = await client.invite_collaborator("team-c", "dave-pcdemo-x9")
    control(gh, "POST", f"/_fake/invitations/{inv.invitation_id}/expire")
    [found] = await client.list_invitations("team-c")
    assert found.expired


async def test_the_invitation_limit_is_a_typed_error(tmp_path: Path) -> None:
    limits = Limits(invitations_per_repo_per_day=1)
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, limits=limits) as gh:
        client = client_for(gh)
        gh.add_user("u1-pcdemo-x9")
        gh.add_user("u2-pcdemo-x9")
        await client.create_repo_from_template("team-d", template=TEMPLATE)
        await client.invite_collaborator("team-d", "u1-pcdemo-x9")
        with pytest.raises(CollaboratorLimitError, match="50 invitations"):
            await client.invite_collaborator("team-d", "u2-pcdemo-x9")


async def test_a_missing_permission_is_reported(tmp_path: Path) -> None:
    perms = {"contents": "read", "metadata": "read"}
    with (
        running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, permissions=perms) as gh,
        pytest.raises(PermissionMissingError),
    ):
        await client_for(gh).create_repo_from_template("team-g", template=TEMPLATE)


async def test_variables_need_their_own_permission(tmp_path: Path) -> None:
    perms = {"administration": "write", "contents": "read", "metadata": "read"}
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, permissions=perms) as gh:
        client = client_for(gh)
        await client.create_repo_from_template("team-v", template=TEMPLATE)
        with pytest.raises(PermissionMissingError):
            await client.set_actions_variable("team-v", "PC_IMAGE", "x")


async def test_in_memory_client_keeps_repos_and_invitations() -> None:
    client = InMemoryGitHubClient(["maya-builds"], org="faithtech-local")
    repo = await client.create_repo_from_template("bn1-lumen", template=TEMPLATE)
    assert repo.created
    assert (await client.create_repo_from_template("bn1-lumen", template=TEMPLATE)).id == repo.id
    invite = await client.invite_collaborator("bn1-lumen", "maya-builds")
    assert invite.status == "invited"
    assert [i.id for i in await client.list_invitations("bn1-lumen")] == [invite.invitation_id]
    client.accept("bn1-lumen", "maya-builds")
    assert await client.is_collaborator("bn1-lumen", "maya-builds")
    await client.set_actions_variable("bn1-lumen", "pc_image", "x")
    assert client.repos["bn1-lumen"].variables == {"PC_IMAGE": "x"}
    await client.remove_collaborator("bn1-lumen", "maya-builds")
    assert not await client.is_collaborator("bn1-lumen", "maya-builds")


async def test_unconfigured_client_says_github_is_unavailable() -> None:
    with pytest.raises(GitHubUnavailableError):
        await UnconfiguredGitHubClient().create_repo_from_template("x", template=TEMPLATE)


async def test_a_repo_scoped_token_for_pulling_the_teams_package(gh: FakeGitHub) -> None:
    client = client_for(gh)
    await client.create_repo_from_template("pull-me", template=TEMPLATE)
    scoped = await client.repo_token("pull-me", {"packages": "read"})
    issued = gh.state.tokens[scoped.token]
    assert issued.repositories == ["pull-me"]
    assert issued.permissions == {"packages": "read"}
    assert scoped.expires_at > datetime.now(UTC)
    assert scoped.token not in repr(scoped)
    with pytest.raises(GitHubError, match="422"):  # more than the App was granted
        await client.repo_token("pull-me", {"packages": "write"})


async def test_in_memory_client_keeps_environments_and_collaborators() -> None:
    client = InMemoryGitHubClient(["alice-pcdemo-x9"], org="faithtech-local")
    first = await client.create_repo_from_template("mem", template=TEMPLATE)
    again = await client.create_repo_from_template("mem", template=TEMPLATE)
    assert (first.created, again.created) == (True, False)
    assert again.created_at == first.created_at
    with pytest.raises(GitHubError):  # no such environment yet
        await client.set_environment_secret("mem", "live", "PC_KUBECONFIG", "x")
    await client.ensure_environment("mem", "live", branch="main")
    await client.set_environment_secret("mem", "live", "PC_KUBECONFIG", "x")
    await client.set_actions_secret("mem", "PC_KUBECONFIG", "old")
    await client.delete_actions_secret("mem", "PC_KUBECONFIG")
    repo = client.repos["mem"]
    assert repo.environments == {"live": ["main"]}
    assert repo.environment_secrets == {"live": {"PC_KUBECONFIG": "x"}}
    assert repo.secrets == {}
    await client.invite_collaborator("mem", "alice-pcdemo-x9")
    client.accept("mem", "alice-pcdemo-x9")
    assert [u.login for u in await client.list_collaborators("mem")] == ["alice-pcdemo-x9"]
    client.environments_available = False  # a GitHub Free org
    with pytest.raises(GitHubError):
        await client.ensure_environment("mem", "live", branch="main")
