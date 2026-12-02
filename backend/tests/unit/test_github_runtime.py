"""Picking the GitHub client from settings, the in-memory stand-ins, and username syntax."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from pathcreators.integrations.github import (
    GitHubAppClient,
    GitHubConfigError,
    GitHubSettings,
    GitHubUnavailableError,
    InMemoryGitHubClient,
    RateLimitError,
    UnconfiguredGitHubClient,
    build_github_client,
    clean_username,
    fake_user_id,
    install_github_client,
    is_valid_login,
)
from pathcreators.settings import Environment, Settings
from tests.fakes.github.testing import generate_app_key

KEY, _ = generate_app_key()


def settings(**kw: Any) -> GitHubSettings:
    # No secrets folder, so a developer's own .secrets/ never leaks in.
    return GitHubSettings(_secrets_dir=[], **kw)


def app_settings(**kw: Any) -> GitHubSettings:
    return settings(
        github_app_id="12345",
        github_app_private_key=SecretStr(KEY),
        github_org="faithtech-builds",
        **kw,
    )


@pytest.mark.parametrize("env", [Environment.LOCAL, Environment.TEST])
def test_without_credentials_local_work_uses_the_in_memory_fake(env: Environment) -> None:
    client = build_github_client(settings(github_fake_users="maya-builds, octo-pcdemo-x9"), env)
    assert isinstance(client, InMemoryGitHubClient)
    assert client.mode == "fake"


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
def test_without_credentials_a_server_says_github_is_not_set_up(env: Environment) -> None:
    client = build_github_client(settings(), env)
    assert isinstance(client, UnconfiguredGitHubClient)


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
def test_fake_mode_is_refused_on_a_server(env: Environment) -> None:
    with pytest.raises(GitHubConfigError, match="made-up usernames"):
        build_github_client(settings(github_mode="fake"), env)


def test_with_credentials_the_app_client_is_used_everywhere() -> None:
    for env in Environment:
        client = build_github_client(app_settings(github_api_url="https://ghe.example/api/v3"), env)
        assert isinstance(client, GitHubAppClient)
        assert client.org == "faithtech-builds"
        assert client.api_url == "https://ghe.example/api/v3"


def test_plain_http_is_for_local_fakes_only() -> None:
    local = build_github_client(
        app_settings(github_api_url="http://127.0.0.1:1/api/v3"), Environment.LOCAL
    )
    assert isinstance(local, GitHubAppClient)
    for env in (Environment.STAGING, Environment.PRODUCTION):
        with pytest.raises(GitHubConfigError, match="https"):
            build_github_client(app_settings(github_api_url="http://127.0.0.1:1/api/v3"), env)


def test_fake_mode_wins_over_credentials_locally() -> None:
    client = build_github_client(app_settings(github_mode="fake"), Environment.LOCAL)
    assert isinstance(client, InMemoryGitHubClient)


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"github_mode": "app"}, "needs the secret files"),
        ({"github_app_id": "12345", "github_app_private_key": SecretStr(KEY)}, "GITHUB_ORG"),
        (
            {
                "github_app_id": "PathCreators",
                "github_app_private_key": SecretStr(KEY),
                "github_org": "x",
            },
            "numeric id",
        ),
        (
            {
                "github_app_id": "12345",
                "github_app_private_key": SecretStr("not a key"),
                "github_org": "x",
            },
            "isn't a PEM private key",
        ),
    ],
)
def test_incomplete_app_settings_are_refused(kw: dict[str, Any], message: str) -> None:
    with pytest.raises(GitHubConfigError, match=message) as info:
        build_github_client(settings(**kw), Environment.PRODUCTION)
    assert "not a key" not in str(info.value)


def test_credentials_are_read_from_secret_files(tmp_path: Path) -> None:
    (tmp_path / "github_app_id").write_text("12345\n")
    (tmp_path / "github_app_private_key").write_text(KEY)
    loaded = GitHubSettings(_secrets_dir=tmp_path)
    assert loaded.has_app_credentials
    assert "PRIVATE" not in repr(loaded)


def test_the_app_keeps_one_client_and_a_test_can_bring_its_own() -> None:
    app = FastAPI()
    app.state.settings = Settings(environment=Environment.TEST)
    first = install_github_client(app)
    assert install_github_client(app) is first
    mine = InMemoryGitHubClient()
    other = FastAPI()
    other.state.github = mine
    assert install_github_client(other) is mine


async def test_in_memory_fake_knows_its_people_and_their_renames() -> None:
    client = InMemoryGitHubClient(["Maya-Builds"])
    maya = await client.get_user("maya-builds")
    assert maya is not None
    assert maya.login == "Maya-Builds"
    assert maya.id == fake_user_id("maya-builds")  # the same in every process
    assert await client.get_user("nobody") is None
    assert await client.get_user("../x") is None
    client.rename_user("Maya-Builds", "maya-makes")
    assert await client.get_user("maya-builds") is None
    renamed = await client.get_user_by_id(maya.id)
    assert renamed is not None
    assert renamed.login == "maya-makes"
    client.delete_user("maya-makes")
    assert await client.get_user_by_id(maya.id) is None
    with pytest.raises(ValueError, match="can't be a GitHub username"):
        client.add_user("not valid")
    with pytest.raises(KeyError):
        client.rename_user("nobody", "x")


async def test_in_memory_fake_can_simulate_an_outage() -> None:
    client = InMemoryGitHubClient(["maya-builds"])
    client.outage = "rate_limited"
    with pytest.raises(RateLimitError):
        await client.get_user("maya-builds")
    client.outage = "unreachable"
    with pytest.raises(GitHubUnavailableError):
        await client.get_user_by_id(1)


async def test_unconfigured_client_is_always_unavailable() -> None:
    client = UnconfiguredGitHubClient()
    with pytest.raises(GitHubUnavailableError, match="isn't set up"):
        await client.get_user("maya-builds")
    with pytest.raises(GitHubUnavailableError):
        await client.get_user_by_id(1)


@pytest.mark.parametrize(
    ("typed", "username"),
    [
        ("maya-builds", "maya-builds"),
        ("  @Maya-Builds ", "Maya-Builds"),
        ("https://github.com/maya-builds", "maya-builds"),
        ("github.com/maya-builds/", "maya-builds"),
        ("https://www.github.com/maya-builds?tab=repositories", "maya-builds"),
        ("", ""),
    ],
)
def test_clean_username_accepts_the_shapes_people_paste(typed: str, username: str) -> None:
    assert clean_username(typed) == username


@pytest.mark.parametrize(
    ("login", "valid"),
    [
        ("a", True),
        ("maya-builds", True),
        ("M4ya", True),
        ("x" * 39, True),
        ("x" * 40, False),
        ("-maya", False),
        ("maya builds", False),
        ("maya_builds", False),
        ("maya.builds", False),
        ("../users", False),
        ("", False),
        ("mäya", False),
    ],
)
def test_username_syntax(login: str, valid: bool) -> None:
    assert is_valid_login(login) is valid
