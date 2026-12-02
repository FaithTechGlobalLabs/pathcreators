"""The GitHub username step (INT-02, E05.S2; D-09, D-14, ADR-004).

Builders must give a GitHub username so they can be invited to their team's repository;
participants may. The intake keeps the username, GitHub's numeric user id, the avatar, when it
was checked, and **``github_verified``**.

**The contract (E07.S2 relies on it): only invite ``github_verified`` ids.** ``github_verified``
is true only when the member themself saved the username in the wizard and GitHub confirmed the
account at that moment (they then see its avatar and login). Nothing in the background ever sets
it: a lookup by name alone can't tell a member's account from a stranger who took a freed name.

The states, as ``GitHubState``:

* ``verified``: confirmed by GitHub while the member saved it. Invite this id.
* ``unchecked``: saved while GitHub couldn't be asked (outage, rate limit, the App not set up,
  or too many checks in a short time). No id. The member carries on; it is flagged.
* ``pending_confirmation``: a background refresh looked the unchecked name up and found an
  account (id and avatar kept as a candidate). Still not verified: the wizard shows the avatar
  and login and asks "Is this you?"; saying yes re-checks it live and verifies it.

What happens when the member saves one (``resolve_github_username``):

* **Not a username at all**: refused with ``github_username_invalid``. GitHub isn't asked.
* **GitHub says there's no such person** (or an organisation or a bot): refused with
  ``github_username_not_found``. The step is blocked until they fix it.
* **GitHub confirms it**: ``verified``, unless another member of the same event already has
  that verified account (``github_account_taken``, checked when saving, in ``service.py``).
* **GitHub can't answer within 5 seconds**, or this person checked too many usernames lately:
  saved ``unchecked``, with an honest notice. Nobody is blocked by an outage that isn't theirs.

The lookup runs **outside any database transaction** (the API ends its read first) and within
one deadline, ``GITHUB_LOOKUP_DEADLINE_SECONDS``, that includes any wait in the client's pacer.

**Renames.** ``refresh_github_account`` asks GitHub for a verified account *by id* and updates
the stored login, so invitations go to the right person even if someone else takes the old
name. If the id no longer exists, the username is cleared and the step is missing again, so the
member is asked.

**Known gap: ownership.** Nothing proves the member owns the account (that would need GitHub
OAuth). Accepted for now (coordinator decision, 2026-11-29): a GitHub invitation must still be
accepted by the real account owner, so a false claim only leads to an unwanted invitation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

import anyio
import structlog

from pathcreators.domain.intake.models import GITHUB_AVATAR_URL_MAX_LENGTH, Intake
from pathcreators.integrations.github import (
    GitHubClient,
    GitHubError,
    GitHubUnavailableError,
    GitHubUser,
    RateLimitError,
    clean_username,
    is_valid_login,
)
from pathcreators.security.auth.ratelimit import RateLimiter, RateLimitUnavailableError

log = structlog.get_logger(__name__)

GITHUB_FIELDS = (
    "github_username",
    "github_user_id",
    "github_avatar_url",
    "github_checked_at",
    "github_verified",
)
GITHUB_LOOKUP_DEADLINE_SECONDS = 5.0
CHECKS_PER_WINDOW = 10
CHECK_WINDOW_SECONDS = 600

PROFILE_HINT = "You can find yours at github.com/settings/profile."


class GitHubState(StrEnum):
    VERIFIED = "verified"
    UNCHECKED = "unchecked"
    PENDING_CONFIRMATION = "pending_confirmation"


def github_state(intake: Intake) -> GitHubState | None:
    """Where the member's GitHub account stands; None without a username."""
    if intake.github_username is None:
        return None
    if intake.github_verified:
        return GitHubState.VERIFIED
    if intake.github_user_id is not None:
        return GitHubState.PENDING_CONFIRMATION
    return GitHubState.UNCHECKED


class GitHubNoticeCode(StrEnum):
    """Why a username was saved without being checked."""

    BUSY = "github_busy"
    """GitHub is rate-limiting us."""
    UNREACHABLE = "github_unreachable"
    """GitHub didn't answer in time, answered with an error, or isn't set up on this server."""
    CHECK_LIMIT = "github_check_limit"
    """This person checked many usernames in the last few minutes."""


