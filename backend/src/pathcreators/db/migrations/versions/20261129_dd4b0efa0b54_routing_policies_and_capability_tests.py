"""routing policies and capability tests (E06.S7)

Adds ``routing_policies`` (one routing policy per event, GW-13: tiers with the primary first,
then the fallback order; allowed models; default model; allowed upstream types, with a check
constraint listing the three types, ADR-010) and ``upstream_capability_tests`` (every GW-15
capability test run: pass/fail, counts and the upstream configuration fingerprint it was made
with; no prompt or answer content).

The app role gets SELECT/INSERT/UPDATE/DELETE on both through the default privileges set by
``14fda444b7f8``. Downgrading drops both tables: events fall back to the default policy and
other providers stop serving until they are tested again.

Revision ID: dd4b0efa0b54
Revises: 20e294f798e9
Create Date: 2026-11-29 11:02:56.690372+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "dd4b0efa0b54"
down_revision: str | Sequence[str] | None = "20e294f798e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "routing_policies",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column(
            "tiers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "allowed_models",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[\"claude-*\"]'::jsonb"),
            nullable=False,
        ),
        sa.Column("default_model", sa.String(length=100), nullable=True),
        sa.Column(
            "allowed_types",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text('\'["anthropic_api", "cloud_claude"]\'::jsonb'),
            nullable=False,
        ),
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
            "jsonb_typeof(tiers) = 'array'", name=op.f("ck_routing_policies_tiers_array")
        ),
        sa.CheckConstraint(
            'allowed_types <@ \'["anthropic_api", "cloud_claude", "other_provider"]\'::jsonb',
            name=op.f("ck_routing_policies_allowed_types_known"),
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_routing_policies_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_routing_policies")),
        sa.UniqueConstraint("event_id", name=op.f("uq_routing_policies_event_id")),
    )
    op.create_table(
        "upstream_capability_tests",
        sa.Column("upstream_id", sa.Uuid(), nullable=False),
        sa.Column("upstream_name", sa.String(length=64), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("served_model", sa.String(length=100), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("claude_code_version", sa.String(length=64), nullable=False),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ran_at", sa.DateTime(timezone=True), nullable=False),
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
            ["upstream_id"],
            ["upstreams.id"],
            name=op.f("fk_upstream_capability_tests_upstream_id_upstreams"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_upstream_capability_tests")),
    )
    op.create_index(
        "ix_upstream_capability_tests_upstream_ran",
        "upstream_capability_tests",
        ["upstream_id", "ran_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_upstream_capability_tests_upstream_ran", table_name="upstream_capability_tests"
    )
    op.drop_table("upstream_capability_tests")
    op.drop_table("routing_policies")
