"""where an account's password came from (security review of fix/guide-findings)

``user_passwords.source``: ``self``, ``invite_setup``, ``manager_reset``, ``admin_reset`` or
``unknown`` (set before this migration). A password an event manager's reset link set must keep
blocking a role grant until it is wiped (``security/invites/reclaim.py``), and a hash upgrade on
sign-in must not wash that out, so the provenance is stored rather than read from timestamps.
Before this migration only setup and admin reset links set passwords (managers' reset links
are new with it), so ``unknown`` never hides a manager's reset.

Revision ID: 5c1e0a7d2b3f
Revises: 390dae0f0ec0
Create Date: 2026-12-02 16:30:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c1e0a7d2b3f"
down_revision: str | Sequence[str] | None = "390dae0f0ec0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_passwords",
        sa.Column("source", sa.String(length=16), server_default="unknown", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_user_passwords_source_known"),
        "user_passwords",
        "source IN ('self', 'invite_setup', 'manager_reset', 'admin_reset', 'unknown')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_user_passwords_source_known"), "user_passwords", type_="check")
    op.drop_column("user_passwords", "source")
