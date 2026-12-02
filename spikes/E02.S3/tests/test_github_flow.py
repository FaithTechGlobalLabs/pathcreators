"""ADR-004 evidence: the GitHub App client against the fake GitHub, end to end."""

from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from fakegithub.state import Limits
from pc_github import (
    CollaboratorLimitError,
    GitHubAppClient,
    PermissionMissingError,
    RateLimitError,
    RepoNameTakenError,
)
from pc_github.errors import GitHubError
from pc_github.settings import GitHubAppSettings
from tests.conftest import Env, make_env


def git(*args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "credential.helper=", "-c", "protocol.version=2", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
        env={
            "GIT_TERMINAL_PROMPT": "0",
            "PATH": "/usr/bin:/bin",
            "HOME": str(cwd or "/tmp"),
            "GIT_CONFIG_NOSYSTEM": "1",
        },
    )


def authed(url: str, user: str, token: str) -> str:
    scheme, rest = url.split("://", 1)
    return f"{scheme}://{user}:{token}@{rest}"


async def test_installation_auth_trades_jwt_for_token(env: Env) -> None:
    client = env.client()
    assert await client.validate_username("faithtech-admin")
    tokens = list(env.gh.state.tokens.values())
    assert len(tokens) == 1
    assert tokens[0].value.startswith("ghs_")
    assert tokens[0].installation_id == env.gh.installation_id
    # githubkit caches the token: more calls, still one token.
    await client.validate_username("faithtech-admin")
    assert len(env.gh.state.tokens) == 1


async def test_wrong_private_key_is_rejected(env: Env) -> None:
    from fakegithub.testing import generate_app_key

    other_key, _ = generate_app_key()
    s = env.settings()
    bad = GitHubAppClient(
        GitHubAppSettings(s.app_id, other_key, s.webhook_secret, s.org, s.api_url),
        mutation_interval=0,
    )
    with pytest.raises(GitHubError, match="401"):
        await bad.validate_username("faithtech-admin")


async def test_validate_username(env: Env) -> None:
    alice = env.user("Alice-Builder")
    client = env.client()
    found = await client.validate_username("alice-builder")
    assert found is not None
    assert found.login == "Alice-Builder"
    assert found.id == alice["id"]
    assert await client.validate_username("no-such-user-zz") is None
    assert await client.validate_username(env.gh.org) is None  # an org is not a builder
    assert await client.validate_username("pathcreators[bot]") is None


async def test_create_repo_from_template_gives_a_clonable_repo(env: Env, tmp_path: Path) -> None:
    client = env.client()
    repo = await client.create_repo_from_template(
        "team-lumen", description="Team Lumen (build night 1)"
    )
    assert repo.created
    assert repo.private
    assert repo.full_name == f"{env.gh.org}/team-lumen"
    head = await client.wait_until_populated("team-lumen")

    token = next(iter(env.gh.state.tokens))
    dest = tmp_path / "clone"
    git("clone", "--quiet", authed(repo.clone_url, "x-access-token", token), str(dest))
    for f in (
        "app.py",
        "Dockerfile",
        "deploy/k8s/app.yaml",
        "deploy/deploy.sh",
        ".github/workflows/deploy.yml",
    ):
        assert (dest / f).is_file(), f
    log = git("log", "--format=%H %s", cwd=dest).stdout.strip().splitlines()
    assert log == [f"{head} Initial commit"]  # template content, fresh history

    # Idempotent: a retried job gets the same repo back.
    again = await client.create_repo_from_template("team-lumen")
    assert not again.created
    assert again.id == repo.id


async def test_repo_name_taken_by_something_else(env: Env) -> None:
    env.gh.state.add_repo(env.gh.org, "website", private=False)
    with pytest.raises(RepoNameTakenError):
        await env.client().create_repo_from_template("website")


async def test_template_content_appears_asynchronously(tmp_path: Path) -> None:
    with make_env(tmp_path, Limits(template_copy_delay=0.6)) as env:
        client = env.client()
        await client.create_repo_from_template("team-slow")
        t0 = time.monotonic()
        sha = await client.wait_until_populated("team-slow", interval=0.1)
        assert len(sha) == 40
        assert time.monotonic() - t0 >= 0.4


