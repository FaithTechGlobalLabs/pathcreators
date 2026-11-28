"""Response bodies for the audit log read API."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.audit.models import AuditEvent
from pathcreators.domain.users.models import User


class AuditActorOut(BaseModel):
    type: Literal["user", "system"]
    user_id: uuid.UUID | None
    name: str = Field(description="The user's display name, or which part of the system acted")


class AuditEntryOut(BaseModel):
    seq: int
    at: datetime
    actor: AuditActorOut
    action: str = Field(examples=["event.created"])
    target_type: str
    target_id: str | None
    event_id: uuid.UUID | None
    team_id: uuid.UUID | None
    details: dict[str, Any]


class AuditPageOut(BaseModel):
    entries: list[AuditEntryOut]
    next_before: int | None = Field(
        description="Pass as `before` to get the next (older) page; null when there is none"
    )


async def page_out(db: AsyncSession, entries: Sequence[AuditEvent], limit: int) -> AuditPageOut:
    """Entries with their actors' display names (looked up now: names are not stored)."""
    user_ids = {e.actor_user_id for e in entries if e.actor_user_id is not None}
    names: dict[uuid.UUID, str] = {}
    if user_ids:
        rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(user_ids)))
        names = {row.id: row.display_name for row in rows}

    def actor(entry: AuditEvent) -> AuditActorOut:
        if entry.actor_type == "user":
            name = names.get(entry.actor_user_id, "Deleted user") if entry.actor_user_id else ""
            return AuditActorOut(type="user", user_id=entry.actor_user_id, name=name)
        return AuditActorOut(type="system", user_id=None, name=entry.actor_name or "system")

    return AuditPageOut(
        entries=[
            AuditEntryOut(
                seq=e.seq,
                at=e.at,
                actor=actor(e),
                action=e.action,
                target_type=e.target_type,
                target_id=e.target_id,
                event_id=e.event_id,
                team_id=e.team_id,
                details=e.details,
            )
            for e in entries
        ],
        next_before=entries[-1].seq if len(entries) == limit and entries else None,
    )
