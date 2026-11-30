"""Database settings, owned by the db module (see pathcreators.settings for the pattern)."""

from __future__ import annotations

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings


class DatabaseSettings(ModuleSettings):
    database_url: SecretStr | None = None
    """Async SQLAlchemy URL (postgresql+asyncpg://…) the app connects with, as its own
    least-privilege role. Secret file: .secrets/database_url."""

    database_migrations_url: SecretStr | None = None
    """Async URL of the schema owner, used only by Alembic (migrations). Secret file:
    .secrets/database_migrations_url. Required in staging and production; locally and in
    tests Alembic falls back to ``database_url`` when it is unset."""

    database_pool_size: int = Field(default=5, ge=1, le=100)
    """Connections each process keeps open to the platform database."""
    database_max_overflow: int = Field(default=3, ge=0, le=100)
    """Connections it may open beyond ``database_pool_size`` under a burst (SQLAlchemy's own
    default is 10). Every process's pool plus overflow, times its replicas, must fit the
    managed database's connection limit, with room for a rolling restart (E14.S6 R-44; the
    chart's budget is in ``infra/helm/pathcreators/values.yaml``)."""
    database_connect_timeout_seconds: float = 3.0
    database_echo: bool = False

    database_statement_timeout_seconds: float = Field(default=10.0, ge=0)
    """The API and the gateways: any one statement is cancelled after this long (0 = no
    limit), so slow queries can't pile up and hold every pooled connection (R-44)."""
    database_idle_in_transaction_timeout_seconds: float = Field(default=60.0, ge=0)
    """The API and the gateways: a session left inside an open transaction this long is
    ended by the server, which frees its connection (0 = no limit)."""
    database_job_statement_timeout_seconds: float = Field(default=900.0, ge=0)
    """The worker and the operator commands, whose batch statements (retention, close steps,
    roll-ups) may take minutes: still below the job time limit (1200 s)."""
    database_job_idle_in_transaction_timeout_seconds: float = Field(default=0.0, ge=0)
    """The worker and the operator commands: off by default. A job's own time limit ends it,
    and its connection goes back to the pool."""
