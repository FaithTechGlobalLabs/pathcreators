"""alert kinds for team database size and the teams server disk (R-04)

Adds ``database_near_limit`` (a team's database at 90 % of its limit) and
``teams_disk_high`` (the teams server's disk filling up) to the kinds ``alert_states``
accepts. Downgrading deletes alerts of those kinds first.

Revision ID: 8a7da1255b88
Revises: e1b59199630e
Create Date: 2026-11-30 00:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8a7da1255b88"
down_revision: str | Sequence[str] | None = "e1b59199630e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = (
    "'provisioning_failed', 'repo_failed', 'quota_80', 'quota_100', 'upstream_near_limit',"
    " 'upstream_unhealthy', 'gateway_errors', 'token_many_networks', 'token_burst'"
)
NEW = OLD + ", 'database_near_limit', 'teams_disk_high'"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_alert_states_known_kind"), "alert_states", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_states_known_kind"), "alert_states", f"kind IN ({NEW})"
    )


def downgrade() -> None:
    op.execute("DELETE FROM alert_states WHERE kind IN ('database_near_limit', 'teams_disk_high')")
    op.drop_constraint(op.f("ck_alert_states_known_kind"), "alert_states", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_states_known_kind"), "alert_states", f"kind IN ({OLD})"
    )
