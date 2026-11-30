"""Stand-ins that never leave the process.

* ``InMemoryGitHubClient``: fake mode, for local work and tests without App credentials. It
  knows a list of usernames (``PATHCREATORS_GITHUB_FAKE_USERS``), and keeps the repositories,
  invitations, Actions secrets and variables it is asked to make in memory (no git content:
  for that, run the fake GitHub server). Ids are derived from the username, so they survive an
  API restart the way GitHub's do.
* ``UnconfiguredGitHubClient``: staging or production before the GitHub App is set up (until
  E07.S2 goes live). Every call raises ``GitHubUnavailableError``, so members can still save
  their username and it is checked once the App exists.

For the real client against a fake GitHub over HTTP, see ``tests/fakes/github``.
"""

from __future__ import annotations

import base64
import hashlib
import itertools
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from pathcreators.integrations.github.client import (
    GitHubUser,
    InviteResult,
    RepoInvitation,
    RepoRef,
    ScopedToken,
    WorkflowJob,
)
from pathcreators.integrations.github.errors import (
    GitHubError,
    GitHubUnavailableError,
    RateLimitError,
    RepoNameTakenError,
    RepoTransferRefusedError,
)
from pathcreators.integrations.github.usernames import is_valid_login

INVITATION_TTL = timedelta(days=7)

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


@dataclass
class MemoryRepo:
    ref: RepoRef
    collaborators: dict[int, str] = field(default_factory=dict)
    """user id -> permission."""
    invitations: dict[int, tuple[int, datetime]] = field(default_factory=dict)
    """invitation id -> (user id, created)."""
    secrets: dict[str, str] = field(default_factory=dict)
    variables: dict[str, str] = field(default_factory=dict)
    environments: dict[str, list[str]] = field(default_factory=dict)
    """environment -> the branches allowed to deploy to it."""
    environment_secrets: dict[str, dict[str, str]] = field(default_factory=dict)
    runs: dict[tuple[int, int], list[WorkflowJob]] = field(default_factory=dict)
    """(run id, attempt) -> its jobs (``add_run``)."""
    job_logs: dict[int, str] = field(default_factory=dict)


