"""intake GitHub username (E05.S2)

Adds the GitHub username step's columns to ``intakes`` (INT-02): the username, GitHub's
stable numeric user id (renames keep it; ADR-004), the avatar address, when GitHub last
confirmed the account, and whether the member confirmed it (``github_verified``; only verified
ids are ever invited). Nullable or defaulted, so existing intakes are untouched. See
``pathcreators/domain/intake/models.py``.

Downgrading refuses while any intake holds a GitHub username: it would delete them.

Revision ID: 5e2a9c4d7b10
Revises: a73cc39d8453
Create Date: 2026-11-29 09:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e2a9c4d7b10"
down_revision: str | Sequence[str] | None = "a73cc39d8453"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("intakes", sa.Column("github_username", sa.String(length=39), nullable=True))
    op.add_column("intakes", sa.Column("github_user_id", sa.BigInteger(), nullable=True))
    op.add_column("intakes", sa.Column("github_avatar_url", sa.String(length=500), nullable=True))
    op.add_column(
        "intakes", sa.Column("github_checked_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "intakes",
        sa.Column("github_verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_index(op.f("ix_intakes_github_user_id"), "intakes", ["github_user_id"], unique=False)
    op.create_check_constraint(
        op.f("ck_intakes_github_id_has_username"),
        "intakes",
        "github_user_id IS NULL OR github_username IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_intakes_github_verified_has_id"),
        "intakes",
        "NOT github_verified OR github_user_id IS NOT NULL",
    )


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT count(*) FROM intakes WHERE github_username IS NOT NULL")
    ).scalar()
    if rows:
        raise RuntimeError(
            f"Refusing to downgrade: {rows} intakes hold a GitHub username, and downgrading "
            "would delete them. Export them first; then, as the table owner, clear the "
            "github_* columns and run the downgrade again."
        )
    op.drop_constraint(op.f("ck_intakes_github_verified_has_id"), "intakes", type_="check")
    op.drop_constraint(op.f("ck_intakes_github_id_has_username"), "intakes", type_="check")
    op.drop_index(op.f("ix_intakes_github_user_id"), table_name="intakes")
    op.drop_column("intakes", "github_verified")
    op.drop_column("intakes", "github_checked_at")
    op.drop_column("intakes", "github_avatar_url")
    op.drop_column("intakes", "github_user_id")
    op.drop_column("intakes", "github_username")
