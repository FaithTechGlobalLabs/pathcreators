"""``GitHubAppClient`` (githubkit) against the fake GitHub over HTTP: App auth, token caching,
username lookups, renames, rate limits and outages. Never the real GitHub."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from pathcreators.integrations.github import (
    GitHubAppClient,
    GitHubError,
    GitHubUnavailableError,
    GitHubUser,
    RateLimitError,
)
from pathcreators.integrations.github.client import MutationPacer
from tests.fakes.github import FakeGitHub, Limits, running_fake_github
from tests.fakes.github.testing import generate_app_key

_OPEN: list[GitHubAppClient] = []


class Client(GitHubAppClient):
    """A client the test closes afterwards (it keeps a connection pool for the process)."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        _OPEN.append(self)


@pytest.fixture(autouse=True)
async def _close_clients() -> AsyncIterator[None]:
    yield
    while _OPEN:
        await _OPEN.pop().aclose()


@pytest.fixture
def gh(tmp_path: Path) -> Iterator[FakeGitHub]:
    with running_fake_github(tmp_path) as fake:
        yield fake


def client_for(gh: FakeGitHub, **kw: Any) -> GitHubAppClient:
    return Client(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url=gh.api_url,
        **kw,
    )


async def test_app_jwt_is_traded_for_an_installation_token_once(gh: FakeGitHub) -> None:
    gh.add_user("maya-builds")
    client = client_for(gh)
    assert await client.get_user("maya-builds")
    assert await client.get_user("maya-builds")
    # One installation token, cached by githubkit and reused.
    assert len(gh.state.tokens) == 1
    token = next(iter(gh.state.tokens.values()))
    assert token.installation_id == gh.installation_id


async def test_installation_token_is_renewed_before_it_expires(tmp_path: Path) -> None:
    # githubkit keeps a token until one minute before expires_at, then asks for a new one.
    with running_fake_github(tmp_path, limits=Limits(installation_token_ttl=62)) as gh:
        client = client_for(gh)
        assert await client.get_user("faithtech-admin")
        assert len(gh.state.tokens) == 1
        await asyncio.sleep(2.5)
        assert await client.get_user("faithtech-admin")
        assert len(gh.state.tokens) == 2


async def test_wrong_private_key_is_refused(gh: FakeGitHub) -> None:
    other_key, _ = generate_app_key()
    # A different App id: githubkit caches JWTs per App id for the whole process.
    bad = Client(app_id=str(gh.app_id + 1), private_key=other_key, org=gh.org, api_url=gh.api_url)
    with pytest.raises(GitHubError, match="401") as info:
        await bad.get_user("faithtech-admin")
    # Our problem, not GitHub being down: not reported as "unavailable".
    assert not isinstance(info.value, GitHubUnavailableError)
    assert "BEGIN" not in str(info.value)


async def test_get_user_returns_the_person_and_their_stable_id(gh: FakeGitHub) -> None:
    alice = gh.add_user("Alice-Builder")
    client = client_for(gh)
    found = await client.get_user("alice-builder")
    assert found is not None
    assert found == GitHubUser(login="Alice-Builder", id=alice.id, avatar_url=found.avatar_url)
    assert found.avatar_url
    assert found.avatar_url.startswith(gh.root_url)
    assert await client.get_user("no-such-user-zz") is None
    assert await client.get_user(gh.org) is None  # an organisation isn't a builder
    assert await client.get_user("pathcreators[bot]") is None  # neither is a bot


async def test_impossible_usernames_are_never_sent(gh: FakeGitHub) -> None:
    client = client_for(gh)
    before = sum(len(v) for v in gh.state.request_log.values())
    for name in ("../orgs/faithtech-sandbox", "a b", "", "x" * 40, "-lead"):
        assert await client.get_user(name) is None
    assert sum(len(v) for v in gh.state.request_log.values()) == before


async def test_a_renamed_account_is_found_by_id(gh: FakeGitHub) -> None:
    maya = gh.add_user("maya-builds")
    client = client_for(gh)
    gh.rename_user("maya-builds", "maya-makes")
    assert await client.get_user("maya-builds") is None
    by_id = await client.get_user_by_id(maya.id)
    assert by_id is not None
    assert (by_id.login, by_id.id) == ("maya-makes", maya.id)
    assert await client.get_user_by_id(999_999_999) is None
    org = gh.state.get_org(gh.org)
    assert await client.get_user_by_id(org.id) is None


