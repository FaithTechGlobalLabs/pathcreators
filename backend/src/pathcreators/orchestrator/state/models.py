"""TeamEnvironment and its parts (requirements §9 ``TeamEnvironment``, §6.2, PROV-01 … PROV-04).

* ``team_environments``: one row per approved team. Its ``state`` follows §6.2
  (``machine.py``), its names are worked out once (``names.py``) and never change, and the
  database-size columns are what the size job last saw (DATA-03).
* ``team_environment_parts``: one row per part the orchestrator provisions (``namespace``,
  ``database``; later stories add ``quotas`` and ``repo``). While a withdrawn or rejected
  team's environment is removed, the same rows track each part's teardown (``details.teardown``)
  and are deleted as each part is gone. Each part retries on its own with
  backoff, so the console shows exactly which part is stuck, and a person can retry or
  re-provision just that part (PROV-03).

The desired state lives here, in the platform database (implementation-plan principle 3);
the reconcilers move the cluster and the teams database server towards it, idempotently.
Rows are deleted only once the cluster and the teams server no longer hold the team's
objects (pre-event removal, ``engine.py``); the foreign keys to ``teams`` and ``events`` are
``RESTRICT``, so neither can be deleted while an environment exists.

After the event (E13.S2): ``team_closes`` (one per team), ``team_close_steps`` (what the close
policy does, each step retried on its own like a part) and ``team_close_downloads`` (expiring
links to the database copy). The environment row stays, ``Archived``, with the history.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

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
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models
import pathcreators.gateway.window.models  # noqa: F401  (access_closures)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey
from pathcreators.orchestrator.state.machine import EnvState, PartState

ERROR_MAX_LENGTH = 1000


def _in(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(v.value) for v in values)})"


class DatabaseSizeState(StrEnum):
    """What the size job last did to the team's database (ADR-005, DATA-03)."""

    UNKNOWN = "unknown"
    OK = "ok"
    NEAR_LIMIT = "near_limit"
    """80 % of the limit: flagged on the console."""
    READ_ONLY = "read_only"
    """100 %: ``default_transaction_read_only`` on, writes fail with a clear error."""
    STOPPED = "stopped"
    """120 %: the role's connection limit is 0."""
    CLEANUP = "cleanup"
    """A cleanup window is open: unlocked, the size job leaves it alone until it ends."""


class TeamEnvironment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "team_environments"
    __table_args__ = (
        CheckConstraint(_in("state", EnvState), name="known_state"),
        CheckConstraint(_in("database_size_state", DatabaseSizeState), name="known_size_state"),
        CheckConstraint(
            "database_size_limit_mb IS NULL OR database_size_limit_mb > 0",
            name="positive_size_limit",
        ),
        CheckConstraint(
            "database_maintenance_action IS NULL"
            " OR database_maintenance_action IN ('cleanup', 'compact', 'end', 'check')",
            name="known_maintenance_action",
        ),
        Index("ix_team_environments_event_id_state", "event_id", "state"),
        # One team per web address within an event (E07.S4); the reconciler claims app_host
        # first and takes a numbered team label on a collision.
        UniqueConstraint("event_id", "app_host", name="uq_team_environments_event_app_host"),
        UniqueConstraint("event_id", "app_url", name="uq_team_environments_event_app_url"),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), unique=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="RESTRICT"))
    state: Mapped[str] = mapped_column(String(24), default=EnvState.APPROVED.value)
    namespace: Mapped[str] = mapped_column(String(63), unique=True)
    database_name: Mapped[str] = mapped_column(String(63), unique=True)
    """The team's database on the teams server; its login role has the same name."""
    db_secret_ref: Mapped[str | None] = mapped_column(String(160))
    """``<namespace>/<secret>`` holding the connection details, once written."""
    last_error: Mapped[str | None] = mapped_column(Text)
    """The latest failure in words a person can act on (PROV-02). Cleared on success."""

    # Filled in by later stories (E07.S2 repository, E07.S4 app URL); part of §9 already.
    repo_url: Mapped[str | None] = mapped_column(String(300))
    repo_created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    repo_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    app_url: Mapped[str | None] = mapped_column(String(300))
    """The team's public address, set by the ``web_address`` part once the Gateway serves it."""
    app_host: Mapped[str | None] = mapped_column(String(253))
    """The hostname the ``web_address`` part claimed for the team (``<team>.<event
    slug>.apps.<zone>``), unique within the event. Kept across retries; the repository's
    ``PC_APP_HOST``."""

    database_size_limit_mb: Mapped[int | None] = mapped_column(Integer)
    """This team's limit, if not the default (``teams_database_size_limit_mb``)."""
    database_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    database_size_state: Mapped[str] = mapped_column(
        String(16), default=DatabaseSizeState.UNKNOWN.value
    )
    database_size_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    database_cleanup_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    database_maintenance_action: Mapped[str | None] = mapped_column(String(16))
    """A maintenance action a person asked for (cleanup, compact, end, check). The API only
    records it; the worker runs it under the team's lock and clears it."""
    database_maintenance_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    database_maintenance_error: Mapped[str | None] = mapped_column(Text)
    """Why the last maintenance action failed, in plain words; cleared on the next success."""


class TeamEnvironmentPart(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "team_environment_parts"
    __table_args__ = (
        UniqueConstraint("environment_id", "part", name="uq_team_environment_parts_env_part"),
        CheckConstraint(_in("state", PartState), name="known_state"),
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        Index("ix_team_environment_parts_state_next", "state", "next_attempt_at"),
    )

    environment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("team_environments.id", ondelete="CASCADE")
    )
    part: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16), default=PartState.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    """Failed attempts since the part was last queued by a person or succeeded."""
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    succeeded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    """What the part produced, for the console: names and references, never secret values."""