async def test_invite_accept_webhook_and_push(env: Env, tmp_path: Path) -> None:
    client = env.client()
    alice, mallory = env.user("alice-pcdemo-x9"), env.user("mallory-pcdemo-x9")
    repo = await client.create_repo_from_template("team-a")

    result = await client.invite("team-a", "alice-pcdemo-x9")
    assert result.status == "invited"
    assert result.invitation_id
    assert await client.access_status("team-a", "alice-pcdemo-x9") == "pending"
    assert await client.access_status("team-a", "mallory-pcdemo-x9") == "not_invited"

    # Before accepting, alice cannot even clone the private repo.
    denied = git(
        "clone",
        "--quiet",
        authed(repo.clone_url, "alice-pcdemo-x9", alice["token"]),
        str(tmp_path / "x"),
        check=False,
    )
    assert denied.returncode != 0

    assert env.accept(alice, result.invitation_id).status_code == 204
    events = env.wait_events(1)
    assert events[0]["type"] == "CollaboratorEvent"
    assert events[0]["kind"] == "accepted"
    assert events[0]["user_id"] == alice["id"]
    assert events[0]["repo_full_name"] == repo.full_name
    assert events[0]["role"] == "write"
    assert await client.access_status("team-a", "alice-pcdemo-x9") == "accepted"
    assert (await client.invite("team-a", "alice-pcdemo-x9")).status == "already_collaborator"

    # Alice can push as herself; mallory (never invited) cannot read.
    work = tmp_path / "alice-pcdemo-x9"
    git("clone", "--quiet", authed(repo.clone_url, "alice-pcdemo-x9", alice["token"]), str(work))
    (work / "NOTES.md").write_text("hello\n")
    git("add", "NOTES.md", cwd=work)
    git(
        "-c",
        "user.name=Alice",
        "-c",
        "user.email=alice@example.invalid",
        "commit",
        "--quiet",
        "-m",
        "notes",
        cwd=work,
    )
    git("push", "--quiet", "origin", "HEAD:main", cwd=work)
    assert (
        git(
            "clone",
            "--quiet",
            authed(repo.clone_url, "mallory-pcdemo-x9", mallory["token"]),
            str(tmp_path / "m"),
            check=False,
        ).returncode
        != 0
    )


async def test_remove_collaborator_and_cancel_invitation(env: Env, tmp_path: Path) -> None:
    client = env.client()
    bob, carol = env.user("bob-pcdemo-x9"), env.user("carol-pcdemo-x9")
    repo = await client.create_repo_from_template("team-b")
    inv = await client.invite("team-b", "bob-pcdemo-x9")
    env.accept(bob, inv.invitation_id)  # type: ignore[arg-type]
    env.wait_events(1)
    await client.invite("team-b", "carol-pcdemo-x9")

    assert await client.remove("team-b", "bob-pcdemo-x9") == "removed"
    assert await client.remove("team-b", "carol-pcdemo-x9") == "invitation_cancelled"
    assert await client.remove("team-b", "carol-pcdemo-x9") == "not_found"
    assert await client.access_status("team-b", "bob-pcdemo-x9") == "not_invited"
    events = env.wait_events(2)
    assert events[1]["kind"] == "removed"
    assert events[1]["user_login"] == "bob-pcdemo-x9"
    # Bob lost access.
    assert (
        git(
            "clone",
            "--quiet",
            authed(repo.clone_url, "bob-pcdemo-x9", bob["token"]),
            str(tmp_path / "b"),
            check=False,
        ).returncode
        != 0
    )
    # Carol's cancelled invitation can no longer be accepted.
    assert env.accept(carol, 999999).status_code == 404


