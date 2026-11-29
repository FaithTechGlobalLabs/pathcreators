"""The shared teams Postgres server: one database and role per team, size limits and the
maintenance path (ADR-005, DATA-01, DATA-03)."""

from pathcreators.integrations.teams_database.admin import (
    RoleSettings,
    SizeState,
    TeamsDatabaseAdmin,
    decide_size_state,
)
from pathcreators.integrations.teams_database.settings import TeamsDatabaseSettings

__all__ = [
    "RoleSettings",
    "SizeState",
    "TeamsDatabaseAdmin",
    "TeamsDatabaseSettings",
    "decide_size_state",
]
