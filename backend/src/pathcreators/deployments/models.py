"""One row per deploy of a team's app (E07.S4, GIT-07): which commit, when, how it ended and
where its log is.

Rows are written only by the deploy-status callback (``service.record_report``), keyed by the
GitHub Actions run (``run_id`` + ``run_attempt``) so a repeated or late report updates the
same row. The commit, the run and the log link come from the run's verified identity token,
never from the request body.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams and events tables)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

MESSAGE_MAX_LENGTH = 200


class DeployStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Deployment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "deployments"
    __table_args__ = (
        UniqueConstraint("team_id", "run_id", "run_attempt", name="uq_deployments_team_run"),
        CheckConstraint("status IN ('in_progress', 'succeeded', 'failed')", name="known_status"),
        CheckConstraint("run_attempt > 0", name="positive_attempt"),
        Index("ix_deployments_team_id_started_at", "team_id", "started_at"),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    repository_github_id: Mapped[int] = mapped_column(BigInteger)
    commit_sha: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[int] = mapped_column(BigInteger)
    run_attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default=DeployStatus.IN_PROGRESS.value)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    log_url: Mapped[str] = mapped_column(String(400))
    """The GitHub Actions run, where the deploy's log is."""
    actor: Mapped[str | None] = mapped_column(String(64))
    """The GitHub login whose push started it."""
    message: Mapped[str | None] = mapped_column(String(MESSAGE_MAX_LENGTH))
    """A short note from the workflow (``cancelled``), shown as text."""


class DeploymentTokenUse(Base):
    """Identity tokens already used for a report (``jti``), until they expire: a token can't be
    replayed, for example to turn a reported failure into a success. Rows past ``expires_at``
    are deleted as new reports arrive."""

    __tablename__ = "deployment_token_uses"
    __table_args__ = (Index("ix_deployment_token_uses_expires_at", "expires_at"),)

    jti: Mapped[str] = mapped_column(String(255), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
