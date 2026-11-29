"""spend prices (E13.S3)

Adds ``spend_prices``: the cost model's prices that someone changed (COST-01). Keys that have
no row use their estimated default from ``pathcreators/spend/model.py`` (ADR-005, ADR-004), so
nothing is seeded. Who changed a price is in the audit log (``spend.price_set``).

Adds ``spend_event_prices``: the prices an event keeps once its AI access has opened (a price
change freezes them first), so open events' budgets never follow a later price. Rows cascade
with their event.

The app role gets SELECT/INSERT/UPDATE/DELETE on the new table through the default privileges
set by ``14fda444b7f8``. Downgrading drops both tables: every price goes back to its default.

Revision ID: c0573e13a3b1
Revises: c4e12a5b7d90
Create Date: 2026-11-29 12:20:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c0573e13a3b1"
down_revision: str | Sequence[str] | None = "c4e12a5b7d90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "spend_prices",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("confirmed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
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
        sa.CheckConstraint("length(key) BETWEEN 1 AND 64", name=op.f("ck_spend_prices_key_length")),
        sa.CheckConstraint("value >= 0", name=op.f("ck_spend_prices_value_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spend_prices")),
        sa.UniqueConstraint("key", name=op.f("uq_spend_prices_key")),
    )
    op.create_table(
        "spend_event_prices",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("prices", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "frozen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_spend_event_prices_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_spend_event_prices")),
    )


def downgrade() -> None:
    op.drop_table("spend_event_prices")
    op.drop_table("spend_prices")
