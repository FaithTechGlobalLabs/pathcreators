"""team repositories: deploy credential rotation and scope, adoption nonce (F-03, F-07)

* ``deploy_rotation_requested_at``: a member left, was removed or changed their verified GitHub
  account; the sync job recreates the namespace's ``deploy`` ServiceAccount (invalidating every
  token minted for it) and writes a fresh ``PC_KUBECONFIG`` once their access is gone.
* ``last_attempt_nonce``: a random value the creation attempt for ``last_attempted_name`` put in
  the repository's description; an existing copy of the template is adopted only if it
  carries it.
* ``deploy_secret_scope``: where ``PC_KUBECONFIG`` was last written: ``environment`` (the
  main-only ``live`` environment) or ``repository`` (repository-wide, when the org's GitHub
  plan has no private-repo environments).

All nullable, no backfill. Downgrading drops them.

Revision ID: 5c2e9a7d41b3
Revises: 8a7da1255b88
Create Date: 2026-11-30 09:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c2e9a7d41b3"
down_revision: str | Sequence[str] | None = "8a7da1255b88"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "team_repositories",
        sa.Column("last_attempt_nonce", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "team_repositories",
        sa.Column("deploy_rotation_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "team_repositories",
        sa.Column("deploy_secret_scope", sa.String(length=20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("team_repositories", "deploy_secret_scope")
    op.drop_column("team_repositories", "deploy_rotation_requested_at")
    op.drop_column("team_repositories", "last_attempt_nonce")
