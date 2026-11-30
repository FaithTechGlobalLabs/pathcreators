"""``user_passwords``: the Argon2id hash of an account's password, if it has one.

A separate table rather than a column on ``users``, so code that loads a user never carries
the hash around, and so the account's password goes with it (``ON DELETE CASCADE``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base

HASH_MAX_LENGTH = 255


class UserPassword(Base):
    __tablename__ = "user_passwords"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    password_hash: Mapped[str] = mapped_column(String(HASH_MAX_LENGTH))
    """``$argon2id$…``: the hash carries its own parameters and salt."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
