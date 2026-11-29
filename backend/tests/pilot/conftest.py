"""The real-Postgres fixtures of ``tests/db`` for the pilot's smoke run (it lives here, next
to the harness it proves). Only tests that ask for them start a database."""

from __future__ import annotations

from tests.db.conftest import (
    app_database_url,
    app_role,
    database_url,
    migrated_database_url,
)

__all__ = ["app_database_url", "app_role", "database_url", "migrated_database_url"]
