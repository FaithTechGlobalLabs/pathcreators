"""The GitHub username step through the HTTP API on a real database (E05.S2, INT-02).

The API uses the real githubkit client (``GitHubAppClient``) talking to the fake GitHub over
HTTP, exactly as it would talk to GitHub. The story demo is
``test_demo_builder_is_blocked_then_saved_then_followed_through_a_rename``. The browser checks
are in ``frontend/e2e/intake.spec.ts`` (mocked API) and ``frontend/e2e/intake-demo.spec.ts``
(a running stack).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.domain.intake.github import (
    CHECKS_PER_WINDOW,
    RefreshOutcome,
    refresh_github_account,
)
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.teams.models import Membership
from pathcreators.domain.users.service import find_user_by_email
from pathcreators.integrations.github import GitHubAppClient, GitHubUser, InMemoryGitHubClient
from tests.db._auth_support import AuthHarness
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    DANIEL,
    LEADER,
    MAYA,
    auth,
    people,
    team_with_members,
)
from tests.db.test_teams_api import People, _db, ok, problem, send
from tests.fakes.github import FakeGitHub, running_fake_github


@pytest.fixture
def gh(tmp_path: Path) -> Iterator[FakeGitHub]:
    with running_fake_github(tmp_path) as fake:
        yield fake


@pytest.fixture
async def github_app(auth: AuthHarness, gh: FakeGitHub) -> AsyncIterator[GitHubAppClient]:  # noqa: F811
    """The app's GitHub client: the real one, pointed at the fake GitHub."""
    client = GitHubAppClient(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url=gh.api_url,
        max_rate_limit_wait=0,
    )
    previous = getattr(auth.app.state, "github", None)
    auth.app.state.github = client
    yield client
    auth.app.state.github = previous
    await client.aclose()


