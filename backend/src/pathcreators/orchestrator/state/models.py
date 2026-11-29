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
``RESTRICT``, so neither can be deleted while an environment exists. Post-event close is E13.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams and events tables)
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