async def test_short_rate_limit_is_waited_out_and_retried(gh: FakeGitHub) -> None:
    gh.add_user("erin-pcdemo-x9")
    client = client_for(gh, max_rate_limit_wait=5)
    assert await client.get_user("erin-pcdemo-x9")
    gh.fail_next("secondary", path_prefix="/users/", retry_after=1)
    started = time.monotonic()
    assert await client.get_user("erin-pcdemo-x9")
    assert time.monotonic() - started >= 0.9


async def test_long_rate_limit_raises_with_the_wait(gh: FakeGitHub) -> None:
    client = client_for(gh, max_rate_limit_wait=5)
    assert await client.get_user("faithtech-admin")
    gh.fail_next("primary", path_prefix="/users/", retry_after=3600)
    with pytest.raises(RateLimitError) as info:
        await client.get_user("faithtech-admin")
    assert info.value.retry_after > 3000
    assert not info.value.secondary
    assert isinstance(info.value, GitHubUnavailableError)


async def test_exhausted_hourly_budget_raises_rate_limit(tmp_path: Path) -> None:
    with running_fake_github(tmp_path, limits=Limits(requests_per_hour=3)) as gh:
        client = client_for(gh, max_rate_limit_wait=0)

        async def exhaust_budget() -> None:
            for _ in range(5):
                await client.get_user("faithtech-admin")

        with pytest.raises(RateLimitError):
            await exhaust_budget()


async def test_one_server_error_is_retried(gh: FakeGitHub) -> None:
    client = client_for(gh)
    assert await client.get_user("faithtech-admin")
    gh.fail_next("server_error", path_prefix="/users/")
    assert await client.get_user("faithtech-admin")


async def test_persistent_server_errors_mean_unavailable(gh: FakeGitHub) -> None:
    client = client_for(gh)
    assert await client.get_user("faithtech-admin")
    gh.fail_next("server_error", path_prefix="/users/", count=5)
    with pytest.raises(GitHubUnavailableError, match="502"):
        await client.get_user("faithtech-admin")


async def test_unreachable_github_means_unavailable(gh: FakeGitHub) -> None:
    down = Client(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url="http://127.0.0.1:9/api/v3",
        timeout=2,
    )
    with pytest.raises(GitHubUnavailableError, match="couldn't reach GitHub"):
        await down.get_user("faithtech-admin")


async def test_an_org_without_the_app_installed_is_an_error(gh: FakeGitHub) -> None:
    client = Client(
        app_id=str(gh.app_id), private_key=gh.private_key_pem, org="elsewhere", api_url=gh.api_url
    )
    with pytest.raises(GitHubError, match="404"):
        await client.get_user("faithtech-admin")


def test_the_client_never_shows_its_key(gh: FakeGitHub) -> None:
    client = client_for(gh)
    assert "PRIVATE" not in repr(client)
    assert gh.org in repr(client)


async def test_mutations_are_paced_and_reads_are_not() -> None:
    pacer = MutationPacer(mutation_interval=0.2)
    started = time.monotonic()
    for method in ("GET", "GET", "GET"):
        async with pacer.async_acquire(httpx.Request(method, "http://fake/")):
            pass
    assert time.monotonic() - started < 0.15
    started = time.monotonic()
    for _ in range(3):
        async with pacer.async_acquire(httpx.Request("PUT", "http://fake/")):
            pass
    assert time.monotonic() - started >= 0.38
    with pytest.raises(NotImplementedError), pacer.acquire(httpx.Request("GET", "http://fake/")):
        pass


async def test_a_revoked_token_is_dropped_and_the_call_retried_once(gh: FakeGitHub) -> None:
    gh.add_user("maya-builds")
    client = client_for(gh)
    assert await client.get_user("maya-builds")
    gh.state.tokens.clear()  # GitHub forgets the token (revoked, App reinstalled)
    assert await client.get_user("maya-builds")
    assert len(gh.state.tokens) == 1  # a fresh one was asked for


async def test_one_connection_pool_serves_every_request(gh: FakeGitHub) -> None:
    gh.add_user("maya-builds")
    client = client_for(gh)
    for _ in range(3):
        assert await client.get_user("maya-builds")
    pool = client._transport._inner._pool
    assert len(pool.connections) == 1  # kept alive and reused, not one per request


async def test_errors_never_carry_the_username(gh: FakeGitHub) -> None:
    client = client_for(gh)
    assert await client.get_user("faithtech-admin")
    gh.fail_next("server_error", path_prefix="/users/", count=5)
    with pytest.raises(GitHubUnavailableError) as info:
        await client.get_user("secret-person")
    assert "secret-person" not in str(info.value)
    assert "/users/" not in str(info.value)
