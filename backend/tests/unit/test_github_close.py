"""``GitHubAppClient`` after the event (E13.S2, D-10, ADR-004): archive, un-archive, transfer to
a person and find a repository by id, against the fake GitHub over HTTP with real git
repositories behind it. Also the in-memory and "not set up" clients. Never the real GitHub."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from pathcreators.integrations.github import (
    GitHubAppClient,
    GitHubUnavailableError,
    InMemoryGitHubClient,
    PermissionMissingError,
    RepoTransferRefusedError,
    UnconfiguredGitHubClient,
)
from tests.fakes.github import FakeGitHub, Limits, running_fake_github
from tests.unit.test_github_repos import TEMPLATE, TEMPLATE_DIR, authed, git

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


def client_for(gh: FakeGitHub) -> GitHubAppClient:
    client = GitHubAppClient(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url=gh.api_url,
        mutation_interval=0,
    )
    _OPEN.append(client)
    return client


async def team_repo(gh: FakeGitHub, client: GitHubAppClient, name: str = "bn1-lumen") -> int:
    repo = await client.create_repo_from_template(name, template=TEMPLATE)
    await client.wait_until_populated(name, max_wait=5)
    return repo.id


async def test_archive_makes_the_repository_read_only_and_unarchive_undoes_it(
    gh: FakeGitHub, tmp_path: Path
) -> None:
    client = client_for(gh)
    repo_id = await team_repo(gh, client)
    maya = gh.add_user("maya-makes")
    gh.state.get_repo(gh.org, "bn1-lumen").collaborators["maya-makes"] = "push"

    archived = await client.set_archived("bn1-lumen", True)
    assert archived.archived is True
    found = await client.get_repo_by_id(repo_id)
    assert found is not None
    assert found.archived
    assert found.owner == gh.org

    # A collaborator can still clone, but not push.
    url = authed(f"{gh.root_url}/{gh.org}/bn1-lumen.git", "maya-makes", maya.token)
    dest = tmp_path / "clone"
    git("clone", "--quiet", url, str(dest))
    git(
        "-c",
        "user.name=M",
        "-c",
        "user.email=m@example.org",
        "commit",
        "--allow-empty",
        "-qm",
        "late",
        cwd=dest,
    )
    pushed = git("push", "--quiet", "origin", "HEAD", cwd=dest, check=False)
    assert pushed.returncode != 0
    assert "403" in pushed.stderr

    back = await client.set_archived("bn1-lumen", False)
    assert back.archived is False
    assert git("push", "--quiet", "origin", "HEAD", cwd=dest, check=False).returncode == 0


async def test_transfer_moves_the_repository_with_its_write_collaborators(gh: FakeGitHub) -> None:
    client = client_for(gh)
    repo_id = await team_repo(gh, client)
    gh.add_user("lena-leads")
    gh.add_user("maya-makes")
    gh.add_user("rita-reads")
    fake = gh.state.get_repo(gh.org, "bn1-lumen")
    fake.collaborators.update({"lena-leads": "push", "maya-makes": "push", "rita-reads": "pull"})

    answer = await client.transfer_repo("bn1-lumen", "lena-leads")
    assert answer.owner == gh.org  # GitHub answers with the original owner
    assert await client.get_repo_by_id(repo_id) is None  # out of the App's reach now
    assert await client.get_repo("bn1-lumen") is None
    moved = gh.state.get_repo("lena-leads", "bn1-lumen")
    assert moved.id == repo_id
    assert moved.collaborators == {"maya-makes": "push"}  # read-only and the owner drop out


async def test_transfer_that_waits_for_the_new_owner(gh: FakeGitHub) -> None:
    gh.state.limits = Limits(transfer_needs_acceptance=True)
    client = client_for(gh)
    repo_id = await team_repo(gh, client)
    gh.add_user("lena-leads")
    await client.transfer_repo("bn1-lumen", "lena-leads")
    still = await client.get_repo_by_id(repo_id)
    assert still is not None
    assert still.owner == gh.org
    with gh.control() as c:
        assert c.post(f"/_fake/transfers/{repo_id}/accept").status_code == 204
    assert await client.get_repo_by_id(repo_id) is None


async def test_transfer_refused_when_the_name_is_taken(gh: FakeGitHub) -> None:
    client = client_for(gh)
    await team_repo(gh, client)
    gh.state.add_org("lenaorg-pcdemo-x9")  # not a person
    with pytest.raises(RepoTransferRefusedError):
        await client.transfer_repo("bn1-lumen", "lenaorg-pcdemo-x9")
    # Lena already has a repository with that name.
    gh.add_user("lena-leads")
    other = await team_repo(gh, client, "bn1-lumen-old")
    gh.state.request_transfer(gh.state.repo_by_id(other), "lena-leads")
    gh.state.get_repo("lena-leads", "bn1-lumen-old").name = "bn1-lumen"
    gh.state.repos["lena-leads/bn1-lumen"] = gh.state.repos.pop("lena-leads/bn1-lumen-old")
    with pytest.raises(RepoTransferRefusedError, match="already has a repository"):
        await client.transfer_repo("bn1-lumen", "lena-leads")
    assert gh.state.get_repo(gh.org, "bn1-lumen")  # still in the org


async def test_transfer_needs_the_administration_permission(tmp_path: Path) -> None:
    from tests.fakes.github.testing import APP_PERMISSIONS

    permissions = {**APP_PERMISSIONS, "administration": "read"}
    with running_fake_github(tmp_path, template_dir=TEMPLATE_DIR, permissions=permissions) as gh:
        gh.state.add_repo(gh.org, "bn1-lumen")
        gh.add_user("lena-leads")
        client = client_for(gh)
        with pytest.raises(PermissionMissingError):
            await client.transfer_repo("bn1-lumen", "lena-leads")
        with pytest.raises(PermissionMissingError):
            await client.set_archived("bn1-lumen", True)


async def test_in_memory_client_archives_and_transfers() -> None:
    client = InMemoryGitHubClient(["lena-leads"])
    repo = await client.create_repo_from_template("bn1-lumen", template=TEMPLATE)
    assert (await client.set_archived("bn1-lumen", True)).archived
    found = await client.get_repo_by_id(repo.id)
    assert found is not None
    assert found.archived
    client.transfers_need_acceptance = True
    await client.transfer_repo("bn1-lumen", "lena-leads")
    assert await client.get_repo_by_id(repo.id) is not None
    client.accept_transfer(repo.id)
    assert await client.get_repo_by_id(repo.id) is None
    assert client.transferred[repo.id].ref.owner == "lena-leads"
    await client.create_repo_from_template("bn1-other", template=TEMPLATE)
    with pytest.raises(RepoTransferRefusedError):
        await client.transfer_repo("bn1-other", "nobody-here")


async def test_unconfigured_client_is_unavailable() -> None:
    client = UnconfiguredGitHubClient()
    with pytest.raises(GitHubUnavailableError):
        await client.get_repo_by_id(1)
    with pytest.raises(GitHubUnavailableError):
        await client.set_archived("x", True)
    with pytest.raises(GitHubUnavailableError):
        await client.transfer_repo("x", "lena-leads")


async def test_find_a_repository_at_its_new_owner(gh: FakeGitHub) -> None:
    client = client_for(gh)
    await team_repo(gh, client)
    gh.add_user("lena-leads")
    found = await client.get_repo_at(gh.org, "bn1-lumen")
    assert found is not None
    assert found.owner == gh.org
    await client.transfer_repo("bn1-lumen", "lena-leads")
    # A private repository outside the org is invisible to the App: None, not an error.
    assert await client.get_repo_at("lena-leads", "bn1-lumen") is None
    memory = InMemoryGitHubClient(["lena-leads"])
    repo = await memory.create_repo_from_template("bn1-lumen", template=TEMPLATE)
    await memory.transfer_repo("bn1-lumen", "lena-leads")
    moved = await memory.get_repo_at("lena-leads", "bn1-lumen")
    assert moved is not None
    assert moved.id == repo.id