@dataclass(frozen=True)
class GitHubNotice:
    code: GitHubNoticeCode
    message: str


NOTICES = {
    GitHubNoticeCode.BUSY: GitHubNotice(
        GitHubNoticeCode.BUSY,
        "We saved your username, but GitHub is busy right now, so we couldn't check it yet. "
        "You can carry on. Come back to this step later and check it again.",
    ),
    GitHubNoticeCode.UNREACHABLE: GitHubNotice(
        GitHubNoticeCode.UNREACHABLE,
        "We saved your username, but we couldn't reach GitHub to check it. "
        "You can carry on. Come back to this step later and check it again.",
    ),
    GitHubNoticeCode.CHECK_LIMIT: GitHubNotice(
        GitHubNoticeCode.CHECK_LIMIT,
        "We saved your username, but you've checked several usernames in the last few "
        "minutes, so we didn't ask GitHub this time. You can carry on. Check it again in a "
        "few minutes.",
    ),
}


class GitHubUsernameError(Exception):
    """The username can't be saved. ``code`` and ``message`` become an ``IntakeError``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class GitHubResolution:
    """What to store for a username the member saved, decided before the database is touched."""

    values: dict[str, Any]
    notice: GitHubNotice | None = None

    @property
    def verified_id(self) -> int | None:
        return self.values["github_user_id"] if self.values.get("github_verified") else None


def _avatar(user: GitHubUser) -> str | None:
    avatar = user.avatar_url
    return None if avatar is not None and len(avatar) > GITHUB_AVATAR_URL_MAX_LENGTH else avatar


def _verified(user: GitHubUser, now: datetime) -> dict[str, Any]:
    return {
        "github_username": user.login,
        "github_user_id": user.id,
        "github_avatar_url": _avatar(user),
        "github_checked_at": now,
        "github_verified": True,
    }


def _unchecked(login: str) -> dict[str, Any]:
    return {
        "github_username": login,
        "github_user_id": None,
        "github_avatar_url": None,
        "github_checked_at": None,
        "github_verified": False,
    }


def _cleared() -> dict[str, Any]:
    return {**dict.fromkeys(GITHUB_FIELDS), "github_verified": False}


def _notice_for(exc: GitHubError | TimeoutError) -> GitHubNotice:
    # Never the username in a log line.
    if isinstance(exc, RateLimitError):
        log.warning("github.username_check_rate_limited", retry_after=round(exc.retry_after))
        return NOTICES[GitHubNoticeCode.BUSY]
    if isinstance(exc, TimeoutError):
        log.warning("github.username_check_timed_out", deadline=GITHUB_LOOKUP_DEADLINE_SECONDS)
    elif isinstance(exc, GitHubUnavailableError):
        log.warning("github.username_check_unavailable", error=str(exc))
    else:
        # Bad credentials, a missing permission, an unexpected answer: ours to fix, not theirs.
        log.error("github.username_check_failed", error=str(exc), status=exc.status)
    return NOTICES[GitHubNoticeCode.UNREACHABLE]


async def _within_check_limit(limiter: RateLimiter | None, user_key: str) -> bool:
    if limiter is None:
        return True
    try:
        return await limiter.hit(
            f"github-check:{user_key}", CHECKS_PER_WINDOW, CHECK_WINDOW_SECONDS
        )
    except RateLimitUnavailableError:
        return False  # the counter store is down: don't ask GitHub, save unchecked


async def resolve_github_username(
    raw: str | None,
    github: GitHubClient,
    *,
    now: datetime,
    limiter: RateLimiter | None = None,
    user_key: str = "",
    expected_user_id: int | None = None,
    deadline: float = GITHUB_LOOKUP_DEADLINE_SECONDS,
) -> GitHubResolution:
    """Decide what to store for a username the member typed. Call it with no database
    transaction open. Raises ``GitHubUsernameError`` if it can't be saved; an empty answer
    clears the username.

    ``expected_user_id`` is the account the member just confirmed ("Is this you?"): if the name
    now belongs to someone else, it is refused instead of verifying a stranger."""
    login = clean_username(raw or "")
    if not login:
        return GitHubResolution(_cleared())
    if not is_valid_login(login):
        raise GitHubUsernameError(
            "github_username_invalid",
            "That isn't a GitHub username. Usernames have only letters, numbers and hyphens: "
            f"it's the name in your profile address, github.com/your-name. {PROFILE_HINT}",
        )
    if not await _within_check_limit(limiter, user_key):
        log.info("github.username_check_limited")
        return GitHubResolution(_unchecked(login), NOTICES[GitHubNoticeCode.CHECK_LIMIT])
    try:
        with anyio.fail_after(deadline):
            user = await github.get_user(login)
    except (GitHubError, TimeoutError) as exc:
        return GitHubResolution(_unchecked(login), _notice_for(exc))
    if user is None:
        raise GitHubUsernameError(
            "github_username_not_found",
            f"That GitHub username doesn't exist. Check the spelling. {PROFILE_HINT}",
        )
    if expected_user_id is not None and user.id != expected_user_id:
        raise GitHubUsernameError(
            "github_account_changed",
            "That username belongs to a different GitHub account now. Check it, then save it "
            "again.",
        )
    return GitHubResolution(_verified(user, now))


# --- checking again later --------------------------------------------------------------------


class RefreshOutcome(StrEnum):
    NO_USERNAME = "no_username"
    UNCHANGED = "unchanged"
    """Verified, confirmed by id; the login is the same."""
    RENAMED = "renamed"
    """Verified, confirmed by id; the person renamed their account, and we store the new login."""
    PENDING_CONFIRMATION = "pending_confirmation"
    """An unchecked name was found on GitHub. Kept as a candidate for the member to confirm;
    not verified."""
    NOT_FOUND = "not_found"
    """An unchecked name doesn't exist on GitHub. Nothing changed; it stays flagged."""
    GONE = "gone"
    """The verified account no longer exists. The username is cleared: the step is missing."""
    UNAVAILABLE = "unavailable"
    """GitHub couldn't answer. Nothing changed; try again later."""


