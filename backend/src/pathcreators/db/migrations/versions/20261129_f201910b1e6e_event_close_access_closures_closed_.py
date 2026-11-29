"""event close: access closures, closed tokens, close reminders (E13.S1)

* ``access_closures``: one row per close of an event's AI window, unique on
  ``(event_id, window_closes_at)`` so the close job handles each close once.
* ``closed_builder_tokens``: the builder tokens a close revoked, so the gateways keep
  answering "event closed" for them (and "sign in again" once the window is extended).
* ``event_close_reminders``: the T-24 h / T-1 h reminder log, unique per event, person,
  reminder and closing time (never twice for the same time).
* ``builder_tokens``: a new revoked reason, ``event_closed``, and an index on ``event_id``
  (the close job and its sweep look tokens up by event). No backfill is needed: the close job
  arrives in this same migration, so no token was revoked by a close before it.

Rows cascade with their event, team, person or token. The app role gets
SELECT/INSERT/UPDATE/DELETE on the new tables through the default privileges set by
``14fda444b7f8``. Downgrading drops the tables: the audit log keeps the history. It turns
``event_closed`` revocations into ``admin`` ones first, so the old reason list still holds.

Revision ID: f201910b1e6e
Revises: dd4b0efa0b54
Create Date: 2026-11-29 12:15:49.608686+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f201910b1e6e"
down_revision: str | Sequence[str] | None = "dd4b0efa0b54"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASONS = [
    "signed_out",
    "replaced",
    "team_rejected",
    "team_withdrawn",
    "member_left",
    "member_removed",
    "no_longer_builder",
    "admin",
]
"""``builder_tokens.revoked_reason`` before this migration (``d1ad099652e9``)."""


def upgrade() -> None:
    op.create_table(
        "access_closures",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("window_closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("early", sa.Boolean(), nullable=False),
        sa.Column(
            "closed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("tokens_revoked", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_access_closures_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_closures")),
        sa.UniqueConstraint("event_id", "window_closes_at", name="uq_access_closures_once"),
    )
    op.create_table(
        "event_close_reminders",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("hours_before", sa.Integer(), nullable=False),
        sa.Column("window_closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('sending', 'sent')", name=op.f("ck_event_close_reminders_known_status")
        ),
        sa.CheckConstraint(
            "hours_before IN (24, 1)", name=op.f("ck_event_close_reminders_known_reminder")
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_event_close_reminders_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_event_close_reminders_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_event_close_reminders_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_close_reminders")),
        sa.UniqueConstraint(
            "event_id",
            "user_id",
            "hours_before",
            "window_closes_at",
            name="uq_event_close_reminders_once",
        ),
    )
    op.create_index(
        "ix_event_close_reminders_team_id", "event_close_reminders", ["team_id"], unique=False
    )
    op.create_table(
        "closed_builder_tokens",
        sa.Column("token_id", sa.Uuid(), nullable=False),
        sa.Column("closure_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["closure_id"],
            ["access_closures.id"],
            name=op.f("fk_closed_builder_tokens_closure_id_access_closures"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["token_id"],
            ["builder_tokens.id"],
            name=op.f("fk_closed_builder_tokens_token_id_builder_tokens"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_id", name=op.f("pk_closed_builder_tokens")),
    )
    op.create_index(
        "ix_closed_builder_tokens_closure_id", "closed_builder_tokens", ["closure_id"], unique=False
    )
    op.create_index("ix_builder_tokens_event_id", "builder_tokens", ["event_id"], unique=False)
    op.drop_constraint(op.f("ck_builder_tokens_known_revoked_reason"), "builder_tokens", "check")
    op.create_check_constraint(
        op.f("ck_builder_tokens_known_revoked_reason"),
        "builder_tokens",
        f"revoked_reason IN ({', '.join(repr(r) for r in [*REASONS, 'event_closed'])})",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE builder_tokens SET revoked_reason = 'admin' WHERE revoked_reason = 'event_closed'"
    )
    op.drop_constraint(op.f("ck_builder_tokens_known_revoked_reason"), "builder_tokens", "check")
    op.create_check_constraint(
        op.f("ck_builder_tokens_known_revoked_reason"),
        "builder_tokens",
        f"revoked_reason IN ({', '.join(repr(r) for r in REASONS)})",
    )
    op.drop_index("ix_builder_tokens_event_id", table_name="builder_tokens")
    op.drop_index("ix_closed_builder_tokens_closure_id", table_name="closed_builder_tokens")
    op.drop_table("closed_builder_tokens")
    op.drop_index("ix_event_close_reminders_team_id", table_name="event_close_reminders")
    op.drop_table("event_close_reminders")
    op.drop_table("access_closures")
