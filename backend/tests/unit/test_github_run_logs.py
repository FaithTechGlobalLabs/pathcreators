"""``GitHubAppClient``'s deploy-run methods (E10.S2, GIT-09) against the fake GitHub over HTTP:
a run's jobs and failed steps, the end of a job's log through GitHub's redirect, the Actions
permission, and the in-memory and "not set up" stand-ins. Never the real GitHub."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest

from pathcreators.integrations.github import (
    GitHubAppClient,
    GitHubUnavailableError,
    InMemoryGitHubClient,
    PermissionMissingError,
    UnconfiguredGitHubClient,
    WorkflowJob,
)
from tests.fakes.github import FakeGitHub, running_fake_github
from tests.fakes.github.testing import APP_PERMISSIONS

_OPEN: list[GitHubAppClient] = []


@pytest.fixture(autouse=True)
async def _close_clients() -> AsyncIterator[None]:
    yield
    while _OPEN:
        await _OPEN.pop().aclose()


@pytest.fixture
def gh(tmp_path: Path) -> Iterator[FakeGitHub]:
    with running_fake_github(tmp_path) as fake:
        fake.state.add_repo(fake.org, "bn1-lumen", private=True)
        yield fake


def gh_app_headers(gh: FakeGitHub) -> list[dict[str, str]]:
    """The headers each log download arrived with (the fake records them)."""
    assert gh.app is not None
    headers: list[dict[str, str]] = gh.app.state.log_download_headers  # type: ignore[attr-defined]
    return list(headers)


def client_for(gh: FakeGitHub, **kw: Any) -> GitHubAppClient:
    client = GitHubAppClient(
        app_id=str(gh.app_id), private_key=gh.private_key_pem, org=gh.org, api_url=gh.api_url, **kw
    )
    _OPEN.append(client)
    return client


async def test_a_failed_runs_jobs_and_the_end_of_its_log(gh: FakeGitHub) -> None:
    log = "".join(f"line {i:05d}\n" for i in range(20_000)) + "##[error]exit code 1\n"
    (job,) = gh.add_run(
        "bn1-lumen",
        51,
        attempt=2,
        steps=[("Set up job", "success"), ("Build and deploy", "failure"), ("Report", "success")],
        log=log,
    )
    client = client_for(gh)
    jobs = await client.list_run_jobs("bn1-lumen", 51, 2)
    assert jobs == [
        WorkflowJob(
            id=job.id,
            name="deploy",
            status="completed",
            conclusion="failure",
            failed_steps=("Build and deploy",),
        )
    ]
    tail = await client.job_log_tail("bn1-lumen", job.id, 1000)
    # The download link is on another origin: the App's token never goes there.
    (downloaded,) = gh_app_headers(gh)
    assert downloaded["host"].startswith("localhost:")
    assert "authorization" not in downloaded
    assert len(tail.encode()) <= 1000
    assert tail.endswith("##[error]exit code 1\n")
    assert "line 00000" not in tail


async def test_a_missing_run_or_job_is_empty(gh: FakeGitHub) -> None:
    client = client_for(gh)
    assert await client.list_run_jobs("bn1-lumen", 999, 1) == []
    assert await client.job_log_tail("bn1-lumen", 123456, 100) == ""


async def test_reading_runs_needs_the_actions_permission(tmp_path: Path) -> None:
    perms = {k: v for k, v in APP_PERMISSIONS.items() if k != "actions"}
    with running_fake_github(tmp_path, permissions=perms) as gh:
        gh.state.add_repo(gh.org, "bn1-lumen", private=True)
        gh.add_run("bn1-lumen", 1, log="x")
        with pytest.raises(PermissionMissingError):
            await client_for(gh).list_run_jobs("bn1-lumen", 1, 1)


async def test_in_memory_and_unconfigured_clients() -> None:
    memory = InMemoryGitHubClient(org="faithtech-local")
    await memory.create_repo_from_template("bn1-lumen", template="pathcreators-template")
    job = WorkflowJob(id=7, name="deploy", status="completed", conclusion="failure")
    memory.add_run("bn1-lumen", 3, 1, [(job, "abcdef")])
    assert await memory.list_run_jobs("bn1-lumen", 3, 1) == [job]
    assert await memory.job_log_tail("bn1-lumen", 7, 3) == "def"
    assert await memory.list_run_jobs("other", 3, 1) == []
    with pytest.raises(GitHubUnavailableError):
        await UnconfiguredGitHubClient().list_run_jobs("bn1-lumen", 3, 1)
    with pytest.raises(GitHubUnavailableError):
        await UnconfiguredGitHubClient().job_log_tail("bn1-lumen", 7, 3)
