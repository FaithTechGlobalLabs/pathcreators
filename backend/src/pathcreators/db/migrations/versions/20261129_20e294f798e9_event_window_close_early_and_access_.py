"""event window close early and access suspensions (E06.S4)

* ``events.window_closed_early_at``: when a manager closed AI access early (EVT-03). While it
  is set, the window may be shorter than an hour or end before building starts, so the two
  check constraints that say otherwise now allow it; a new one says an early close is exactly
  the closing time, at or after the opening.
* ``access_suspensions``: one row per suspended team (``user_id`` null) or builder per event
  (``(event_id, user_id)``, GW-08). Rows cascade with their event, team and user; a builder's
  row outlives their membership (``membership_id`` is set to null).

The app role gets SELECT/INSERT/UPDATE/DELETE on the new table through the default privileges
set by ``14fda444b7f8``. Downgrading drops the table (current suspensions are lost; the audit
log keeps their history) and fails if an event is still closed early in a way the old
constraints forbid: extend it, or edit its times, first.

Revision ID: 20e294f798e9
Revises: eb2f7810dd76
Create Date: 2026-11-29 10:57:47.841867+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20e294f798e9"
down_revision: str | Sequence[str] | None = "eb2f7810dd76"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "events", sa.Column("window_closed_early_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint(op.f("ck_events_window_open_while_building"), "events", type_="check")
    op.drop_constraint(op.f("ck_events_window_at_least_one_hour"), "events", type_="check")
    op.create_check_constraint(
        op.f("ck_events_window_open_while_building"),
        "events",
        "window_closes_at > build_starts_at OR window_closed_early_at IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_events_window_at_least_one_hour"),
        "events",
        "window_closes_at >= window_opens_at + interval '1 hour'"
        " OR window_closed_early_at IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_events_closed_early_after_opening"),
        "events",
        "window_closed_early_at IS NULL OR (window_closes_at = window_closed_early_at"
        " AND window_closes_at >= window_opens_at)",
    )

    op.create_table(
        "access_suspensions",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("membership_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("suspended_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "suspended_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "membership_id IS NULL OR user_id IS NOT NULL",
            name=op.f("ck_access_suspensions_membership_is_a_builder"),
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_access_suspensions_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["membership_id"],
            ["memberships.id"],
            name=op.f("fk_access_suspensions_membership_id_memberships"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["suspended_by_user_id"],
            ["users.id"],
            name=op.f("fk_access_suspensions_suspended_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_access_suspensions_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_access_suspensions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_suspensions")),
    )
    op.create_index(
        "ix_access_suspensions_event_id", "access_suspensions", ["event_id"], unique=False
    )
    op.create_index(
        "uq_access_suspensions_event_user",
        "access_suspensions",
        ["event_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_index(
        "uq_access_suspensions_team",
        "access_suspensions",
        ["team_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_access_suspensions_team",
        table_name="access_suspensions",
        postgresql_where=sa.text("user_id IS NULL"),
    )
    op.drop_index(
        "uq_access_suspensions_event_user",
        table_name="access_suspensions",
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.drop_index("ix_access_suspensions_event_id", table_name="access_suspensions")
    op.drop_table("access_suspensions")

    op.drop_constraint(op.f("ck_events_closed_early_after_opening"), "events", type_="check")
    op.drop_constraint(op.f("ck_events_window_at_least_one_hour"), "events", type_="check")
    op.drop_constraint(op.f("ck_events_window_open_while_building"), "events", type_="check")
    op.create_check_constraint(
        op.f("ck_events_window_open_while_building"),
        "events",
        "window_closes_at > build_starts_at",
    )
    op.create_check_constraint(
        op.f("ck_events_window_at_least_one_hour"),
        "events",
        "window_closes_at >= window_opens_at + interval '1 hour'",
    )
    op.drop_column("events", "window_closed_early_at")
