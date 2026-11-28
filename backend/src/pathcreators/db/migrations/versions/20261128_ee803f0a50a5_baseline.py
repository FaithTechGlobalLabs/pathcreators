"""Baseline: anchors the migration chain.

Creates no tables. Every later migration descends from this revision, and the
api health check reports the applied revision as proof the schema is managed.

Revision ID: ee803f0a50a5
Revises:
Create Date: 2026-11-28 15:50:32.973985+00:00
"""

from collections.abc import Sequence

revision: str = "ee803f0a50a5"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
