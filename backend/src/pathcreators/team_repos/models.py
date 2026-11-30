"""Team repositories, who is invited to them, and the GitHub webhook deliveries already handled
(E07.S2, GIT-01 … GIT-06, D-14, ADR-004).

* ``team_repositories``: one per team. The name is reserved here when the leader clicks
  **Create repository** (unique and lower case, so two teams can never claim one name); the
  GitHub id, full name and address are filled in once GitHub created it. The row outlives the
  team environment (a team withdrawn and approved again gets its repository back).
* ``team_repo_collaborators``: one per GitHub account invited to a team repository, keyed by
  GitHub's **numeric user id** (logins can be renamed). Status follows ADR-004: ``pending``
  (invitation open), ``accepted``, ``expired``; ``failed`` when GitHub refused or the person
  declined; ``removed_on_github`` when an org owner took their access away on GitHub;
  ``removing`` while access is taken away from someone who left the team; ``removal_failed``
  when GitHub refused that (retried with backoff, ``retry_at``); ``account_gone`` when the
  verified account no longer exists (terminal: nothing is asked of GitHub until the member gives
  another username). No row means "not invited".
* ``github_webhook_deliveries``: the ``X-GitHub-Delivery`` GUIDs already processed, written in
  the same transaction as the change they caused, so a redelivery is ignored and a delivery that
  failed is processed when it comes again.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams, events, users)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

REPO_NAME_MAX_LENGTH = 60
GITHUB_LOGIN_MAX_LENGTH = 39


SCOPE_ENVIRONMENT = "environment"
SCOPE_REPOSITORY = "repository"
ENVIRONMENTS_UNAVAILABLE = (
    "PathCreators keeps this team's deploy credential (PC_KUBECONFIG) as a repository-wide "
    "secret (PATHCREATORS_GITHUB_ENVIRONMENTS=off, for a GitHub Free org, where private "
    "repositories have no deployment environments), so a workflow on any branch can read it. "
    "It is replaced whenever someone leaves the team, which stops any copy they took, but not "
    "a workflow they added before leaving, which could send out each new one: after someone "
    "leaves, check .github/workflows on every branch. On GitHub Team (free for nonprofits), "
    "set the mode to required to limit it to runs on main."
)
"""The warning for managers and the logs when ``deploy_secret_scope`` is ``repository``."""


class CollaboratorStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    FAILED = "failed"
    REMOVED_ON_GITHUB = "removed_on_github"
    REMOVING = "removing"
    REMOVAL_FAILED = "removal_failed"
    ACCOUNT_GONE = "account_gone"


def _in(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(v.value) for v in values)})"


class TeamRepository(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "team_repositories"
    __table_args__ = (Index("ix_team_repositories_event_id", "event_id"),)

    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), unique=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(REPO_NAME_MAX_LENGTH), unique=True)
    """The repository's name in the org, always lower case (GitHub compares names without case,
    and container image names must be lower case). Changes only if GitHub already had it."""
    github_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    """GitHub's repository id, once created. Webhooks carry it."""
    full_name: Mapped[str | None] = mapped_column(String(160))
    html_url: Mapped[str | None] = mapped_column(String(300))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_on_github_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When the deploy secret and variables were last written (cleared when the team's
    namespace is torn down: its credential died with it)."""
    deploy_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When the token inside ``PC_KUBECONFIG`` expires; renewed before then (ADR-005)."""
    pull_secret_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When the namespace's ``ghcr-pull`` Secret expires, if the registry needs one."""
    last_attempted_name: Mapped[str | None] = mapped_column(String(REPO_NAME_MAX_LENGTH))
    """The name the last creation attempt asked GitHub for (to find an orphan if the leader
    renames after an attempt that created it but didn't record it)."""
    last_attempt_nonce: Mapped[str | None] = mapped_column(String(32))
    """A random value the creation attempt for ``last_attempted_name`` put in the repository's
    description (F-07). An existing copy of the template is adopted only if it carries it:
    otherwise someone else made it, and it may carry collaborators of theirs."""
    orphaned_full_name: Mapped[str | None] = mapped_column(String(160))
    """A repository an earlier attempt made under another name, reported to managers."""
    sync_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Someone joined, left or changed: the sync job looks at this team next."""
    deploy_secret_scope: Mapped[str | None] = mapped_column(String(20))
    """Where ``PC_KUBECONFIG`` was last written: ``environment`` (main-only ``live``) or
    ``repository`` (repository-wide: the org's GitHub plan has no private-repo environments)."""
    deploy_rotation_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Someone left, was removed or changed account (F-03): once their repository access is
    gone, the sync job recreates the namespace's ``deploy`` ServiceAccount, which invalidates
    every token minted for it, and writes a fresh ``PC_KUBECONFIG``."""
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    """The last membership sync's failure, in plain words. Cleared on success."""


class TeamRepoCollaborator(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "team_repo_collaborators"
    __table_args__ = (
        UniqueConstraint(
            "repository_id", "github_user_id", name="uq_team_repo_collaborators_repo_github"
        ),
        CheckConstraint(_in("status", CollaboratorStatus), name="known_status"),
        CheckConstraint("resend_count >= 0", name="resend_count_not_negative"),
        Index("ix_team_repo_collaborators_status", "status"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("team_repositories.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    """The member this account belongs to (from their verified intake)."""
    github_user_id: Mapped[int] = mapped_column(BigInteger)
    github_login: Mapped[str] = mapped_column(String(GITHUB_LOGIN_MAX_LENGTH))
    """The login as last seen (logins change; the id doesn't)."""
    status: Mapped[str] = mapped_column(String(20))
    invitation_id: Mapped[int | None] = mapped_column(BigInteger)
    invited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_login: Mapped[str | None] = mapped_column(String(GITHUB_LOGIN_MAX_LENGTH))
    """Who accepted, as GitHub told us (shown on the team page: nothing proves who owns an
    account, so the team can see who really joined)."""
    auto_invite: Mapped[bool] = mapped_column(Boolean, default=True)
    """False after a decline or an owner's removal on GitHub: only "Resend" invites again."""
    resend_count: Mapped[int] = mapped_column(Integer, default=0)
    resend_window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    """Failed removals in a row (for the backoff)."""
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When a failed removal is tried again."""
    last_error: Mapped[str | None] = mapped_column(Text)


class GitHubWebhookDelivery(Base):
    __tablename__ = "github_webhook_deliveries"

    guid: Mapped[str] = mapped_column(String(64), primary_key=True)
    event: Mapped[str] = mapped_column(String(40))
    action: Mapped[str | None] = mapped_column(String(40))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