async def stored_github(harness: AuthHarness, email: str) -> tuple[str | None, int | None]:
    async with (await _db(harness)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        intake = (
            await db.execute(select(Intake).join(Membership).where(Membership.user_id == user.id))
        ).scalar_one()
        return intake.github_username, intake.github_user_id


async def test_demo_builder_is_blocked_then_saved_then_followed_through_a_rename(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, team_id = await team_with_members(auth, people)
    me_url = f"/api/intake/teams/{team_id}/me"
    daniel = await people(DANIEL)  # a builder
    fresh = await ok(daniel, "GET", me_url)
    assert "github_username" in fresh["missing"]

    # 1. A username that doesn't exist on GitHub: the step is blocked, nothing is saved.
    blocked = await send(daniel, "PATCH", me_url, {"github_username": "daniel-does-not-exist"})
    message = problem(blocked, 422, "github_username_not_found")
    assert message.startswith("That GitHub username doesn't exist.")
    assert blocked.json()["detail"]["field"] == "github_username"
    after_block = await ok(daniel, "GET", me_url)
    assert after_block["answers"]["github"] is None
    assert "github_username" in after_block["missing"]

    # Something that can't be a username isn't even sent to GitHub.
    requests_before = sum(len(v) for v in gh.state.request_log.values())
    junk = await send(daniel, "PATCH", me_url, {"github_username": "daniel builds!"})
    problem(junk, 422, "github_username_invalid")
    assert sum(len(v) for v in gh.state.request_log.values()) == requests_before

    # 2. His real username (pasted as a profile address): saved with GitHub's id and avatar.
    account = gh.add_user("Daniel-Pcdemo-X9")
    saved = await ok(
        daniel, "PATCH", me_url, {"github_username": "https://github.com/daniel-pcdemo-x9"}
    )
    github = saved["answers"]["github"]
    assert github["username"] == "Daniel-Pcdemo-X9"
    assert github["user_id"] == account.id
    assert github["verified"] is True
    assert github["avatar_url"].startswith(gh.root_url)
    assert saved["github_notice"] is None
    assert "github_username" not in saved["missing"]
    assert await stored_github(auth, DANIEL) == ("Daniel-Pcdemo-X9", account.id)

    # 3. He renames his GitHub account, and someone else takes the old name.
    gh.rename_user("Daniel-Pcdemo-X9", "daniel-makes")
    gh.add_user("Daniel-Pcdemo-X9")
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, DANIEL)
        assert user is not None
        intake = (
            await db.execute(select(Intake).join(Membership).where(Membership.user_id == user.id))
        ).scalar_one()
        outcome = await refresh_github_account(intake, github_app, now=datetime.now(UTC))
        await db.commit()
    assert outcome == RefreshOutcome.RENAMED
    # Followed by id: the new login, the same person.
    assert await stored_github(auth, DANIEL) == ("daniel-makes", account.id)
    shown = await ok(daniel, "GET", me_url)
    assert shown["answers"]["github"]["username"] == "daniel-makes"


async def test_participants_may_skip_the_github_step(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    github_app: GitHubAppClient,
) -> None:
    _, team_id = await team_with_members(auth, people)
    me_url = f"/api/intake/teams/{team_id}/me"
    maya = await people(MAYA)  # a participant
    await ok(maya, "PATCH", me_url, {"skill_level": "never_built", "roles": ["design"]})
    done = await ok(maya, "GET", me_url)
    assert done["status"] == "complete"
    assert done["answers"]["github"] is None


async def test_when_github_is_busy_the_username_is_saved_unchecked_and_checked_later(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, team_id = await team_with_members(auth, people)
    me_url = f"/api/intake/teams/{team_id}/me"
    daniel = await people(DANIEL)
    account = gh.add_user("daniel-pcdemo-x9")
    await ok(daniel, "PATCH", me_url, {"skill_level": "experienced", "roles": ["back_end"]})
    await ok(daniel, "PATCH", me_url, {"device_os": "macos-13-plus"})

    gh.fail_next("primary", path_prefix="/users/", retry_after=900)
    busy = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    assert busy["github_notice"]["code"] == "github_busy"
    assert "GitHub is busy right now" in busy["github_notice"]["message"]
    assert busy["answers"]["github"] == {
        "username": "daniel-pcdemo-x9",
        "user_id": None,
        "avatar_url": None,
        "verified": False,
        "state": "unchecked",
        "checked_at": None,
    }
    # He isn't blocked: the intake is complete.
    assert busy["status"] == "complete"

    # One retry, then it gives up: two failures make the save unchecked.
    gh.fail_next("server_error", path_prefix="/users/", count=2)
    down = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    assert down["github_notice"]["code"] == "github_unreachable"

    # "Check again" once GitHub is back: confirmed, with the id.
    again = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    assert again["github_notice"] is None
    assert again["answers"]["github"]["verified"] is True
    assert again["answers"]["github"]["user_id"] == account.id


async def test_clearing_the_username_makes_it_missing_again_for_a_builder(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, team_id = await team_with_members(auth, people)
    me_url = f"/api/intake/teams/{team_id}/me"
    daniel = await people(DANIEL)
    gh.add_user("daniel-pcdemo-x9")
    await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    cleared = await ok(daniel, "PATCH", me_url, {"github_username": None})
    assert cleared["answers"]["github"] is None
    assert "github_username" in cleared["missing"]
    assert await stored_github(auth, DANIEL) == (None, None)


async def test_the_leader_sees_every_members_github_account(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, team_id = await team_with_members(auth, people)
    daniel = await people(DANIEL)
    account = gh.add_user("daniel-pcdemo-x9")
    await ok(
        daniel, "PATCH", f"/api/intake/teams/{team_id}/me", {"github_username": "daniel-pcdemo-x9"}
    )
    leader = await people(LEADER)
    members = await ok(leader, "GET", f"/api/intake/teams/{team_id}/members")
    by_name = {m["display_name"]: m for m in members["members"]}
    daniel_row = next(m for m in by_name.values() if m["is_builder"])
    assert daniel_row["answers"]["github"]["user_id"] == account.id
    leader_row = next(m for m in by_name.values() if m["role"] == "leader")
    assert leader_row["answers"]["github"] is None


async def test_an_overlong_answer_is_refused_before_github_is_asked(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    github_app: GitHubAppClient,
) -> None:
    _, team_id = await team_with_members(auth, people)
    daniel = await people(DANIEL)
    response = await send(
        daniel, "PATCH", f"/api/intake/teams/{team_id}/me", {"github_username": "x" * 201}
    )
    assert response.status_code == 422


async def builder_with_github(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
) -> tuple[str, str, AuthHarness]:
    _, team_id = await team_with_members(auth, people)
    return team_id, f"/api/intake/teams/{team_id}/me", await people(DANIEL)


async def test_one_verified_account_per_event(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    team_id, me_url, daniel = await builder_with_github(auth, people)
    gh.add_user("daniel-pcdemo-x9")
    await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    # Maya, on the same team (so the same event), claims Daniel's account.
    maya = await people(MAYA)
    claim = await send(
        maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"github_username": "Daniel-Pcdemo-X9"}
    )
    message = problem(claim, 422, "github_account_taken")
    assert "already on another member's intake" in message
    assert claim.json()["detail"]["field"] == "github_username"
    assert await stored_github(auth, DANIEL) == (
        "daniel-pcdemo-x9",
        gh.state.get_user("daniel-pcdemo-x9").id,
    )
    # Daniel himself can save it again.
    await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})


async def test_a_name_found_in_the_background_waits_for_the_member_to_confirm(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, me_url, daniel = await builder_with_github(auth, people)
    account = gh.add_user("daniel-pcdemo-x9")
    gh.fail_next("server_error", path_prefix="/users/", count=2)
    unchecked = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    assert unchecked["answers"]["github"]["state"] == "unchecked"
    assert unchecked["attention"] == ["github_username"]
    assert unchecked["missing"] == ["skill_level", "roles", "device_os"]

    # A background refresh finds the account by name: a candidate, not verified.
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, DANIEL)
        assert user is not None
        intake = (
            await db.execute(select(Intake).join(Membership).where(Membership.user_id == user.id))
        ).scalar_one()
        outcome = await refresh_github_account(intake, github_app, now=datetime.now(UTC))
        await db.commit()
    assert outcome == RefreshOutcome.PENDING_CONFIRMATION
    pending = await ok(daniel, "GET", me_url)
    assert pending["answers"]["github"]["state"] == "pending_confirmation"
    assert pending["answers"]["github"]["verified"] is False
    assert pending["answers"]["github"]["user_id"] == account.id
    assert pending["attention"] == ["github_username"]

    # He sees the avatar and login, and says "yes, that's me": verified.
    confirmed = await ok(
        daniel,
        "PATCH",
        me_url,
        {"github_username": "daniel-pcdemo-x9", "github_confirm_user_id": account.id},
    )
    assert confirmed["answers"]["github"]["verified"] is True
    assert confirmed["attention"] == []


async def test_confirming_an_account_that_changed_hands_is_refused(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, me_url, daniel = await builder_with_github(auth, people)
    account = gh.add_user("daniel-pcdemo-x9")
    gh.rename_user("daniel-pcdemo-x9", "daniel-makes")
    gh.add_user("daniel-pcdemo-x9")  # a stranger takes the freed name
    response = await send(
        daniel,
        "PATCH",
        me_url,
        {"github_username": "daniel-pcdemo-x9", "github_confirm_user_id": account.id},
    )
    problem(response, 422, "github_account_changed")
    assert (await ok(daniel, "GET", me_url))["answers"]["github"] is None


async def test_a_deleted_account_is_cleared_and_asked_for_again(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, me_url, daniel = await builder_with_github(auth, people)
    gh.add_user("daniel-pcdemo-x9")
    await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    gh.state.delete_user("daniel-pcdemo-x9")
    gh.add_user("daniel-pcdemo-x9")  # the freed name, now someone else's
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, DANIEL)
        assert user is not None
        intake = (
            await db.execute(select(Intake).join(Membership).where(Membership.user_id == user.id))
        ).scalar_one()
        assert await refresh_github_account(intake, github_app, now=datetime.now(UTC)) == (
            RefreshOutcome.GONE
        )
        await db.commit()
    asked = await ok(daniel, "GET", me_url)
    assert asked["answers"]["github"] is None
    assert "github_username" in asked["missing"]


async def test_username_checks_are_limited_per_person(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    github_app: GitHubAppClient,
) -> None:
    _, me_url, daniel = await builder_with_github(auth, people)
    gh.add_user("daniel-pcdemo-x9")
    for _ in range(CHECKS_PER_WINDOW):
        assert (await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"}))[
            "answers"
        ]["github"]["verified"]
    # Over the limit, the name he already has verified stays verified (E07.S6: a check that
    # couldn't run never takes repo access away)...
    same = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    assert same["answers"]["github"]["state"] == "verified"
    assert same.get("github_notice") is None
    # ...and another name is saved unchecked, with the notice.
    over = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-other"})
    assert over["github_notice"]["code"] == "github_check_limit"
    assert over["answers"]["github"]["state"] == "unchecked"


async def test_github_is_never_asked_inside_a_database_transaction(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    migrated_database_url: str,
) -> None:
    """While GitHub is being asked, the API's database connection is not in a transaction."""
    seen: list[int] = []
    engine = create_async_engine(migrated_database_url)

    class Watching(InMemoryGitHubClient):
        async def get_user(self, username: str) -> GitHubUser | None:
            async with engine.connect() as conn:
                busy = await conn.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                        " AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()"
                    )
                )
                seen.append(int(busy.scalar_one()))
            return await super().get_user(username)

    _, me_url, daniel = await builder_with_github(auth, people)
    auth.app.state.github = Watching(["daniel-pcdemo-x9"])
    try:
        saved = await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    finally:
        await engine.dispose()
    assert saved["answers"]["github"]["verified"] is True
    assert seen == [0]
