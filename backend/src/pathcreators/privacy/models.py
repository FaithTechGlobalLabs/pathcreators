"""Privacy tables and the audit-log indexes the export and deletion read with (E14.S5).

* ``privacy_erasure_marks``: written only by ``privacy_begin_erasure()`` (migration
  ``0141565d72c4``; the app role has no rights on the table) and removed by
  ``privacy_pseudonymise_audit()`` in the same transaction. A deferred constraint trigger refuses
  to commit a transaction that leaves one behind, so a mark never outlives its deletion and
  never stores a deleted person's id. It is what proves to the pseudonymise function that this
  transaction really is deleting this account.
* Two indexes on ``audit_events`` (the audit model is another zone's; an index declared here
  attaches to that table): by actor, and a GIN index over ``details`` so "entries that name this
  user" is a containment lookup, not a scan.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, UUIDPrimaryKey
from pathcreators.domain.audit.models import AuditEvent


class PrivacyErasureMark(UUIDPrimaryKey, Base):
    __tablename__ = "privacy_erasure_marks"

    subject: Mapped[uuid.UUID] = mapped_column(unique=True)
    txid: Mapped[int] = mapped_column(BigInteger)
    """``pg_current_xact_id()`` of the deleting transaction."""
    audit_seq: Mapped[int] = mapped_column(BigInteger)
    """The audit log's last ``seq`` when the deletion began: its ``account.deleted`` comes after."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


Index("ix_audit_events_actor_user_id", AuditEvent.actor_user_id)
Index(
    "ix_audit_events_details_path",
    AuditEvent.details,
    postgresql_using="gin",
    postgresql_ops={"details": "jsonb_path_ops"},
)
