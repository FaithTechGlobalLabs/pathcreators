"""The GitHub username step's rules, without a database (INT-02): checking with GitHub,
completeness and attention, saving unchecked (outage, deadline, per-person limit), and
refreshing in the background without ever verifying by name."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

import pytest

from pathcreators.domain.intake.devices import SHIPPED_MATRIX, load_matrix
from pathcreators.domain.intake.github import (
    CHECKS_PER_WINDOW,
    GitHubNoticeCode,
    GitHubState,
    GitHubUsernameError,
    RefreshOutcome,
    github_state,
    refresh_github_account,
    resolve_github_username,
)
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake.service import (
    IntakeStatus,
    missing_answers,
    needs_attention,
    status_of,
)
from pathcreators.integrations.github import GitHubError, GitHubUser, InMemoryGitHubClient
from pathcreators.security.auth.ratelimit import InMemoryRateLimiter, RateLimitUnavailableError

MATRIX = load_matrix(SHIPPED_MATRIX)
NOW = datetime(2030, 3, 1, 12, 0, tzinfo=UTC)


def _intake(**kw: object) -> Intake:
    values: dict[str, object] = {
        "membership_id": uuid.uuid4(),
        "skill_level": "some_experience",
        "roles": ["design"],
        "device_os": "macos-13-plus",
        "needs": None,
        "github_username": None,
        "github_user_id": None,
        "github_avatar_url": None,
        "github_checked_at": None,
        "github_verified": False,
        **kw,
    }
    return Intake(**values)


@pytest.fixture
def github() -> InMemoryGitHubClient:
    return InMemoryGitHubClient(["Maya-Builds"])


# --- completeness ----------------------------------------------------------------------------


def test_username_is_required_for_builders_and_optional_for_participants() -> None:
    without = _intake()
    assert missing_answers(without, is_builder=True, matrix=MATRIX) == ["github_username"]
    assert missing_answers(without, is_builder=False, matrix=MATRIX) == []
    verified = _intake(github_username="maya-builds", github_user_id=7, github_verified=True)
    assert status_of(verified, is_builder=True, matrix=MATRIX) == IntakeStatus.COMPLETE
    assert needs_attention(verified) == []
    assert github_state(verified) == GitHubState.VERIFIED


@pytest.mark.parametrize(
    ("kw", "state"),
    [
        ({"github_user_id": None}, GitHubState.UNCHECKED),
        ({"github_user_id": 7}, GitHubState.PENDING_CONFIRMATION),
    ],
)
def test_an_unverified_username_does_not_block_but_is_flagged(
    kw: dict[str, object], state: GitHubState
) -> None:
    intake = _intake(github_username="maya-builds", **kw)
    assert github_state(intake) == state
    assert missing_answers(intake, is_builder=True, matrix=MATRIX) == []
    assert status_of(intake, is_builder=True, matrix=MATRIX) == IntakeStatus.COMPLETE
    assert needs_attention(intake) == ["github_username"]


def test_a_username_alone_counts_as_started() -> None:
    only = Intake(membership_id=uuid.uuid4(), roles=[], github_username="maya-builds")
    assert status_of(only, is_builder=False, matrix=MATRIX) == IntakeStatus.IN_PROGRESS
    assert github_state(_intake()) is None


# --- saving ----------------------------------------------------------------------------------


async def test_a_confirmed_username_is_verified_with_its_id(github: InMemoryGitHubClient) -> None:
    resolved = await resolve_github_username(" @maya-builds ", github, now=NOW)
    maya = await github.get_user("maya-builds")
    assert maya is not None
    assert resolved.notice is None
    assert resolved.verified_id == maya.id
    assert resolved.values == {
        "github_username": "Maya-Builds",  # GitHub's spelling
        "github_user_id": maya.id,
        "github_avatar_url": maya.avatar_url,
        "github_checked_at": NOW,
        "github_verified": True,
    }
    assert (maya.avatar_url or "").startswith("data:image/svg+xml")


@pytest.mark.parametrize("typed", ["maya builds", "maya_builds", "x" * 40, "-maya", "@@maya"])
async def test_something_that_cannot_be_a_username_is_refused_without_asking(
    typed: str, github: InMemoryGitHubClient
) -> None:
    github.outage = "unreachable"  # proves GitHub isn't asked
    with pytest.raises(GitHubUsernameError) as info:
        await resolve_github_username(typed, github, now=NOW)
    assert info.value.code == "github_username_invalid"
    assert "letters, numbers and hyphens" in info.value.message


async def test_a_username_github_does_not_know_is_refused(github: InMemoryGitHubClient) -> None:
    with pytest.raises(GitHubUsernameError) as info:
        await resolve_github_username("no-such-person", github, now=NOW)
    assert info.value.code == "github_username_not_found"
    # The voice guide's words (§4.1).
    assert info.value.message == (
        "That GitHub username doesn't exist. Check the spelling. "
        "You can find yours at github.com/settings/profile."
    )


async def test_confirming_an_account_that_changed_hands_is_refused(
    github: InMemoryGitHubClient,
) -> None:
    maya = await github.get_user("maya-builds")
    assert maya is not None
    confirmed = await resolve_github_username(
        "maya-builds", github, now=NOW, expected_user_id=maya.id
    )
    assert confirmed.verified_id == maya.id
    github.rename_user("Maya-Builds", "maya-makes")
    github.add_user("Maya-Builds", user_id=999)  # a stranger takes the freed name
    with pytest.raises(GitHubUsernameError) as info:
        await resolve_github_username("maya-builds", github, now=NOW, expected_user_id=maya.id)
    assert info.value.code == "github_account_changed"


@pytest.mark.parametrize(
    ("outage", "code", "words"),
    [
        ("rate_limited", GitHubNoticeCode.BUSY, "GitHub is busy right now"),
        ("unreachable", GitHubNoticeCode.UNREACHABLE, "couldn't reach GitHub"),
    ],
)
async def test_when_github_cannot_answer_the_username_is_saved_unchecked(
    github: InMemoryGitHubClient, outage: str, code: GitHubNoticeCode, words: str
) -> None:
    github.outage = outage  # type: ignore[assignment]
    resolved = await resolve_github_username("maya-builds", github, now=NOW)
    assert resolved.values == {
        "github_username": "maya-builds",
        "github_user_id": None,
        "github_avatar_url": None,
        "github_checked_at": None,
        "github_verified": False,
    }
    assert resolved.verified_id is None
    assert resolved.notice is not None
    assert resolved.notice.code == code
    assert words in resolved.notice.message
    assert "carry on" in resolved.notice.message


async def test_a_slow_github_falls_through_to_unchecked() -> None:
    class Slow(InMemoryGitHubClient):
        async def get_user(self, username: str) -> GitHubUser | None:
            await asyncio.sleep(5)
            return None

    resolved = await resolve_github_username("maya-builds", Slow(), now=NOW, deadline=0.05)
    assert resolved.notice is not None
    assert resolved.notice.code == GitHubNoticeCode.UNREACHABLE
    assert resolved.values["github_verified"] is False


async def test_our_own_github_problems_also_save_unchecked() -> None:
    class Broken(InMemoryGitHubClient):
        async def get_user(self, username: str) -> GitHubUser | None:
            raise GitHubError("GitHub answered 401 to a GET: Bad credentials")

    resolved = await resolve_github_username("maya-builds", Broken(), now=NOW)
    assert resolved.values["github_user_id"] is None
    assert resolved.notice is not None
    assert resolved.notice.code == GitHubNoticeCode.UNREACHABLE


async def test_checks_are_limited_per_person(github: InMemoryGitHubClient) -> None:
    limiter = InMemoryRateLimiter()
    for _ in range(CHECKS_PER_WINDOW):
        ok = await resolve_github_username(
            "maya-builds", github, now=NOW, limiter=limiter, user_key="u1"
        )
        assert ok.verified_id is not None
    over = await resolve_github_username(
        "maya-builds", github, now=NOW, limiter=limiter, user_key="u1"
    )
    assert over.verified_id is None
    assert over.notice is not None
    assert over.notice.code == GitHubNoticeCode.CHECK_LIMIT
    assert "few minutes" in over.notice.message
    # Someone else isn't affected.
    other = await resolve_github_username(
        "maya-builds", github, now=NOW, limiter=limiter, user_key="u2"
    )
    assert other.verified_id is not None


async def test_a_broken_counter_store_saves_unchecked(github: InMemoryGitHubClient) -> None:
    class Down(InMemoryRateLimiter):
        async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
            raise RateLimitUnavailableError("down")

    resolved = await resolve_github_username(
        "maya-builds", github, now=NOW, limiter=Down(), user_key="u1"
    )
    assert resolved.verified_id is None


async def test_an_empty_answer_clears_the_username(github: InMemoryGitHubClient) -> None:
    for empty in (None, "", "   ", "@"):
        resolved = await resolve_github_username(empty, github, now=NOW)
        assert resolved.values == {
            "github_username": None,
            "github_user_id": None,
            "github_avatar_url": None,
            "github_checked_at": None,
            "github_verified": False,
        }
        assert resolved.notice is None


async def test_a_long_avatar_address_is_not_stored() -> None:
    class LongAvatar(InMemoryGitHubClient):
        async def get_user(self, username: str) -> GitHubUser | None:
            return GitHubUser(login=username, id=5, avatar_url="https://x/" + "a" * 600)

    resolved = await resolve_github_username("maya-builds", LongAvatar(), now=NOW)
    assert resolved.values["github_avatar_url"] is None
    assert resolved.verified_id == 5


# --- refreshing ------------------------------------------------------------------------------


async def test_refresh_follows_a_rename_by_id(github: InMemoryGitHubClient) -> None:
    maya = await github.get_user("maya-builds")
    assert maya is not None
    intake = _intake(github_username="Maya-Builds", github_user_id=maya.id, github_verified=True)
    assert await refresh_github_account(intake, github, now=NOW) == RefreshOutcome.UNCHANGED
    assert intake.github_checked_at == NOW

    github.rename_user("Maya-Builds", "maya-makes")
    # Someone else takes the old name: the refresh must not follow the name.
    impostor = github.add_user("Maya-Builds", user_id=999)
    later = datetime(2030, 3, 2, tzinfo=UTC)
    assert await refresh_github_account(intake, github, now=later) == RefreshOutcome.RENAMED
    assert (intake.github_username, intake.github_user_id) == ("maya-makes", maya.id)
    assert intake.github_user_id != impostor.id
    assert intake.github_verified is True
    assert intake.github_checked_at == later


async def test_a_gone_account_is_cleared_so_the_member_is_asked_again(
    github: InMemoryGitHubClient,
) -> None:
    maya = await github.get_user("maya-builds")
    assert maya is not None
    gone = _intake(
        github_username="Maya-Builds",
        github_user_id=maya.id,
        github_verified=True,
        github_checked_at=NOW,
    )
    github.delete_user("Maya-Builds")
    github.add_user("Maya-Builds", user_id=999)  # the freed name, someone else's now
    assert await refresh_github_account(gone, github, now=NOW) == RefreshOutcome.GONE
    assert (gone.github_username, gone.github_user_id, gone.github_verified) == (
        None,
        None,
        False,
    )
    assert missing_answers(gone, is_builder=True, matrix=MATRIX) == ["github_username"]


async def test_refresh_never_verifies_a_name_saved_unchecked(
    github: InMemoryGitHubClient,
) -> None:
    intake = _intake(github_username="maya-builds")
    github.outage = "unreachable"
    assert await refresh_github_account(intake, github, now=NOW) == RefreshOutcome.UNAVAILABLE
    assert intake.github_user_id is None
    github.outage = None
    outcome = await refresh_github_account(intake, github, now=NOW)
    assert outcome == RefreshOutcome.PENDING_CONFIRMATION
    # A candidate for the member to confirm, never verified by the background.
    assert intake.github_username == "Maya-Builds"
    assert intake.github_user_id is not None
    assert intake.github_avatar_url
    assert intake.github_verified is False
    assert github_state(intake) == GitHubState.PENDING_CONFIRMATION
    assert needs_attention(intake) == ["github_username"]


async def test_refresh_reports_what_it_cannot_fix(github: InMemoryGitHubClient) -> None:
    assert await refresh_github_account(_intake(), github, now=NOW) == RefreshOutcome.NO_USERNAME
    typo = _intake(github_username="maya-bulds")
    assert await refresh_github_account(typo, github, now=NOW) == RefreshOutcome.NOT_FOUND
    assert typo.github_username == "maya-bulds"
    assert typo.github_verified is False
