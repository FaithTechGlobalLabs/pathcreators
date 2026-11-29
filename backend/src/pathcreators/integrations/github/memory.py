"""Stand-ins that never leave the process.

* ``InMemoryGitHubClient``: fake mode, for local work and tests without App credentials. It
  knows a list of usernames (``PATHCREATORS_GITHUB_FAKE_USERS``) and nothing else. Ids are
  derived from the username, so they survive an API restart the way GitHub's do.
* ``UnconfiguredGitHubClient``: staging or production before the GitHub App is set up (until
  E07.S2 goes live). Every call raises ``GitHubUnavailableError``, so members can still save
  their username and it is checked once the App exists.

For the real client against a fake GitHub over HTTP, see ``tests/fakes/github``.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Iterable
from typing import Literal

from pathcreators.integrations.github.client import GitHubUser
from pathcreators.integrations.github.errors import GitHubUnavailableError, RateLimitError
from pathcreators.integrations.github.usernames import is_valid_login

Outage = Literal["unreachable", "rate_limited"]


def fake_user_id(login: str) -> int:
    """A stable id for a fake account: the same login gives the same id in every process."""
    digest = hashlib.sha256(login.lower().encode()).digest()
    return 10_000_000 + int.from_bytes(digest[:4], "big")


def fake_avatar_url(login: str) -> str:
    """A small picture with the login's first letter, as a data: address (no network), so the
    local wizard shows an avatar like GitHub's."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" fill="#5b6b7a"/>'
        '<text x="32" y="42" font-size="30" text-anchor="middle" fill="#ffffff" '
        f'font-family="sans-serif">{login[:1].upper()}</text></svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


class InMemoryGitHubClient:
    """``GitHubClient`` over a dictionary of people."""

    def __init__(self, usernames: Iterable[str] = ()) -> None:
        self._by_id: dict[int, GitHubUser] = {}
        self.outage: Outage | None = None
        """Set to make every call fail as if GitHub were down or rate-limiting us."""
        for login in usernames:
            self.add_user(login)

    @property
    def mode(self) -> Literal["fake"]:
        return "fake"

    def add_user(self, login: str, *, user_id: int | None = None) -> GitHubUser:
        if not is_valid_login(login):
            raise ValueError(f"{login!r} can't be a GitHub username")
        user = GitHubUser(
            login=login, id=user_id or fake_user_id(login), avatar_url=fake_avatar_url(login)
        )
        self._by_id[user.id] = user
        return user

    def rename_user(self, login: str, new_login: str) -> GitHubUser:
        """The person renames their account: new login, same id."""
        old = self._find(login)
        if old is None:
            raise KeyError(login)
        user = GitHubUser(login=new_login, id=old.id, avatar_url=fake_avatar_url(new_login))
        self._by_id[old.id] = user
        return user

    def delete_user(self, login: str) -> None:
        user = self._find(login)
        if user is not None:
            del self._by_id[user.id]

    def _find(self, login: str) -> GitHubUser | None:
        wanted = login.lower()
        return next((u for u in self._by_id.values() if u.login.lower() == wanted), None)

    def _check_outage(self) -> None:
        if self.outage == "rate_limited":
            raise RateLimitError(600, secondary=False)
        if self.outage == "unreachable":
            raise GitHubUnavailableError("couldn't reach GitHub (fake outage)")

    async def get_user(self, username: str) -> GitHubUser | None:
        self._check_outage()
        return self._find(username) if is_valid_login(username) else None

    async def get_user_by_id(self, user_id: int) -> GitHubUser | None:
        self._check_outage()
        return self._by_id.get(user_id)


class UnconfiguredGitHubClient:
    """``GitHubClient`` for a server without the GitHub App: GitHub is never available."""

    @property
    def mode(self) -> Literal["unconfigured"]:
        return "unconfigured"

    async def get_user(self, username: str) -> GitHubUser | None:
        raise GitHubUnavailableError("the GitHub App isn't set up on this server")

    async def get_user_by_id(self, user_id: int) -> GitHubUser | None:
        raise GitHubUnavailableError("the GitHub App isn't set up on this server")