class InMemoryGitHubClient:
    """``GitHubClient`` over a dictionary of people and repositories."""

    def __init__(self, usernames: Iterable[str] = (), *, org: str = "faithtech-local") -> None:
        self.org = org
        self._by_id: dict[int, GitHubUser] = {}
        self.repos: dict[str, MemoryRepo] = {}
        self.transferred: dict[int, MemoryRepo] = {}
        """Repositories moved out of the org, by id: the App can't see them any more."""
        self.transfers_need_acceptance = False
        """Set to make a transfer wait for ``accept_transfer`` (GitHub may ask the new owner)."""
        self.pending_transfers: dict[int, str] = {}
        """repository id -> the login it is being moved to."""
        self._ids = itertools.count(1)
        self.environments_available = True
        """False: the org is on GitHub Free, private repositories have no environments."""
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

    # --- repositories -----------------------------------------------------------------------

    def _repo(self, name: str) -> MemoryRepo:
        found = self.repos.get(name.lower())
        if found is None:
            raise GitHubError("GitHub answered 404")
        return found

    def _user(self, username: str) -> GitHubUser:
        user = self._find(username)
        if user is None:
            raise GitHubError("GitHub answered 404")
        return user

    async def get_repo(self, name: str) -> RepoRef | None:
        self._check_outage()
        found = self.repos.get(name.lower())
        return None if found is None else found.ref

    async def create_repo_from_template(
        self, name: str, *, template: str, description: str = "", private: bool = True
    ) -> RepoRef:
        self._check_outage()
        template_full = f"{self.org}/{template}"
        existing = self.repos.get(name.lower())
        if existing is not None:
            if (existing.ref.template_full_name or "").lower() != template_full.lower():
                raise RepoNameTakenError("a repository with that name exists")
            return replace(existing.ref, created=False)
        url = f"https://github.local/{self.org}/{name}"
        ref = RepoRef(
            owner=self.org,
            name=name,
            id=next(self._ids) + 500_000,
            private=private,
            clone_url=f"{url}.git",
            html_url=url,
            template_full_name=template_full,
            created=True,
            created_at=datetime.now(UTC),
            description=description or None,
        )
        self.repos[name.lower()] = MemoryRepo(ref)
        return ref

    async def wait_until_populated(
        self, name: str, *, max_wait: float = 60.0, interval: float = 1.0
    ) -> str:
        self._check_outage()
        self._repo(name)
        return "0" * 40

    async def set_actions_secret(self, repo: str, name: str, value: str) -> None:
        self._check_outage()
        self._repo(repo).secrets[name.upper()] = value

    async def set_actions_variable(self, repo: str, name: str, value: str) -> None:
        self._check_outage()
        self._repo(repo).variables[name.upper()] = value

    async def delete_actions_secret(self, repo: str, name: str) -> None:
        self._check_outage()
        self._repo(repo).secrets.pop(name.upper(), None)

    async def delete_actions_variable(self, repo: str, name: str) -> None:
        self._check_outage()
        self._repo(repo).variables.pop(name.upper(), None)

    async def ensure_environment(self, repo: str, name: str, *, branch: str) -> None:
        self._check_outage()
        r = self._repo(repo)
        if not self.environments_available and r.ref.private:
            refused = GitHubError("GitHub answered 403 (no environments on this plan)")
            refused.status = 403
            raise refused
        r.environments[name] = [branch]

    async def set_environment_secret(
        self, repo: str, environment: str, name: str, value: str
    ) -> None:
        self._check_outage()
        r = self._repo(repo)
        if environment not in r.environments:
            raise GitHubError("GitHub answered 404")
        r.environment_secrets.setdefault(environment, {})[name.upper()] = value

    async def list_collaborators(self, repo: str) -> list[GitHubUser]:
        self._check_outage()
        return [
            self._by_id.get(uid) or GitHubUser(login=f"ghost-{uid}", id=uid)
            for uid in self._repo(repo).collaborators
        ]

    async def invite_collaborator(
        self, repo: str, username: str, *, permission: str = "push"
    ) -> InviteResult:
        self._check_outage()
        r, user = self._repo(repo), self._user(username)
        if user.id in r.collaborators:
            r.collaborators[user.id] = permission
            return InviteResult("already_collaborator")
        now = datetime.now(UTC)
        for inv_id, (uid, created) in r.invitations.items():
            if uid == user.id and now - created < INVITATION_TTL:
                return InviteResult("invited", inv_id)
        inv_id = next(self._ids)
        r.invitations[inv_id] = (user.id, now)
        return InviteResult("invited", inv_id)

    def accept(self, repo: str, username: str) -> None:
        """The person accepts their invitation (a test and local-demo control)."""
        r, user = self._repo(repo), self._user(username)
        for inv_id, (uid, _) in list(r.invitations.items()):
            if uid == user.id:
                del r.invitations[inv_id]
                r.collaborators[user.id] = "push"

    async def is_collaborator(self, repo: str, username: str) -> bool:
        self._check_outage()
        user = self._find(username)
        return user is not None and user.id in self._repo(repo).collaborators

    async def list_invitations(self, repo: str) -> list[RepoInvitation]:
        self._check_outage()
        now = datetime.now(UTC)
        out = []
        for inv_id, (uid, created) in self._repo(repo).invitations.items():
            user = self._by_id.get(uid)
            out.append(
                RepoInvitation(
                    id=inv_id,
                    invitee_login=user.login if user else None,
                    invitee_id=uid,
                    expired=now - created >= INVITATION_TTL,
                    created_at=created,
                )
            )
        return out

    async def cancel_invitation(self, repo: str, invitation_id: int) -> None:
        self._check_outage()
        self._repo(repo).invitations.pop(invitation_id, None)

    async def remove_collaborator(self, repo: str, username: str) -> None:
        self._check_outage()
        user = self._find(username)
        if user is not None:
            self._repo(repo).collaborators.pop(user.id, None)

    async def repo_token(self, repo: str, permissions: dict[str, str]) -> ScopedToken:
        self._check_outage()
        self._repo(repo)
        return ScopedToken(
            token=f"fake-scoped-{next(self._ids)}",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )

    # --- after the event (E13.S2) ------------------------------------------------------------

    async def get_repo_by_id(self, repo_id: int) -> RepoRef | None:
        self._check_outage()
        return next((r.ref for r in self.repos.values() if r.ref.id == repo_id), None)

    async def get_repo_at(self, owner: str, name: str) -> RepoRef | None:
        self._check_outage()
        if owner.lower() == self.org.lower():
            return await self.get_repo(name)
        return next(
            (
                t.ref
                for t in self.transferred.values()
                if t.ref.owner.lower() == owner.lower() and t.ref.name.lower() == name.lower()
            ),
            None,
        )

    async def set_archived(self, repo: str, archived: bool) -> RepoRef:
        self._check_outage()
        r = self._repo(repo)
        r.ref = replace(r.ref, archived=archived, created=False)
        return r.ref

    async def transfer_repo(self, repo: str, new_owner: str) -> RepoRef:
        self._check_outage()
        r = self._repo(repo)
        user = self._find(new_owner)
        if user is None:
            raise RepoTransferRefusedError("GitHub refused the transfer: no such account")
        if any(
            t.ref.owner.lower() == user.login.lower() and t.ref.name.lower() == repo.lower()
            for t in self.transferred.values()
        ):
            raise RepoTransferRefusedError("GitHub refused the transfer: name already exists")
        self.pending_transfers[r.ref.id] = user.login
        original = r.ref
        if not self.transfers_need_acceptance:
            self.accept_transfer(r.ref.id)
        return replace(original, created=False)

    def accept_transfer(self, repo_id: int) -> None:
        """The new owner accepts (a test control); the repository leaves the org."""
        login = self.pending_transfers.pop(repo_id)
        key, r = next((k, r) for k, r in self.repos.items() if r.ref.id == repo_id)
        del self.repos[key]
        url = f"https://github.local/{login}/{r.ref.name}"
        r.ref = replace(r.ref, owner=login, html_url=url, clone_url=f"{url}.git")
        self.transferred[repo_id] = r

    # --- deploy runs (E10.S2) ------------------------------------------------------------

    def add_run(
        self, repo: str, run_id: int, attempt: int, jobs: list[tuple[WorkflowJob, str]]
    ) -> None:
        """A test control: an Actions run's jobs and each job's log."""
        r = self._repo(repo)
        r.runs[(run_id, attempt)] = [job for job, _ in jobs]
        r.job_logs.update({job.id: log for job, log in jobs})

    async def list_run_jobs(self, repo: str, run_id: int, attempt: int) -> list[WorkflowJob]:
        self._check_outage()
        r = self.repos.get(repo.lower())
        return list(r.runs.get((run_id, attempt), [])) if r is not None else []

    async def job_log_tail(self, repo: str, job_id: int, max_bytes: int) -> str:
        self._check_outage()
        r = self.repos.get(repo.lower())
        if r is None:
            return ""
        return r.job_logs.get(job_id, "").encode()[-max_bytes:].decode("utf-8", errors="replace")


