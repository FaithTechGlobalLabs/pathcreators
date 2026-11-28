"""``GET /api/audit``: the whole audit log, for FaithTech admins (OPS-03).

Event managers read their own event's log at ``GET /api/events/{event_id}/audit`` (events
API). Mounted by ``pathcreators/api/audit.py`` (the router extension point). The console screen
comes later (E12); this is the API it reads.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from pathcreators.domain.audit.schemas import AuditPageOut, page_out
from pathcreators.domain.audit.service import list_entries
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import Db, require_role

router = APIRouter(prefix="/api/audit", tags=["audit"])

Limit = Annotated[int, Query(ge=1, le=200, description="Entries per page")]


@router.get(
    "",
    summary="The audit log, newest first (admins)",
    response_model=AuditPageOut,
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def read_audit_log(
    db: Db,
    event_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
    target_type: Annotated[str | None, Query(max_length=32)] = None,
    target_id: Annotated[str | None, Query(max_length=64)] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Limit = 50,
) -> AuditPageOut:
    entries = await list_entries(
        db,
        event_id=event_id,
        team_id=team_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        limit=limit,
    )
    return await page_out(db, entries, limit)
