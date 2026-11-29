"""team close policy: closes, steps, download links (E13.S2, D-10, CLS-02)

* ``team_closes``: one per team at its event's close (when the event ended, the repository,
  app and database as they were, the leader's transfer and its notice, and what became of
  them). It outlives its team, event and environment (``SET NULL``) so what is still out
  there can be cleaned up.
* ``team_close_steps``: the close policy's steps per team (archive, transfer, offer end,
  database copy, app removal, database drop), each with its due time, attempts and outcome.
* ``team_close_downloads``: expiring links to a team's database copy, one per member and
  request; only the token's SHA-256 is stored.

Rows cascade with their team, event or environment; a download link goes with its person.
The app role gets SELECT/INSERT/UPDATE/DELETE on the new tables through the default
privileges set by ``14fda444b7f8``. Downgrading drops the tables: the audit log keeps the
history, and nothing on GitHub, the cluster or the teams server is touched.

Revision ID: e1b59199630e
Revises: 7d3e5a91c0b2
Create Date: 2026-11-29 14:57:45.069831+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e1b59199630e"
down_revision: str | Sequence[str] | None = "7d3e5a91c0b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "team_closes",
        sa.Column("team_id", sa.Uuid(), nullable=True),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("environment_id", sa.Uuid(), nullable=True),
        sa.Column("closure_id", sa.Uuid(), nullable=True),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("repo_github_id", sa.BigInteger(), nullable=True),
        sa.Column("repo_full_name", sa.String(length=160), nullable=True),
        sa.Column("repo_html_url", sa.String(length=300), nullable=True),
        sa.Column(
            "repo_archived_by_close", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("app_url", sa.String(length=300), nullable=True),
        sa.Column("transfer_to_github_id", sa.BigInteger(), nullable=True),
        sa.Column("transfer_to_login", sa.String(length=39), nullable=True),
        sa.Column("transfer_requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("transfer_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transfer_notice_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transfer_cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transfer_cancelled_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("transfer_asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transferred_url", sa.String(length=300), nullable=True),
        sa.Column("dump_key", sa.String(length=300), nullable=True),
        sa.Column("dump_bytes", sa.BigInteger(), nullable=True),
        sa.Column("dump_sha256", sa.String(length=64), nullable=True),
        sa.Column("dumped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dump_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dump_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["closure_id"],
            ["access_closures.id"],
            name=op.f("fk_team_closes_closure_id_access_closures"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            ["team_environments.id"],
            name=op.f("fk_team_closes_environment_id_team_environments"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_team_closes_event_id_events"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_team_closes_team_id_teams"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["transfer_cancelled_by_user_id"],
            ["users.id"],
            name=op.f("fk_team_closes_transfer_cancelled_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["transfer_requested_by_user_id"],
            ["users.id"],
            name=op.f("fk_team_closes_transfer_requested_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_closes")),
        sa.UniqueConstraint("environment_id", name=op.f("uq_team_closes_environment_id")),
        sa.UniqueConstraint("team_id", name=op.f("uq_team_closes_team_id")),
    )
    op.create_index("ix_team_closes_event_id", "team_closes", ["event_id"], unique=False)
    op.create_table(
        "team_close_downloads",
        sa.Column("close_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_sha256", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["close_id"],
            ["team_closes.id"],
            name=op.f("fk_team_close_downloads_close_id_team_closes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_team_close_downloads_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_close_downloads")),
        sa.UniqueConstraint("token_sha256", name=op.f("uq_team_close_downloads_token_sha256")),
    )
    op.create_index(
        "ix_team_close_downloads_expires_at", "team_close_downloads", ["expires_at"], unique=False
    )
    op.create_table(
        "team_close_steps",
        sa.Column("close_id", sa.Uuid(), nullable=False),
        sa.Column("step", sa.String(length=24), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'in_progress', 'retrying', 'waiting', 'succeeded', 'skipped',"
            " 'failed')",
            name=op.f("ck_team_close_steps_known_state"),
        ),
        sa.CheckConstraint(
            "step IN ('repo_archive', 'repo_transfer', 'repo_offer_end', 'database_dump',"
            " 'app_remove', 'database_drop')",
            name=op.f("ck_team_close_steps_known_step"),
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_team_close_steps_attempts_not_negative")),
        sa.ForeignKeyConstraint(
            ["close_id"],
            ["team_closes.id"],
            name=op.f("fk_team_close_steps_close_id_team_closes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_close_steps")),
        sa.UniqueConstraint("close_id", "step", name="uq_team_close_steps_close_step"),
    )
    op.create_index(
        "ix_team_close_steps_state_due", "team_close_steps", ["state", "due_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_team_close_steps_state_due", table_name="team_close_steps")
    op.drop_table("team_close_steps")
    op.drop_index("ix_team_close_downloads_expires_at", table_name="team_close_downloads")
    op.drop_table("team_close_downloads")
    op.drop_index("ix_team_closes_event_id", table_name="team_closes")
    op.drop_table("team_closes")