class UnconfiguredGitHubClient:
    """``GitHubClient`` for a server without the GitHub App: GitHub is never available."""

    @property
    def mode(self) -> Literal["unconfigured"]:
        return "unconfigured"

    async def get_user(self, username: str) -> GitHubUser | None:
        raise _not_set_up()

    async def get_user_by_id(self, user_id: int) -> GitHubUser | None:
        raise _not_set_up()

    async def get_repo(self, name: str) -> RepoRef | None:
        raise _not_set_up()

    async def create_repo_from_template(
        self, name: str, *, template: str, description: str = "", private: bool = True
    ) -> RepoRef:
        raise _not_set_up()

    async def wait_until_populated(
        self, name: str, *, max_wait: float = 60.0, interval: float = 1.0
    ) -> str:
        raise _not_set_up()

    async def set_actions_secret(self, repo: str, name: str, value: str) -> None:
        raise _not_set_up()

    async def set_actions_variable(self, repo: str, name: str, value: str) -> None:
        raise _not_set_up()

    async def delete_actions_secret(self, repo: str, name: str) -> None:
        raise _not_set_up()

    async def delete_actions_variable(self, repo: str, name: str) -> None:
        raise _not_set_up()

    async def ensure_environment(self, repo: str, name: str, *, branch: str) -> None:
        raise _not_set_up()

    async def set_environment_secret(
        self, repo: str, environment: str, name: str, value: str
    ) -> None:
        raise _not_set_up()

    async def list_collaborators(self, repo: str) -> list[GitHubUser]:
        raise _not_set_up()

    async def invite_collaborator(
        self, repo: str, username: str, *, permission: str = "push"
    ) -> InviteResult:
        raise _not_set_up()

    async def is_collaborator(self, repo: str, username: str) -> bool:
        raise _not_set_up()

    async def list_invitations(self, repo: str) -> list[RepoInvitation]:
        raise _not_set_up()

    async def cancel_invitation(self, repo: str, invitation_id: int) -> None:
        raise _not_set_up()

    async def remove_collaborator(self, repo: str, username: str) -> None:
        raise _not_set_up()

    async def repo_token(self, repo: str, permissions: dict[str, str]) -> ScopedToken:
        raise _not_set_up()

    async def get_repo_by_id(self, repo_id: int) -> RepoRef | None:
        raise _not_set_up()

    async def get_repo_at(self, owner: str, name: str) -> RepoRef | None:
        raise _not_set_up()

    async def set_archived(self, repo: str, archived: bool) -> RepoRef:
        raise _not_set_up()

    async def transfer_repo(self, repo: str, new_owner: str) -> RepoRef:
        raise _not_set_up()

    async def list_run_jobs(self, repo: str, run_id: int, attempt: int) -> list[WorkflowJob]:
        raise _not_set_up()

    async def job_log_tail(self, repo: str, job_id: int, max_bytes: int) -> str:
        raise _not_set_up()


def _not_set_up() -> GitHubUnavailableError:
    return GitHubUnavailableError("the GitHub App isn't set up on this server")
