"""The shared teams database server (D-08, ADR-005). Env ``PATHCREATORS_TEAMS_DATABASE_*``;
the admin URL is the secret file ``teams_database_admin_url``."""

from __future__ import annotations

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings


class TeamsDatabaseSettings(ModuleSettings):
    teams_database_admin_url: SecretStr | None = None
    """``postgresql://<admin>:<password>@<host>:<port>/postgres`` with
    ``?sslmode=verify-full&sslrootcert=<ca file>``. The platform admin owns every team
    database (doadmin on DigitalOcean)."""

    teams_database_host: str = "teams-postgres.pathcreators-teams-db.svc.cluster.local"
    """The host team apps connect to (in their Secret). Must match the server certificate."""
    teams_database_port: int = 5432
    teams_database_ca_file: str | None = None
    """PEM file of the CA that signed the server certificate. Goes into each team's Secret as
    ``ca.crt`` so apps verify the server (``sslmode=verify-full``)."""

    teams_database_connection_limit: int = 3
    """Per team role; 3 x 50 teams fits a db-s-4vcpu-8gb's connection budget (ADR-005)."""
    teams_database_statement_timeout: str = "30s"
    teams_database_idle_in_transaction_timeout: str = "60s"
    teams_database_maintenance_databases: list[str] = Field(
        default_factory=lambda: ["postgres", "template1"]
    )
    """Revoked from PUBLIC once per server, so a team role can open only its own database
    (add ``defaultdb`` on DigitalOcean)."""

    teams_database_size_limit_mb: int = 1024
    """Default per-team size limit (DATA-03); a team's own limit overrides it."""
    teams_database_temp_file_limit: str = "1GB"
    """Temporary files one team session may use (``temp_file_limit`` on the role). A
    non-superuser admin needs ``GRANT SET ON PARAMETER temp_file_limit`` for it; otherwise set
    it for the whole server (go-live)."""
    teams_database_server_disk_mb: int | None = Field(default=None, ge=1)
    """The teams server's disk, for the "teams database disk" alert (off when unset)."""
    teams_database_size_check_interval_seconds: float = 60.0
    """How often every team database is measured (R-04: 300 s let a team outrun the limit)."""
    teams_database_size_check_near_interval_seconds: float = 15.0
    """How often databases at 80 % or more (or read-only, or stopped) are measured."""
    teams_database_cleanup_minutes: int = 30
    teams_database_compact_timeout: str = "10min"
    """``VACUUM FULL`` is stopped after this (it runs in the worker, never in a request)."""