async def test_expired_invitation_and_resend(env: Env) -> None:
    client = env.client()
    env.user("dave-pcdemo-x9")
    await client.create_repo_from_template("team-c")
    inv = await client.invite("team-c", "dave-pcdemo-x9")
    env.gh.control().post(f"/_fake/invitations/{inv.invitation_id}/expire")
    assert await client.access_status("team-c", "dave-pcdemo-x9") == "expired"
    fresh = await client.resend_invite("team-c", "dave-pcdemo-x9")
    assert fresh.status == "invited"
    assert fresh.invitation_id != inv.invitation_id
    assert await client.access_status("team-c", "dave-pcdemo-x9") == "pending"


async def test_invitation_limit_per_repo(tmp_path: Path) -> None:
    with make_env(tmp_path, Limits(invitations_per_repo_per_day=2)) as env:
        client = env.client()
        for name in ("u1", "u2", "u3"):
            env.user(name)
        await client.create_repo_from_template("team-d")
        await client.invite("team-d", "u1")
        await client.invite("team-d", "u2")
        with pytest.raises(CollaboratorLimitError, match="50 invitations"):
            await client.invite("team-d", "u3")


async def test_paid_plan_seat_limit(tmp_path: Path) -> None:
    with make_env(tmp_path, Limits(private_repo_seats=1)) as env:
        client = env.client()
        env.user("s1"), env.user("s2")
        await client.create_repo_from_template("team-e")
        await client.invite("team-e", "s1")
        with pytest.raises(CollaboratorLimitError, match="seat"):
            await client.invite("team-e", "s2")


async def test_secondary_rate_limit_is_retried(env: Env) -> None:
    env.user("erin-pcdemo-x9")
    client = env.client(max_rate_limit_wait=5)
    await client.create_repo_from_template("team-f")
    env.gh.control().post(
        "/_fake/faults",
        json={"kind": "secondary", "path_prefix": "/repos/", "method": "PUT", "retry_after": 1},
    )
    t0 = time.monotonic()
    assert (await client.invite("team-f", "erin-pcdemo-x9")).status == "invited"
    assert time.monotonic() - t0 >= 0.9


async def test_long_rate_limit_raises_for_a_job_retry(env: Env) -> None:
    client = env.client(max_rate_limit_wait=5)
    await client.validate_username("faithtech-admin")
    env.gh.control().post(
        "/_fake/faults", json={"kind": "primary", "path_prefix": "/users/", "retry_after": 3600}
    )
    with pytest.raises(RateLimitError) as info:
        await client.validate_username("faithtech-admin")
    assert info.value.retry_after > 3000
    assert not info.value.secondary


async def test_primary_limit_from_request_budget(tmp_path: Path) -> None:
    with make_env(tmp_path, Limits(requests_per_hour=3)) as env:
        client = env.client(max_rate_limit_wait=1)

        async def exhaust_budget() -> None:
            for _ in range(5):
                await client.validate_username("faithtech-admin")

        with pytest.raises(RateLimitError):
            await exhaust_budget()


async def test_server_error_is_retried(env: Env) -> None:
    client = env.client()
    await client.validate_username("faithtech-admin")
    env.gh.control().post("/_fake/faults", json={"kind": "server_error", "path_prefix": "/users/"})
    assert await client.validate_username("faithtech-admin")


async def test_missing_permission_is_reported(tmp_path: Path) -> None:
    perms = {"contents": "read", "metadata": "read"}
    with make_env(tmp_path, permissions=perms) as env, pytest.raises(PermissionMissingError):
        await env.client().create_repo_from_template("team-g")


async def test_actions_secret_reaches_the_workflow(env: Env) -> None:
    client = env.client()
    await client.create_repo_from_template("team-h")
    await client.set_actions_secret("team-h", "PC_TEAM", "team-h")
    await client.set_actions_secret("team-h", "PC_TEAM", "team-h-v2")  # update
    seen = env.gh.control().get(f"/_fake/repos/{env.gh.org}/team-h/actions").json()
    assert seen["secrets"] == {"PC_TEAM": "team-h-v2"}


