"""event manager alerts and token network sightings (E12.S3)

* ``alert_states``: one row per alert, keyed by event, kind and subject (platform alerts have
  no event, and their own partial unique key), with whether it fires now, when it last
  crossed, recovered and was sent, and why a crossing is held back (rate limit).
* ``alert_sends`` and ``alert_deliveries``: each send, and each recipient that got it (the
  hourly limit counts sends; a retry skips recipients already reached).
* ``alert_channels``: per event, the optional chat webhook, as a reference to a sealed
  org credential (never the URL).
* ``token_network_sightings``: per builder token, the keyed hash and family (4 or 6) of each
  network it was used from, per minute, with a request count (deleted after 24 hours by a
  retention policy).

Everything cascades with its event (and team, token). The app role gets
SELECT/INSERT/UPDATE/DELETE through the default privileges set by ``14fda444b7f8``.
Downgrading drops the tables: alert history and sightings are lost (the audit log keeps the
fires, clears and deliveries); webhook credentials stay in the credential store.

Revision ID: 1d0d066477ad
Revises: f201910b1e6e
Create Date: 2026-11-29 14:20:09.880443+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1d0d066477ad"
down_revision: str | Sequence[str] | None = "f201910b1e6e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alert_channels",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("webhook_credential_id", sa.Uuid(), nullable=True),
        sa.Column("webhook_set_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("webhook_set_by_user_id", sa.Uuid(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_alert_channels_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["webhook_credential_id"],
            ["org_credentials.id"],
            name=op.f("fk_alert_channels_webhook_credential_id_org_credentials"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_channels")),
        sa.UniqueConstraint("event_id", name=op.f("uq_alert_channels_event_id")),
    )
    op.create_table(
        "alert_states",
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("team_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=80), nullable=False),
        sa.Column("firing", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("fired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fire_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("suppressed_reason", sa.String(length=16), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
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
            "kind IN ('provisioning_failed', 'repo_failed', 'quota_80', 'quota_100',"
            " 'upstream_near_limit', 'upstream_unhealthy', 'gateway_errors',"
            " 'token_many_networks', 'token_burst')",
            name=op.f("ck_alert_states_known_kind"),
        ),
        sa.CheckConstraint(
            "suppressed_reason IS NULL OR suppressed_reason IN"
            " ('cooldown', 'event_limit', 'superseded')",
            name=op.f("ck_alert_states_known_suppressed_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_alert_states_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_alert_states_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_states")),
        sa.UniqueConstraint("event_id", "kind", "subject", name="uq_alert_states_key"),
    )
    op.create_index(
        "ix_alert_states_event_fired", "alert_states", ["event_id", "fired_at"], unique=False
    )
    op.create_index(op.f("ix_alert_states_team_id"), "alert_states", ["team_id"], unique=False)
    op.create_index(
        "uq_alert_states_platform_key",
        "alert_states",
        ["kind", "subject"],
        unique=True,
        postgresql_where=sa.text("event_id IS NULL"),
    )
    op.create_table(
        "alert_sends",
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("late", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["alert_states.id"],
            name=op.f("fk_alert_sends_alert_id_alert_states"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_alert_sends_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_sends")),
    )
    op.create_index(op.f("ix_alert_sends_alert_id"), "alert_sends", ["alert_id"], unique=False)
    op.create_index(
        "ix_alert_sends_event_sent", "alert_sends", ["event_id", "sent_at"], unique=False
    )
    op.create_table(
        "token_network_sightings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("token_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("network_ref", sa.String(length=32), nullable=False),
        sa.Column("family", sa.SmallInteger(), nullable=False),
        sa.Column("minute", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "char_length(network_ref) = 32",
            name=op.f("ck_token_network_sightings_network_ref_length"),
        ),
        sa.CheckConstraint(
            "family IN (4, 6)", name=op.f("ck_token_network_sightings_known_family")
        ),
        sa.CheckConstraint(
            "requests > 0", name=op.f("ck_token_network_sightings_requests_positive")
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_token_network_sightings_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_token_network_sightings_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["token_id"],
            ["builder_tokens.id"],
            name=op.f("fk_token_network_sightings_token_id_builder_tokens"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_token_network_sightings")),
        sa.UniqueConstraint("token_id", "network_ref", "minute", name="uq_token_network_sightings"),
    )
    op.create_index(
        "ix_token_network_sightings_event_minute",
        "token_network_sightings",
        ["event_id", "minute"],
        unique=False,
    )
    op.create_index(
        "ix_token_network_sightings_minute", "token_network_sightings", ["minute"], unique=False
    )
    op.create_table(
        "alert_deliveries",
        sa.Column("send_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=8), nullable=False),
        sa.Column("recipient", sa.String(length=64), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "channel IN ('email', 'chat')", name=op.f("ck_alert_deliveries_known_channel")
        ),
        sa.ForeignKeyConstraint(
            ["send_id"],
            ["alert_sends.id"],
            name=op.f("fk_alert_deliveries_send_id_alert_sends"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_deliveries")),
        sa.UniqueConstraint("send_id", "channel", "recipient", name="uq_alert_deliveries_once"),
    )


def downgrade() -> None:
    op.drop_table("alert_deliveries")
    op.drop_index("ix_token_network_sightings_minute", table_name="token_network_sightings")
    op.drop_index("ix_token_network_sightings_event_minute", table_name="token_network_sightings")
    op.drop_table("token_network_sightings")
    op.drop_index("ix_alert_sends_event_sent", table_name="alert_sends")
    op.drop_index(op.f("ix_alert_sends_alert_id"), table_name="alert_sends")
    op.drop_table("alert_sends")
    op.drop_index(
        "uq_alert_states_platform_key",
        table_name="alert_states",
        postgresql_where=sa.text("event_id IS NULL"),
    )
    op.drop_index(op.f("ix_alert_states_team_id"), table_name="alert_states")
    op.drop_index("ix_alert_states_event_fired", table_name="alert_states")
    op.drop_table("alert_states")
    op.drop_table("alert_channels")
