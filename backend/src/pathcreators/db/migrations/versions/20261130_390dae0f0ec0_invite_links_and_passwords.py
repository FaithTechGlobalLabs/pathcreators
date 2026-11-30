"""invite links and passwords (X-8, ADR-006 amendment)

* ``invite_links``: single-use links that set up an account (``setup``, granting participant
  or event-manager, never admin) or set a new password (``reset``). Only an HMAC of each
  token is stored. Links go with their event (CASCADE); the maker and the person who used
  it are cleared with their accounts (SET NULL).
* ``user_passwords``: the Argon2id hash of an account's password (CASCADE with the user).
* ``user_identities.email_verified_via``: ``email`` or ``invite``. Identities verified before
  this migration were verified by a sign-in email, so they are filled in as ``email``.
* ``user_identities.email_vouched_via``: ``invite`` for an account set up from a link that
  named no address (unverified until its owner proves it by email and reclaims it).
* ``builder_tokens.revoked_reason`` may be ``password_reset`` or ``account_reclaimed``.
* ``device_authorizations.decided_session_created_at``: when the approving web session
  started; an approval from a session older than the last credential reset isn't honoured.
* ``users.credentials_reset_at``: the last password reset or reclaim; a Creator sign-in
  approved before it can't be collected.

The app role gets SELECT/INSERT/UPDATE/DELETE through the default privileges set by
``14fda444b7f8``. Downgrading drops both tables and the column (passwords are lost; people
sign in with the email link again).

Revision ID: 390dae0f0ec0
Revises: 084cb9b140ee
Create Date: 2026-11-30 11:46:52.121482+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "390dae0f0ec0"
down_revision: str | Sequence[str] | None = "084cb9b140ee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here: later reasons belong to later migrations.
REASONS = (
    "signed_out",
    "replaced",
    "team_rejected",
    "team_withdrawn",
    "member_left",
    "member_removed",
    "no_longer_builder",
    "admin",
    "event_closed",
)
NEW_REASONS = ("password_reset", "account_reclaimed")


def upgrade() -> None:
    op.create_table(
        "user_passwords",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_passwords_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_passwords")),
    )
    op.create_table(
        "invite_links",
        sa.Column("token_hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=True),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "(purpose = 'setup' AND role IN ('participant', 'event-manager')) "
            "OR (purpose = 'reset' AND role IS NULL AND email IS NOT NULL)",
            name=op.f("ck_invite_links_role_matches_purpose"),
        ),
        sa.CheckConstraint(
            "purpose IN ('setup', 'reset')", name=op.f("ck_invite_links_purpose_known")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_invite_links_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_invite_links_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["used_by_user_id"],
            ["users.id"],
            name=op.f("fk_invite_links_used_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invite_links")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_invite_links_token_hash")),
    )
    op.create_index(op.f("ix_invite_links_event_id"), "invite_links", ["event_id"], unique=False)
    op.add_column(
        "user_identities", sa.Column("email_verified_via", sa.String(length=16), nullable=True)
    )
    op.execute("UPDATE user_identities SET email_verified_via = 'email' WHERE email_verified")
    op.add_column(
        "user_identities", sa.Column("email_vouched_via", sa.String(length=16), nullable=True)
    )
    op.add_column(
        "users", sa.Column("credentials_reset_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "device_authorizations",
        sa.Column("decided_session_created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.drop_constraint(op.f("ck_builder_tokens_known_revoked_reason"), "builder_tokens", "check")
    op.create_check_constraint(
        op.f("ck_builder_tokens_known_revoked_reason"),
        "builder_tokens",
        f"revoked_reason IN ({', '.join(repr(r) for r in [*REASONS, *NEW_REASONS])})",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE builder_tokens SET revoked_reason = 'admin' "
        "WHERE revoked_reason IN ('password_reset', 'account_reclaimed')"
    )
    op.drop_constraint(op.f("ck_builder_tokens_known_revoked_reason"), "builder_tokens", "check")
    op.create_check_constraint(
        op.f("ck_builder_tokens_known_revoked_reason"),
        "builder_tokens",
        f"revoked_reason IN ({', '.join(repr(r) for r in REASONS)})",
    )
    op.drop_column("device_authorizations", "decided_session_created_at")
    op.drop_column("users", "credentials_reset_at")
    op.drop_column("user_identities", "email_vouched_via")
    op.drop_column("user_identities", "email_verified_via")
    op.drop_index(op.f("ix_invite_links_event_id"), table_name="invite_links")
    op.drop_table("invite_links")
    op.drop_table("user_passwords")
