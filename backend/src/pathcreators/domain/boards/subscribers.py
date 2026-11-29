"""Team decisions reach the Miro boards through the outbox (E05.S4).

The handlers never commit (the dispatcher commits their writes with the delivery record),
re-read the team's status, and are idempotent: see ``service.py``. Retryable Miro errors are
raised so the outbox retries with backoff; on the last attempt the board is marked ``failed``
instead, so the reason is on record and ``sync`` can pick it up later.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.boards import service
from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.outbox.settings import OutboxSettings
from pathcreators.settings import get_settings


def _attempt(event: DomainEvent) -> service.Attempt:
    last = get_settings(OutboxSettings).outbox_max_attempts
    return service.Attempt(number=event.attempt, final=event.attempt >= last)


@subscriber("team.approved", name="team-board-create")
async def create(db: AsyncSession, event: DomainEvent) -> None:
    await service.ensure_board(db, UUID(str(event.payload["team_id"])), attempt=_attempt(event))


@subscriber("team.withdrawn", "team.rejected", name="team-board-archive")
async def archive(db: AsyncSession, event: DomainEvent) -> None:
    await service.archive_board(db, UUID(str(event.payload["team_id"])), attempt=_attempt(event))