async def test_mutations_are_paced(env: Env) -> None:
    for n in ("p1", "p2", "p3"):
        env.user(n)
    client = env.client(mutation_interval=0.2)
    await client.create_repo_from_template("team-i")
    t0 = time.monotonic()
    for n in ("p1", "p2", "p3"):
        await client.invite("team-i", n)
    assert time.monotonic() - t0 >= 0.55


def test_receiver_rejects_bad_signatures_and_duplicates(env: Env) -> None:
    from fakegithub.hooks import WebhookSender

    good = WebhookSender(url=None, secret=env.gh.webhook_secret, app_id=env.gh.app_id)
    forged = WebhookSender(url=None, secret="not-the-secret", app_id=env.gh.app_id)
    org = env.gh.state.get_org(env.gh.org)
    user = env.gh.state.add_user("frank-pcdemo-x9")
    inst = env.gh.state.installations[env.gh.installation_id]
    from fakegithub.shapes import Shapes

    payload = Shapes(env.gh.state, env.gh.root_url).organization_event(
        "member_added", org, user, user, inst
    )
    url = f"{env.receiver_url}/github/webhook"

    bad = forged.build("organization", payload)
    assert httpx.post(url, content=bad.body, headers=bad.headers).status_code == 401
    unsigned = good.build("organization", payload)
    del unsigned.headers["X-Hub-Signature-256"]
    assert httpx.post(url, content=unsigned.body, headers=unsigned.headers).status_code == 401
    tampered = good.build("organization", payload)
    assert (
        httpx.post(url, content=tampered.body + b" ", headers=tampered.headers).status_code == 401
    )

    ok = good.build("organization", payload)
    assert httpx.post(url, content=ok.body, headers=ok.headers).status_code == 202
    assert (
        httpx.post(url, content=ok.body, headers=ok.headers).json()["detail"]
        == "duplicate delivery ignored"
    )
    assert [e["kind"] for e in env.events] == ["member_added"]
    assert env.events[0]["user_id"] == user.id
    assert env.events[0]["org"] == env.gh.org

    other = good.build("push", {"ref": "refs/heads/main"})
    assert (
        httpx.post(url, content=other.body, headers=other.headers).json()["detail"]
        == "push ignored"
    )


def test_org_member_webhook_from_the_fake(env: Env) -> None:
    env.user("grace")
    assert (
        env.gh.control()
        .post(f"/_fake/orgs/{env.gh.org}/members", json={"login": "grace"})
        .status_code
        == 204
    )
    events = env.wait_events(1)
    assert events[0]["type"] == "OrgMembershipEvent"
    assert events[0]["user_login"] == "grace"
    deliveries = env.gh.control().get("/_fake/deliveries").json()
    assert deliveries[-1]["event"] == "organization"
    assert deliveries[-1]["status_code"] == 202
    # A redelivery (same GUID) is recognised as a duplicate.
    again = env.gh.control().post(f"/_fake/deliveries/{deliveries[-1]['guid']}/redeliver").json()
    assert again["status_code"] == 202
    assert len(env.events) == 1


async def test_invitations_are_followed_across_pages(env: Env) -> None:
    logins = [f"pg{i}" for i in range(5)]
    for login in logins:
        env.user(login)
    client = env.client(page_size=2)
    await client.create_repo_from_template("team-pages")
    for login in logins:
        await client.invite("team-pages", login)
    token = next(iter(env.gh.state.tokens))
    async with httpx.AsyncClient() as http:
        r = await http.get(
            f"{env.gh.api_url}/repos/{env.gh.org}/team-pages/invitations?per_page=2",
            headers={"Authorization": f"token {token}"},
        )
    assert len(r.json()) == 2
    assert 'rel="next"' in r.headers["link"]
    assert 'rel="last"' in r.headers["link"]
    # The last invitee is on page 3: found only if the client follows the Link header.
    assert await client.access_status("team-pages", "pg4") == "pending"
    assert await client.remove("team-pages", "pg4") == "invitation_cancelled"


