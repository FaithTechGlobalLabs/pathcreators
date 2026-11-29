"""Approval creates the team's AI quota, and event changes reach it (outbox subscribers,
PROV-01c).

Database-only work, so it runs exactly once per event (outbox guarantees), and
``ensure_team_quota`` is idempotent and re-checks that the team is still approved anyway. The
worker's ``quota.ensure_missing`` sweep catches any team this ever misses.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.quota.provision import ensure_team_quota, rederive_event_quotas
from pathcreators.outbox import DomainEvent, subscriber

SUBSCRIBER_NAME = "team-ai-quota"
EVENT_SUBSCRIBER_NAME = "team-ai-quota-event-defaults"


@subscriber("team.approved", name=SUBSCRIBER_NAME)
async def create_team_quota(db: AsyncSession, event: DomainEvent) -> None:
    await ensure_team_quota(db, uuid.UUID(str(event.payload["team_id"])))


@subscriber("event.updated", name=EVENT_SUBSCRIBER_NAME)
async def follow_event_defaults(db: AsyncSession, event: DomainEvent) -> None:
    """The event's default quotas or spend cap changed: quotas still on the defaults follow;
    a manager's own changes stay."""
    await rederive_event_quotas(db, uuid.UUID(str(event.payload["event_id"])))
