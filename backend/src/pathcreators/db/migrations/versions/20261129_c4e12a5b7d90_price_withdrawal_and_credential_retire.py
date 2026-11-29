"""price withdrawal and credential retirement (E12.S4)

* ``model_prices.withdrawn_at``: a scheduled price withdrawn by an admin is marked, never
  deleted, so every usage record's ``price_ref`` still resolves. The unique (model, upstream,
  effective_from) rule now holds for live rows only (a partial unique index), so a withdrawn
  slot can be used again.
* ``org_credentials.retired_at``: a retired credential is never opened until restored.

Downgrading deletes withdrawn price rows (they were never charged) and forgets retirements.

Revision ID: c4e12a5b7d90
Revises: 1d0d066477ad
Create Date: 2026-11-29 15:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e12a5b7d90"
down_revision: str | Sequence[str] | None = "1d0d066477ad"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_prices", sa.Column("withdrawn_at", sa.DateTime(timezone=True)))
    op.drop_constraint(
        op.f("uq_model_prices_model_upstream_effective_from"), "model_prices", type_="unique"
    )
    op.create_index(
        "uq_model_prices_live_model_upstream_effective_from",
        "model_prices",
        ["model", "upstream", "effective_from"],
        unique=True,
        postgresql_where=sa.text("withdrawn_at IS NULL"),
    )
    op.add_column("org_credentials", sa.Column("retired_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("org_credentials", "retired_at")
    op.execute("DELETE FROM model_prices WHERE withdrawn_at IS NOT NULL")
    op.drop_index("uq_model_prices_live_model_upstream_effective_from", table_name="model_prices")
    op.create_unique_constraint(
        op.f("uq_model_prices_model_upstream_effective_from"),
        "model_prices",
        ["model", "upstream", "effective_from"],
    )
    op.drop_column("model_prices", "withdrawn_at")