async def refresh_github_account(
    intake: Intake,
    github: GitHubClient,
    *,
    now: datetime,
    deadline: float = GITHUB_LOOKUP_DEADLINE_SECONDS,
) -> RefreshOutcome:
    """Bring the stored GitHub account up to date. Changes ``intake`` in place; the caller
    flushes and commits. Never verifies anything (see the module docstring).

    For later use: before inviting members to the team repository (E07), from a periodic job,
    and from the reminders (INT-05). Don't hold a transaction open across many of these."""
    if intake.github_username is None:
        return RefreshOutcome.NO_USERNAME
    try:
        with anyio.fail_after(deadline):
            if intake.github_verified and intake.github_user_id is not None:
                user = await github.get_user_by_id(intake.github_user_id)
                if user is None:
                    log.info("github.account_gone")
                    _apply(intake, _cleared())
                    return RefreshOutcome.GONE
                renamed = user.login != intake.github_username
                _apply(intake, _verified(user, now))
                if renamed:
                    log.info("github.account_renamed", github_user_id=user.id)
                    return RefreshOutcome.RENAMED
                return RefreshOutcome.UNCHANGED
            user = await github.get_user(intake.github_username)
    except (GitHubError, TimeoutError) as exc:
        _notice_for(exc)
        return RefreshOutcome.UNAVAILABLE
    if user is None:
        return RefreshOutcome.NOT_FOUND
    # A candidate, found by name alone: the member must confirm it (it may be a stranger who
    # took a freed name).
    _apply(
        intake,
        {
            "github_username": user.login,
            "github_user_id": user.id,
            "github_avatar_url": _avatar(user),
            "github_checked_at": now,
            "github_verified": False,
        },
    )
    return RefreshOutcome.PENDING_CONFIRMATION


def _apply(intake: Intake, values: dict[str, Any]) -> None:
    for field, value in values.items():
        setattr(intake, field, value)
