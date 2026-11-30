"""ai usage upstream totals: running per-upstream usage for the routing panel (E14.S6 R-43)

* ``ai_usage_upstream_totals``: per team, upstream and served model, the requests, tokens
  and cost the metering writer has written, added in the same transaction as the usage
  records. The console's routing panel reads these few hundred rows instead of grouping every
  usage record of the event on each 15 s poll.

The upgrade fills it from the existing records. It takes a SHARE lock on
``ai_usage_records`` while it does, so no batch lands between the copy and the commit; a
gateway still running the old code after that writes records without totals until it is
replaced (the migration Job runs just before the rollout), so the panel can undercount the
few seconds of a deploy. **Don't run it mid-event:** while the SHARE lock is held, every
gateway's usage flush waits, so deploy it before an event or after one. Rows cascade with
their team or event. The app role gets SELECT/INSERT/UPDATE/DELETE through the default
privileges set by ``14fda444b7f8``.
Downgrading drops the table; the records are untouched.

Revision ID: 084cb9b140ee
Revises: 5c2e9a7d41b3
Create Date: 2026-11-30 12:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "084cb9b140ee"
down_revision: str | Sequence[str] | None = "5c2e9a7d41b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_usage_upstream_totals",
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("upstream", sa.String(length=64), nullable=False),
        sa.Column("served_model", sa.String(length=100), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("requests", sa.BigInteger(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cache_creation_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cache_read_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_micros", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_ai_usage_upstream_totals_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_ai_usage_upstream_totals_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "team_id", "upstream", "served_model", name=op.f("pk_ai_usage_upstream_totals")
        ),
    )
    op.create_index(
        "ix_ai_usage_upstream_totals_event_id",
        "ai_usage_upstream_totals",
        ["event_id"],
        unique=False,
    )
    op.execute("LOCK TABLE ai_usage_records IN SHARE MODE")
    op.execute(
        """
        INSERT INTO ai_usage_upstream_totals (
            team_id, upstream, served_model, event_id, requests, input_tokens, output_tokens,
            cache_creation_input_tokens, cache_read_input_tokens, cost_micros
        )
        SELECT r.team_id, r.upstream, r.served_model, t.event_id, count(*),
               sum(r.input_tokens), sum(r.output_tokens), sum(r.cache_creation_input_tokens),
               sum(r.cache_read_input_tokens), sum(r.cost_micros)
        FROM ai_usage_records r
        JOIN teams t ON t.id = r.team_id
        WHERE r.upstream <> ''
        GROUP BY r.team_id, r.upstream, r.served_model, t.event_id
        """
    )


def downgrade() -> None:
    op.drop_index("ix_ai_usage_upstream_totals_event_id", table_name="ai_usage_upstream_totals")
    op.drop_table("ai_usage_upstream_totals")
