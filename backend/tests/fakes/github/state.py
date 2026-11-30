"""In-memory state of the fake GitHub. Pure data and rules, no HTTP."""

from __future__ import annotations

import fnmatch
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from nacl.public import PrivateKey

Permission = Literal["pull", "triage", "push", "maintain", "admin"]
# REST "permission" values -> the legacy names webhooks and invitations use.
LEGACY_PERMISSION = {
    "pull": "read",
    "triage": "triage",
    "push": "write",
    "maintain": "maintain",
    "admin": "admin",
}

# How long GitHub keeps a repository invitation open (docs: "Invitations ... expire after 7 days").
INVITATION_TTL = timedelta(days=7)
INSTALLATION_TOKEN_TTL = timedelta(hours=1)


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def iso(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeError(Exception):
    """A GitHub error response: status, message and (for 422) the errors list."""

    def __init__(
        self,
        status: int,
        message: str,
        errors: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.message = message
        self.errors = errors
        self.headers = headers or {}


UserType = Literal["User", "Organization", "Bot"]


@dataclass
class User:
    login: str
    id: int
    type: UserType = "User"
    name: str | None = None
    created_at: datetime = field(default_factory=now)
    token: str = ""  # the user's personal token, used to accept invitations and for git over HTTP


@dataclass
class App:
    id: int
    slug: str
    name: str
    public_key_pem: str
    webhook_url: str | None
    webhook_secret: str | None
    permissions: dict[str, str]
    events: list[str]


@dataclass
class Installation:
    id: int
    app_id: int
    account: str  # org login
    permissions: dict[str, str]
    events: list[str]
    created_at: datetime = field(default_factory=now)


@dataclass
class Token:
    value: str
    installation_id: int
    expires_at: datetime
    permissions: dict[str, str]
    repositories: list[str] | None = None
    """Repository names the token is limited to (None: every repository)."""


@dataclass
class FakeJob:
    """A job of an Actions run (E10.S2): its steps and its plain-text log."""

    id: int
    run_id: int
    attempt: int
    name: str
    conclusion: str | None
    steps: list[tuple[str, str | None]]
    """(name, conclusion) per step, in order."""
    log: str
    head_sha: str = "0" * 40
    status: str = "completed"


@dataclass
class FakeEnvironment:
    """A deployment environment (F-03): its branch rules and its own secrets, which only a job
    running in it receives."""

    id: int
    name: str
    created_at: datetime = field(default_factory=now)
    protected_branches: bool = False
    custom_branch_policies: bool = False
    branch_policies: dict[int, tuple[str, str]] = field(default_factory=dict)
    """policy id -> (name pattern, ``branch`` or ``tag``)."""
    key: PrivateKey = field(default_factory=PrivateKey.generate)
    key_id: str = field(default_factory=lambda: str(secrets.randbelow(10**18)))
    secrets: dict[str, tuple[str, datetime]] = field(default_factory=dict)

    def allows(self, ref: str) -> bool:
        """Whether a run on ``ref`` may use this environment (GitHub refuses the job if not)."""
        if not (self.protected_branches or self.custom_branch_policies):
            return True
        if self.protected_branches or not ref.startswith("refs/heads/"):
            return False  # branch protection isn't modelled: no branch counts as protected
        branch = ref.removeprefix("refs/heads/")
        return any(
            kind == "branch" and fnmatch.fnmatchcase(branch, pattern)
            for pattern, kind in self.branch_policies.values()
        )


@dataclass
class Repo:
    id: int
    owner: str
    name: str
    private: bool
    description: str | None = None
    is_template: bool = False
    default_branch: str = "main"
    template_full_name: str | None = None
    created_at: datetime = field(default_factory=now)
    pushed_at: datetime = field(default_factory=now)
    # When generated from a template GitHub copies the content asynchronously; until this
    # moment the git repository is empty (commits endpoint answers 409).
    ready_at: float = 0.0
    collaborators: dict[str, Permission] = field(default_factory=dict)
    actions_key: PrivateKey = field(default_factory=PrivateKey.generate)
    actions_key_id: str = field(default_factory=lambda: str(secrets.randbelow(10**18)))
    actions_secrets: dict[str, tuple[str, datetime]] = field(
        default_factory=dict
    )  # name -> (sealed b64, updated)
    actions_variables: dict[str, tuple[str, datetime, datetime]] = field(
        default_factory=dict
    )  # name -> (value, created, updated); plain text, unlike secrets
    environments: dict[str, FakeEnvironment] = field(default_factory=dict)
    invitation_times: list[float] = field(default_factory=list)  # for the 50 / 24 h limit
    runs: dict[tuple[int, int], list[FakeJob]] = field(default_factory=dict)
    """(run id, attempt) -> the run's jobs (E10.S2)."""
    archived: bool = False
    """Read-only for everyone: pushes are refused (GitHub: "This repository was archived so
    it is read-only")."""

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass
class Invitation:
    id: int
    repo: str  # full name
    invitee: str
    inviter: str
    permission: Permission
    created_at: datetime = field(default_factory=now)

    @property
    def expired(self) -> bool:
        return now() - self.created_at >= INVITATION_TTL


@dataclass
class Limits:
    """Limits the fake enforces. Defaults are GitHub's documented values (see ADR-004)."""

    # "You are limited to sending 50 invitations to a repository per 24 hour period."
    invitations_per_repo_per_day: int = 50
    # Installation primary limit: 5,000 requests/hour (more for bigger orgs, up to 12,500).
    requests_per_hour: int = 5000
    # Paid per-seat plans count outside collaborators on private repos as seats. None means
    # unlimited (GitHub Free for organizations). An int simulates a Team plan with that many
    # free seats left. The 422 shape for "no seat" is an assumption (confirm at go-live).
    private_repo_seats: int | None = None
    # Seconds between "generate" and the template content appearing.
    template_copy_delay: float = 0.0
    # Installation token lifetime (GitHub: 1 hour). Tests shorten it to see renewal.
    installation_token_ttl: float = INSTALLATION_TOKEN_TTL.total_seconds()
    # GitHub finishes a transfer asynchronously, and documents that the new owner accepts a
    # transfer between personal accounts; whether an org-to-person transfer waits for them is
    # undocumented (confirm at go-live). True: a transfer waits for ``accept_transfer``.
    transfer_needs_acceptance: bool = False
    # Deployment environments, their branch rules and secrets on private repositories need
    # GitHub Pro, Team or Enterprise; ADR-004 puts team repos in a Free org (F-03). False: the
    # org is on Free and those calls answer 403 "Upgrade to GitHub Pro or make this repository
    # public to enable this feature." (the branch-protection wording; confirm at go-live). A
    # workflow job that names a missing environment still runs and gets the repository's
    # secrets (GitHub creates the environment, with no rules).
    environments_on_private_repos: bool = True


@dataclass
class Fault:
    """An injected error for the next matching requests (rate limits, 5xx)."""

    kind: Literal["primary", "secondary", "server_error", "forbidden", "unprocessable"]
    path_prefix: str = ""
    method: str | None = None
    remaining: int = 1
    retry_after: int = 1


class FakeGitHubState:
    def __init__(self, limits: Limits | None = None) -> None:
        self.limits = limits or Limits()
        self._next_id = 1000
        self.users: dict[str, User] = {}
        self.orgs: dict[str, User] = {}
        self.org_members: dict[str, set[str]] = {}
        self.org_owners: dict[str, set[str]] = {}
        self.app: App | None = None
        self.installations: dict[int, Installation] = {}
        self.tokens: dict[str, Token] = {}
        self.repos: dict[str, Repo] = {}  # full name (lower case) -> repo
        self.invitations: dict[int, Invitation] = {}
        self.pending_transfers: dict[int, str] = {}  # repository id -> new owner's login
        self.faults: list[Fault] = []
        self.request_log: dict[str, list[float]] = {}  # credential -> request times (primary limit)

    # --- ids -----------------------------------------------------------------------------

    def next_id(self) -> int:
        self._next_id += 1
        return self._next_id

    # --- seeding -------------------------------------------------------------------------

    def add_user(self, login: str, *, name: str | None = None, type: UserType = "User") -> User:
        user = User(
            login=login,
            id=self.next_id(),
            type=type,
            name=name,
            token="ghp_" + secrets.token_hex(18),
        )
        self.users[login.lower()] = user
        return user

    def add_org(self, login: str, *, owners: list[str] | None = None) -> User:
        org = User(login=login, id=self.next_id(), type="Organization")
        self.orgs[login.lower()] = org
        self.org_members[login.lower()] = set()
        self.org_owners[login.lower()] = {o.lower() for o in owners or []}
        return org

    def register_app(
        self,
        *,
        app_id: int,
        public_key_pem: str,
        webhook_url: str | None,
        webhook_secret: str | None,
        permissions: dict[str, str],
        events: list[str],
        slug: str = "pathcreators",
        name: str = "PathCreators",
    ) -> App:
        self.app = App(
            app_id,
            slug,
            name,
            public_key_pem,
            webhook_url,
            webhook_secret,
            dict(permissions),
            list(events),
        )
        # The App's bot user, the inviter on invitations it sends.
        self.add_user(f"{slug}[bot]", type="Bot")
        return self.app

    def install_app(self, org: str) -> Installation:
        if self.app is None:
            raise RuntimeError("register_app first")
        inst = Installation(
            self.next_id(),
            self.app.id,
            self.get_org(org).login,
            dict(self.app.permissions),
            list(self.app.events),
        )
        self.installations[inst.id] = inst
        return inst

    def add_repo(
        self,
        owner: str,
        name: str,
        *,
        private: bool = True,
        is_template: bool = False,
        description: str | None = None,
    ) -> Repo:
        key = f"{owner}/{name}".lower()
        if key in self.repos:
            raise FakeError(
                422,
                "Repository creation failed.",
                [
                    {
                        "resource": "Repository",
                        "code": "custom",
                        "field": "name",
                        # Structure as GitHub documents validation errors; text assumed (confirm).
                        "message": "name already exists on this account",
                    }
                ],
            )
        repo = Repo(
            self.next_id(), self.get_org(owner).login, name, private, description, is_template
        )
        self.repos[key] = repo
        return repo

    # --- lookups -------------------------------------------------------------------------

    def get_user(self, login: str) -> User:
        user = self.users.get(login.lower())
        if not user:
            raise FakeError(404, "Not Found")
        return user

    def get_account_by_id(self, account_id: int) -> User:
        for account in (*self.users.values(), *self.orgs.values()):
            if account.id == account_id:
                return account
        raise FakeError(404, "Not Found")

    def rename_user(self, login: str, new_login: str) -> User:
        """A rename keeps the id; the old login stops resolving (GitHub frees it for others)."""
        user = self.get_user(login)
        if new_login.lower() in self.users or new_login.lower() in self.orgs:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "User", "code": "already_exists", "field": "login"}],
            )
        del self.users[user.login.lower()]
        user.login = new_login
        self.users[new_login.lower()] = user
        return user

    def delete_user(self, login: str) -> None:
        user = self.get_user(login)
        del self.users[user.login.lower()]

    def get_org(self, login: str) -> User:
        org = self.orgs.get(login.lower())
        if not org:
            raise FakeError(404, "Not Found")
        return org

    def get_account(self, login: str) -> User:
        """An org or a person: a repository's owner (a person's after a transfer)."""
        account = self.orgs.get(login.lower()) or self.users.get(login.lower())
        if not account:
            raise FakeError(404, "Not Found")
        return account

    def repo_by_id(self, repo_id: int) -> Repo:
        for repo in self.repos.values():
            if repo.id == repo_id:
                return repo
        raise FakeError(404, "Not Found")

    def get_repo(self, owner: str, name: str) -> Repo:
        repo = self.repos.get(f"{owner}/{name}".lower())
        if not repo:
            raise FakeError(404, "Not Found")
        return repo

    def installation_for_org(self, org: str) -> Installation:
        for inst in self.installations.values():
            if inst.account.lower() == org.lower():
                return inst
        raise FakeError(404, "Not Found")

    # --- tokens --------------------------------------------------------------------------

    def issue_installation_token(
        self,
        installation_id: int,
        *,
        repositories: list[str] | None = None,
        permissions: dict[str, str] | None = None,
    ) -> Token:
        """POST /app/installations/{id}/access_tokens, optionally scoped down to some
        repositories and a subset of the installation's permissions (as GitHub allows)."""
        inst = self.installations.get(installation_id)
        if not inst:
            raise FakeError(404, "Not Found")
        granted = dict(inst.permissions)
        if permissions is not None:
            order = {"read": 1, "write": 2, "admin": 3}
            for name, level in permissions.items():
                have = granted.get(name)
                if have is None or order.get(level, 9) > order[have]:
                    raise FakeError(
                        422, "The permissions requested are not granted to this installation."
                    )
            granted = dict(permissions)
        if repositories is not None:
            for name in repositories:
                self.get_repo(inst.account, name)  # 404 for a repository it can't see
        tok = Token(
            "ghs_" + secrets.token_hex(18),
            inst.id,
            now() + timedelta(seconds=self.limits.installation_token_ttl),
            granted,
            list(repositories) if repositories is not None else None,
        )
        self.tokens[tok.value] = tok
        return tok

    def token(self, value: str) -> Token | None:
        tok = self.tokens.get(value)
        if tok and tok.expires_at > now():
            return tok
        return None

    def user_by_token(self, value: str) -> User | None:
        for user in self.users.values():
            if user.token and secrets.compare_digest(user.token, value):
                return user
        return None

    # --- collaborators and invitations ---------------------------------------------------

    def pending_invitation(self, repo: Repo, login: str) -> Invitation | None:
        for inv in self.invitations.values():
            if (
                inv.repo == repo.full_name
                and inv.invitee.lower() == login.lower()
                and not inv.expired
            ):
                return inv
        return None

    def _seats_in_use(self) -> int:
        """Outside collaborators on private repos (pending invitations included), counted once."""
        logins = set()
        for repo in self.repos.values():
            if not repo.private:
                continue
            members = self.org_members.get(repo.owner.lower(), set()) | self.org_owners.get(
                repo.owner.lower(), set()
            )
            logins |= {c for c in repo.collaborators if c not in members}
        for inv in self.invitations.values():
            if not inv.expired:
                logins.add(inv.invitee.lower())
        return len(logins)

    def add_collaborator(
        self, repo: Repo, login: str, permission: Permission, inviter: str
    ) -> Invitation | None:
        """PUT .../collaborators/{username}. Returns the invitation, or None (204) if already in."""
        user = self.get_user(login)
        if user.type != "User":
            raise FakeError(
                422,
                "Validation Failed",
                [
                    {
                        "resource": "Repository",
                        "code": "custom",
                        "field": "username",
                        "message": f"{user.login} is not a user",
                    }
                ],
            )
        key = user.login.lower()
        if key in repo.collaborators:
            repo.collaborators[key] = permission
            return None
        existing = self.pending_invitation(repo, key)
        if existing:
            existing.permission = permission
            return existing
        cutoff = time.time() - 86400
        repo.invitation_times = [t for t in repo.invitation_times if t > cutoff]
        if len(repo.invitation_times) >= self.limits.invitations_per_repo_per_day:
            # Status and text are undocumented; the client keys on 422 + "limit" (confirm).
            raise FakeError(
                422,
                "Validation Failed",
                [
                    {
                        "resource": "Repository",
                        "code": "custom",
                        "message": "You have exceeded the limit of 50 invitations per repository "
                        "per 24 hours.",
                    }
                ],
            )
        if (
            repo.private
            and self.limits.private_repo_seats is not None
            and self._seats_in_use() >= self.limits.private_repo_seats
        ):
            raise FakeError(
                422,
                "Validation Failed",
                [
                    {
                        "resource": "Repository",
                        "code": "custom",
                        "message": "You must purchase at least one more seat to add this user "
                        "as a collaborator.",
                    }
                ],
            )
        repo.invitation_times.append(time.time())
        inv = Invitation(self.next_id(), repo.full_name, user.login, inviter, permission)
        self.invitations[inv.id] = inv
        return inv

    def accept_invitation(self, invitation_id: int, user: User) -> tuple[Repo, Invitation]:
        inv = self.invitations.get(invitation_id)
        if not inv or inv.invitee.lower() != user.login.lower():
            raise FakeError(404, "Not Found")
        if inv.expired:
            # Assumed status for an expired invitation; the client never relies on it.
            raise FakeError(404, "Not Found")
        owner, name = inv.repo.split("/", 1)
        repo = self.get_repo(owner, name)
        repo.collaborators[user.login.lower()] = inv.permission
        del self.invitations[inv.id]
        return repo, inv

    def remove_collaborator(self, repo: Repo, login: str) -> bool:
        return repo.collaborators.pop(login.lower(), None) is not None

    # --- transfers (POST /repos/{owner}/{repo}/transfer) ----------------------------------

    def request_transfer(self, repo: Repo, new_owner: str) -> None:
        """Start moving ``repo`` to ``new_owner`` (a person). 422 when that account already
        has a repository with the name. Done at once, or on ``accept_transfer`` when the
        limits say the new owner must accept."""
        account = self.users.get(new_owner.lower())
        if account is None or account.type != "User":
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Repository", "code": "invalid", "field": "new_owner"}],
            )
        if f"{account.login}/{repo.name}".lower() in self.repos:
            raise FakeError(
                422,
                "Validation Failed",
                [
                    {
                        "resource": "Repository",
                        "code": "custom",
                        "field": "name",
                        # Structure as GitHub documents validation errors; text assumed.
                        "message": f"{account.login} already has a repository named {repo.name}",
                    }
                ],
            )
        self.pending_transfers[repo.id] = account.login
        if not self.limits.transfer_needs_acceptance:
            self.accept_transfer(repo.id)

    def accept_transfer(self, repo_id: int) -> Repo:
        """The transfer completes: the repository belongs to the person now. As GitHub
        documents, read-only collaborators don't come along (a personal repository can't have
        them); open invitations are dropped; the new owner stops being a collaborator."""
        login = self.pending_transfers.pop(repo_id)
        repo = self.repo_by_id(repo_id)
        old_full = repo.full_name
        del self.repos[old_full.lower()]
        repo.owner = self.get_user(login).login
        repo.collaborators = {
            who: perm
            for who, perm in repo.collaborators.items()
            if perm not in ("pull", "triage") and who != login.lower()
        }
        for inv_id in [i.id for i in self.invitations.values() if i.repo == old_full]:
            del self.invitations[inv_id]
        self.repos[repo.full_name.lower()] = repo
        return repo

    def can_access(self, repo: Repo, login: str, *, write: bool) -> bool:
        key = login.lower()
        if key == repo.owner.lower():
            return True
        if key in self.org_owners.get(repo.owner.lower(), set()):
            return True
        perm = repo.collaborators.get(key)
        if perm is None:
            return not repo.private and not write
        return perm in ("push", "maintain", "admin") if write else True

    # --- faults and rate limits ----------------------------------------------------------

    def take_fault(self, method: str, path: str) -> Fault | None:
        for fault in self.faults:
            if (
                fault.remaining > 0
                and path.startswith(fault.path_prefix)
                and fault.method in (None, method)
            ):
                fault.remaining -= 1
                if fault.remaining == 0:
                    self.faults.remove(fault)
                return fault
        return None

    def count_request(self, credential: str) -> tuple[int, int, int, bool]:
        """Record a request; returns (limit, remaining, reset epoch, exceeded) for the hour."""
        nowf = time.time()
        log = [t for t in self.request_log.get(credential, []) if t > nowf - 3600]
        log.append(nowf)
        self.request_log[credential] = log
        reset = int((log[0] if log else nowf) + 3600)
        remaining = max(0, self.limits.requests_per_hour - len(log))
        return (
            self.limits.requests_per_hour,
            remaining,
            reset,
            len(log) > self.limits.requests_per_hour,
        )
