"""deployments, event slugs and team web addresses (E07.S4)

* ``deployments``: one row per run of a team repository's deploy workflow, with the commit,
  when it started and finished, how it ended and the link to its log (GIT-07). Written by the
  deploy-status callback, keyed by the run; see ``pathcreators/deployments/models.py``.
* ``deployment_token_uses``: identity tokens already used for a report, until they expire
  (replay protection).
* ``events.slug``: the event in team hostnames, unique. ``pathcreators_event_slug()`` (a
  trigger on insert and on changing the slug) turns the given base or the name into one DNS
  label and adds ``-2``, ``-3``… on a collision, under a transaction-scoped advisory lock so
  two inserts at once can't take the same one; it refuses a change once AI access has opened.
  Existing events are filled in, oldest first.
* ``team_environments.app_host``: the hostname the ``web_address`` part claimed; unique per
  event, like ``app_url``.

The app role gets SELECT/INSERT/UPDATE/DELETE on the new tables through the default privileges
the events migration set up.

Revision ID: 099e187d890c
Revises: 0141565d72c4
Create Date: 2026-11-29 06:33:31.801137+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "099e187d890c"
down_revision: str | Sequence[str] | None = "0141565d72c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UNIQUE_SLUG_FUNCTION = r"""
CREATE FUNCTION pathcreators_unique_event_slug(base text, self uuid) RETURNS text
LANGUAGE plpgsql VOLATILE AS $$
DECLARE
  root text;
  candidate text;
  n integer := 1;
BEGIN
  root := trim(both '-' from regexp_replace(lower(coalesce(base, '')), '[^a-z0-9]+', '-', 'g'));
  root := trim(both '-' from left(root, 30));
  IF root = '' THEN
    root := 'event';
  END IF;
  -- Held until commit: a concurrent insert waits, then sees this one's slug.
  PERFORM pg_advisory_xact_lock(hashtext('pathcreators.events.slug'));
  candidate := root;
  WHILE EXISTS (SELECT 1 FROM events WHERE slug = candidate AND id <> self) LOOP
    n := n + 1;
    candidate := root || '-' || n;
  END LOOP;
  RETURN candidate;
END
$$
"""

SLUG_TRIGGER_FUNCTION = r"""
CREATE FUNCTION pathcreators_event_slug() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW.slug IS NOT DISTINCT FROM OLD.slug THEN
      RETURN NEW;
    END IF;
    IF now() >= OLD.window_opens_at THEN
      RAISE EXCEPTION 'an event''s slug is fixed once AI access has opened'
        USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  NEW.slug := pathcreators_unique_event_slug(coalesce(nullif(NEW.slug, ''), NEW.name), NEW.id);
  RETURN NEW;
END
$$
"""

BACKFILL = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT id, name FROM events ORDER BY created_at, id LOOP
    UPDATE events SET slug = pathcreators_unique_event_slug(r.name, r.id) WHERE id = r.id;
  END LOOP;
END
$$
"""


def upgrade() -> None:
    op.add_column("events", sa.Column("slug", sa.String(length=40), nullable=True))
    op.execute(UNIQUE_SLUG_FUNCTION)
    op.execute(SLUG_TRIGGER_FUNCTION)
    op.execute(BACKFILL)
    op.alter_column("events", "slug", nullable=False)
    op.create_unique_constraint(op.f("uq_events_slug"), "events", ["slug"])
    op.execute(
        "CREATE TRIGGER events_slug BEFORE INSERT OR UPDATE OF slug ON events"
        " FOR EACH ROW EXECUTE FUNCTION pathcreators_event_slug()"
    )
    op.add_column("team_environments", sa.Column("app_host", sa.String(length=253), nullable=True))
    op.create_unique_constraint(
        "uq_team_environments_event_app_host", "team_environments", ["event_id", "app_host"]
    )
    op.create_unique_constraint(
        "uq_team_environments_event_app_url", "team_environments", ["event_id", "app_url"]
    )
    op.create_table(
        "deployment_token_uses",
        sa.Column("jti", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("jti", name=op.f("pk_deployment_token_uses")),
    )
    op.create_index("ix_deployment_token_uses_expires_at", "deployment_token_uses", ["expires_at"])
    op.create_table(
        "deployments",
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("repository_github_id", sa.BigInteger(), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("run_attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("log_url", sa.String(length=400), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=True),
        sa.Column("message", sa.String(length=200), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('in_progress', 'succeeded', 'failed')",
            name=op.f("ck_deployments_known_status"),
        ),
        sa.CheckConstraint("run_attempt > 0", name=op.f("ck_deployments_positive_attempt")),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_deployments_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"], ["teams.id"], name=op.f("fk_deployments_team_id_teams"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deployments")),
        sa.UniqueConstraint("team_id", "run_id", "run_attempt", name="uq_deployments_team_run"),
    )
    op.create_index(
        "ix_deployments_team_id_started_at", "deployments", ["team_id", "started_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_deployments_team_id_started_at", table_name="deployments")
    op.drop_table("deployments")
    op.drop_index("ix_deployment_token_uses_expires_at", table_name="deployment_token_uses")
    op.drop_table("deployment_token_uses")
    op.drop_constraint("uq_team_environments_event_app_url", "team_environments", type_="unique")
    op.drop_constraint("uq_team_environments_event_app_host", "team_environments", type_="unique")
    op.drop_column("team_environments", "app_host")
    op.execute("DROP TRIGGER events_slug ON events")
    op.drop_constraint(op.f("uq_events_slug"), "events", type_="unique")
    op.drop_column("events", "slug")
    op.execute("DROP FUNCTION pathcreators_event_slug()")
    op.execute("DROP FUNCTION pathcreators_unique_event_slug(text, uuid)")