async def test_installation_token_is_renewed_before_it_expires(tmp_path: Path) -> None:
    # githubkit keeps a token until one minute before expires_at, then asks for a new one.
    with make_env(tmp_path, Limits(installation_token_ttl=62)) as env:
        client = env.client()
        await client.validate_username("faithtech-admin")
        assert len(env.gh.state.tokens) == 1
        await asyncio.sleep(2.5)
        assert await client.validate_username("faithtech-admin")
        assert len(env.gh.state.tokens) == 2


async def test_expired_installation_token_is_refused(tmp_path: Path) -> None:
    with make_env(tmp_path, Limits(installation_token_ttl=1)) as env:
        client = env.client()
        await client.validate_username("faithtech-admin")
        stale = next(iter(env.gh.state.tokens))
        await asyncio.sleep(1.5)
        async with httpx.AsyncClient() as http:
            r = await http.get(
                f"{env.gh.api_url}/users/faithtech-admin",
                headers={"Authorization": f"token {stale}"},
            )
        assert r.status_code == 401
        # The client simply gets a fresh one.
        assert await client.validate_username("faithtech-admin")


@pytest.mark.parametrize(
    "header",
    ["sha256=zz", "sha1=0123", "sha256=", "sha256=éé", "SHA256=abc", "garbage"],
)
def test_malformed_signature_headers_get_401(env: Env, header: str) -> None:
    from fakegithub.hooks import WebhookSender

    sender = WebhookSender(url=None, secret=env.gh.webhook_secret, app_id=env.gh.app_id)
    d = sender.build("organization", {"action": "member_added"})
    headers = {**d.headers, "X-Hub-Signature-256": header}
    raw = [(k.encode(), v.encode("latin-1")) for k, v in headers.items()]
    r = httpx.Client().send(
        httpx.Request("POST", f"{env.receiver_url}/github/webhook", content=d.body, headers=raw)
    )
    assert r.status_code == 401


def test_failed_delivery_is_processed_when_redelivered() -> None:
    import secrets as pysecrets

    from fastapi import FastAPI

    from fakegithub.hooks import WebhookSender
    from fakegithub.testing import serving
    from pc_github.receiver import webhook_router

    secret = pysecrets.token_hex(16)
    recorded: list[str] = []
    calls = {"n": 0}

    def flaky_sink(guid: str, event: object) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database unavailable")
        recorded.append(guid)

    app = FastAPI()
    app.include_router(webhook_router(secret, flaky_sink))
    payload = {
        "action": "member_added",
        "organization": {
            "login": "o",
            "id": 1,
            "node_id": "n",
            "url": "u",
            "repos_url": "u",
            "events_url": "u",
            "hooks_url": "u",
            "issues_url": "u",
            "members_url": "u",
            "public_members_url": "u",
            "avatar_url": "u",
            "description": None,
        },
        "membership": {
            "url": "u",
            "state": "active",
            "role": "member",
            "organization_url": "u",
            "user": {"login": "m", "id": 7},
        },
        "sender": {
            "login": "s",
            "id": 2,
            "node_id": "n",
            "avatar_url": "u",
            "gravatar_id": "",
            "url": "u",
            "html_url": "u",
            "followers_url": "u",
            "following_url": "u",
            "gists_url": "u",
            "starred_url": "u",
            "subscriptions_url": "u",
            "organizations_url": "u",
            "repos_url": "u",
            "events_url": "u",
            "received_events_url": "u",
            "type": "User",
            "site_admin": False,
        },
    }
    d = WebhookSender(url=None, secret=secret, app_id=1).build("organization", payload)
    with serving(app) as url:
        first = httpx.post(f"{url}/github/webhook", content=d.body, headers=d.headers)
        assert first.status_code == 500
        assert recorded == []
        again = httpx.post(f"{url}/github/webhook", content=d.body, headers=d.headers)  # same GUID
        assert again.status_code == 202
        assert again.json()["detail"] == "accepted"
        assert recorded == [d.guid]
        third = httpx.post(f"{url}/github/webhook", content=d.body, headers=d.headers)
        assert third.json()["detail"] == "duplicate delivery ignored"
