"""Intake tables (requirements §9 ``Intake``; INT-01, INT-03).

* ``intakes``: one row per membership, created by the member's first save. Leaving or being
  removed from a team deletes the membership and, with it, the intake (the answers belong to
  that team membership, and personal data shouldn't outlive it).
* ``team_projects``: the leader's description of what the team plans to build (INT-03). The
  requirements put ``project_summary`` on ``Team``; it lives in its own one-to-one table so the
  intake zone owns it without changing the teams tables.

``device_os`` holds an option id from the device matrix (``devices.yaml``). It is not
constrained in the database: the matrix is configuration and can change, and an id that has
since been removed reads as "not on the list any more" rather than breaking the row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

# intakes.membership_id references memberships.id: load the teams tables wherever these are used.
import pathcreators.domain.teams.models  # noqa: F401
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

NEEDS_MAX_LENGTH = 1000
PROJECT_SUMMARY_MAX_LENGTH = 2000
DEVICE_ID_MAX_LENGTH = 64


class SkillLevel(StrEnum):
    """INT-01: never built / some experience / experienced."""

    NEVER_BUILT = "never_built"
    SOME_EXPERIENCE = "some_experience"
    EXPERIENCED = "experienced"


class IntakeRole(StrEnum):
    """INT-01: what someone would like to work on. Several may apply."""

    DESIGN = "design"
    FRONT_END = "front_end"
    BACK_END = "back_end"
    CONTENT = "content"
    OTHER = "other"


def _sql_list(values: type[StrEnum]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


class Intake(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "intakes"
    __table_args__ = (
        CheckConstraint(
            f"skill_level IS NULL OR skill_level IN ({_sql_list(SkillLevel)})",
            name="known_skill_level",
        ),
        CheckConstraint(
            f"roles <@ ARRAY[{_sql_list(IntakeRole)}]::varchar[]",
            name="known_roles",
        ),
        CheckConstraint(f"char_length(needs) <= {NEEDS_MAX_LENGTH}", name="needs_length"),
    )

    membership_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("memberships.id", ondelete="CASCADE"), unique=True
    )
    skill_level: Mapped[str | None] = mapped_column(String(32))
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list, server_default="{}")
    device_os: Mapped[str | None] = mapped_column(String(DEVICE_ID_MAX_LENGTH))
    """An option id from the device matrix (``devices.yaml``)."""
    needs: Mapped[str | None] = mapped_column(Text)
    """Support needs, in the member's words. Sensitive: see the package docstring."""


class TeamProject(Base):
    __tablename__ = "team_projects"
    __table_args__ = (
        CheckConstraint(
            f"char_length(summary) <= {PROJECT_SUMMARY_MAX_LENGTH}", name="summary_length"
        ),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True
    )
    summary: Mapped[str] = mapped_column(Text)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