# --- after the event: the close policy (E13.S2, D-10, CLS-02) ---------------------------------


class CloseStep(StrEnum):
    """What the close policy does to a team's work (``framework/close.py``)."""

    REPO_ARCHIVE = "repo_archive"
    """At the close: the repository becomes read-only (archived) in the org."""
    REPO_TRANSFER = "repo_transfer"
    """Only when the leader asks, within the offer: the repository moves to their account."""
    REPO_OFFER_END = "repo_offer_end"
    """The transfer offer ends: a repository still in the org stays there, archived."""
    DATABASE_DUMP = "database_dump"
    """At the close (and again once the app is gone): a copy of the database to download."""
    APP_REMOVE = "app_remove"
    """After the keep period: the namespace (workloads, route, everything in it) goes."""
    DATABASE_DROP = "database_drop"
    """After the keep period: the database and its role go, and so does the copy."""


class CloseStepState(StrEnum):
    PENDING = "pending"
    """Waiting for ``due_at``, or queued again."""
    IN_PROGRESS = "in_progress"
    RETRYING = "retrying"
    """The last attempt failed; another one is scheduled (``next_attempt_at``)."""
    WAITING = "waiting"
    """Waiting on something outside (GitHub finishing a transfer, another step); looks again
    at ``next_attempt_at``. Not a failure."""
    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    """Nothing to do (no repository, no database...), or the leader's transfer wasn't
    accepted in time. ``details.reason`` says which."""
    FAILED = "failed"
    """Gave up after the automatic retries. Waits for a person (the close report)."""


CLOSE_STEP_DONE = frozenset({CloseStepState.SUCCEEDED.value, CloseStepState.SKIPPED.value})


class TeamClose(UUIDPrimaryKey, Timestamps, Base):
    """One per team at an event's close: when the event ended (the policy's periods count from
    there), what the repository, app and database were, and what became of them. The steps
    are ``team_close_steps``. A team withdrawn before the close but with a repository on
    GitHub gets one too, without an environment (only its repository is archived).

    The row outlives its team, event and environment (``SET NULL``): it is the record of what
    is still out there (a database copy, a repository) so it can be cleaned up afterwards."""

    __tablename__ = "team_closes"
    __table_args__ = (Index("ix_team_closes_event_id", "event_id"),)

    team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), unique=True
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"))
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("team_environments.id", ondelete="SET NULL"), unique=True
    )
    closure_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("access_closures.id", ondelete="SET NULL")
    )
    """The cut-off (E13.S1) this close follows. A later close of a reopened event replaces
    it, and the periods count from the new one."""
    closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """When the event ended (``events.ends_at``, or the AI window's close if later): the
    periods (D-10) count from here, as the close reminders say ("after the event")."""

    repo_github_id: Mapped[int | None] = mapped_column(BigInteger)
    repo_full_name: Mapped[str | None] = mapped_column(String(160))
    repo_html_url: Mapped[str | None] = mapped_column(String(300))
    repo_archived_by_close: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    """The close archived the repository (it wasn't before): un-archived if the event is
    reopened, archived again at the next close."""
    app_url: Mapped[str | None] = mapped_column(String(300))
    """The app's public address at the close, for the report once it is gone."""

    transfer_to_github_id: Mapped[int | None] = mapped_column(BigInteger)
    """The requesting leader's own verified GitHub account (its id: logins change)."""
    transfer_to_login: Mapped[str | None] = mapped_column(String(39))
    """That account's login as last seen."""
    transfer_requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    transfer_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transfer_notice_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Every member was told; until then any member or the event's managers may cancel, and
    only then does the transfer run."""
    transfer_cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transfer_cancelled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    transfer_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """GitHub accepted our transfer request (202) for this target: written the moment it
    answers, so a repository that then leaves the org is known to be the transfer."""
    transferred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transferred_url: Mapped[str | None] = mapped_column(String(300))

    dump_key: Mapped[str | None] = mapped_column(String(300))
    """Where the encrypted database copy is in the dump store (never a URL: downloads go
    through an authenticated, single-use, expiring link)."""
    dump_bytes: Mapped[int | None] = mapped_column(BigInteger)
    """The copy's size before encryption (what a download delivers)."""
    dump_sha256: Mapped[str | None] = mapped_column(String(64))
    dumped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dump_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """The stored copy opened and ``pg_restore --list`` read it. The database is never
    dropped without this."""
    dump_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Every step done: the environment is ``Archived``."""


class TeamCloseStep(UUIDPrimaryKey, Timestamps, Base):
    """One close-policy step of one team: due when, tried how often, with what outcome."""

    __tablename__ = "team_close_steps"
    __table_args__ = (
        UniqueConstraint("close_id", "step", name="uq_team_close_steps_close_step"),
        CheckConstraint(_in("step", CloseStep), name="known_step"),
        CheckConstraint(_in("state", CloseStepState), name="known_state"),
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        Index("ix_team_close_steps_state_due", "state", "due_at"),
    )

    close_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("team_closes.id", ondelete="CASCADE"))
    step: Mapped[str] = mapped_column(String(24))
    state: Mapped[str] = mapped_column(String(16), default=CloseStepState.PENDING.value)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    """What the step did, for the report: names and outcomes, never secret values."""


class TeamCloseDownload(UUIDPrimaryKey, Base):
    """An expiring download link for a team's database copy, made for one signed-in member.
    Only the token's SHA-256 is kept; the link works for that person, while they are still a
    member, until ``expires_at``."""

    __tablename__ = "team_close_downloads"
    __table_args__ = (Index("ix_team_close_downloads_expires_at", "expires_at"),)

    close_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("team_closes.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
