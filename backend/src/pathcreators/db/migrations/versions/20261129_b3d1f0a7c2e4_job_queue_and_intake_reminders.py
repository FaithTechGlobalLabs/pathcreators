"""job queue (Procrastinate) and intake reminders (E05.S3)

* **The job queue.** Procrastinate 3.12.0's schema (``procrastinate_3_12_0_schema.sql``,
  copied verbatim from the package, so this migration never changes when the library is
  upgraded), created in its own Postgres schema, ``procrastinate``. The app's models stay in
  ``public`` and Alembic's model comparison never sees the queue's tables. The worker and the
  API connect with ``search_path=procrastinate`` (``pathcreators/jobs/runner.py``); each
  function is also pinned to that schema, so a trigger behaves the same whoever fires it.
  Upgrading Procrastinate later: a new migration applies the library's
  ``sql/migrations/*.sql`` for the versions in between, the same way (``search_path`` set),
  then re-pins the functions (``_pin_functions``).
* **The app role** gets SELECT/INSERT/UPDATE/DELETE on the queue's tables, its sequences and
  EXECUTE on its functions, now and for objects later migrations add there; never ownership.
* **intake_reminders**: one row per reminder email (INT-05), so nobody gets one twice
  (``pathcreators/domain/intake_summary/models.py``). The app role gets it through the
  default privileges the events migration set up.

Downgrading drops the queue with every job in it and the reminder log.

Revision ID: b3d1f0a7c2e4
Revises: 8af34d2c9b67
Create Date: 2026-11-29 07:10:00.000000+00:00
"""

from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "b3d1f0a7c2e4"
down_revision: str | Sequence[str] | None = "8af34d2c9b67"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "procrastinate"
SCHEMA_SQL = Path(__file__).with_name("procrastinate_3_12_0_schema.sql")


def split_statements(sql: str) -> list[str]:
    """One statement per item. Statements end with ``;`` at the end of a line outside a
    dollar-quoted body (the file's own layout); asyncpg runs one statement at a time."""
    statements: list[str] = []
    buffer: list[str] = []
    inside = False
    for line in sql.splitlines():
        stripped = line.strip()
        if not buffer and (not stripped or stripped.startswith("--")):
            continue
        buffer.append(line)
        if line.count("$$") % 2 == 1:
            inside = not inside
        if not inside and stripped.endswith(";"):
            statements.append("\n".join(buffer))
            buffer = []
    if inside or "".join(buffer).strip():
        raise RuntimeError(f"{SCHEMA_SQL.name} ends inside a statement")
    return statements


PIN_FUNCTIONS = f"""
        DO $$
        DECLARE f regprocedure;
        BEGIN
            FOR f IN SELECT p.oid::regprocedure FROM pg_proc p
                     JOIN pg_namespace n ON n.oid = p.pronamespace
                     WHERE n.nspname = '{SCHEMA}'
            LOOP
                EXECUTE format('ALTER FUNCTION %s SET search_path = {SCHEMA}, pg_catalog', f);
            END LOOP;
        END
        $$
"""  # noqa: S608 - a constant schema name, no input


def _pin_functions() -> None:
    op.get_bind().exec_driver_sql(PIN_FUNCTIONS)


def _app_role() -> str | None:
    """The quoted app role, or None when the app and migrations share one user."""
    role, _password = context.config.attributes.get("app_role_credentials") or (None, None)
    conn = op.get_bind()
    owner = conn.execute(sa.text("SELECT current_user")).scalar()
    if not role or role == owner:
        return None
    exists = conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).first()
    if exists is None:  # created by the events migration; nothing to grant to otherwise
        return None
    quoted = conn.execute(sa.text("SELECT quote_ident(CAST(:r AS text))"), {"r": role}).scalar()
    return str(quoted)


def upgrade() -> None:
    op.create_table(
        "intake_reminders",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("days_before", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "missing",
            postgresql.ARRAY(sa.String(length=32)),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "days_before > 0", name=op.f("ck_intake_reminders_positive_days_before")
        ),
        sa.CheckConstraint(
            "status IN ('sending', 'sent')", name=op.f("ck_intake_reminders_known_status")
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_intake_reminders_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_intake_reminders_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_intake_reminders_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_intake_reminders")),
        sa.UniqueConstraint("event_id", "user_id", "days_before", name="uq_intake_reminders_once"),
    )
    op.create_index("ix_intake_reminders_team_id", "intake_reminders", ["team_id"], unique=False)

    conn = op.get_bind()
    conn.exec_driver_sql(f"CREATE SCHEMA {SCHEMA}")
    conn.exec_driver_sql(f"SET LOCAL search_path TO {SCHEMA}")
    # Driver-level: the file is SQL as Procrastinate wrote it, never parsed for bind params.
    for statement in split_statements(SCHEMA_SQL.read_text(encoding="utf-8")):
        conn.exec_driver_sql(statement)
    conn.exec_driver_sql("SET LOCAL search_path TO public")
    _pin_functions()

    q = _app_role()
    if q is not None:
        for statement in (
            f"GRANT USAGE ON SCHEMA {SCHEMA} TO {q}",
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {SCHEMA} TO {q}",
            f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {SCHEMA} TO {q}",
            f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {SCHEMA} TO {q}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {q}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} GRANT USAGE, SELECT ON SEQUENCES TO {q}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} GRANT EXECUTE ON FUNCTIONS TO {q}",
        ):
            conn.exec_driver_sql(statement)


def downgrade() -> None:
    q = _app_role()
    if q is not None:
        for what in ("SELECT, INSERT, UPDATE, DELETE ON TABLES", "USAGE, SELECT ON SEQUENCES"):
            op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} REVOKE {what} FROM {q}")
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} REVOKE EXECUTE ON FUNCTIONS FROM {q}"
        )
    op.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
    op.drop_index("ix_intake_reminders_team_id", table_name="intake_reminders")
    op.drop_table("intake_reminders")
