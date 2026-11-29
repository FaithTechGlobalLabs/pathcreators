"""design usage counts (E10.S1)

``design_usage``: the design gateway's metering, **counts only** (DES-04, DES-07): one row per
team, builder and tool with searches served, failed and refused and results returned. No
column can hold a query, a result or an image (Mobbin terms cl. 3.2).

The app role gets SELECT/INSERT/UPDATE/DELETE through the default privileges set by
``14fda444b7f8``. Downgrading drops the table and every count.

Revision ID: 7d3e5a91c0b2
Revises: c0573e13a3b1
Create Date: 2026-11-29 17:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d3e5a91c0b2"
down_revision: str | Sequence[str] | None = "c0573e13a3b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "design_usage",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("builder_id", sa.Uuid(), nullable=True),
        sa.Column("tool", sa.String(length=32), nullable=False),
        sa.Column("requests", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("failed", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("refused", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("results", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("first_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["builder_id"],
            ["users.id"],
            name=op.f("fk_design_usage_builder_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_design_usage_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_design_usage_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_design_usage")),
        sa.UniqueConstraint(
            "team_id", "builder_id", "tool", name=op.f("uq_design_usage_team_id_builder_id_tool")
        ),
    )
    op.create_index("ix_design_usage_event_id", "design_usage", ["event_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_design_usage_event_id", table_name="design_usage")
    op.drop_table("design_usage")
