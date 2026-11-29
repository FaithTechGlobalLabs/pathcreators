"""Write a domain event to the outbox, in the caller's transaction."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from datetime import date, datetime
from enum import Enum
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.outbox.models import OutboxEvent
from pathcreators.outbox.registry import check_event_type

AGGREGATE_TYPE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _json(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return _json(value.value)
    if isinstance(value, Mapping):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_json(v) for v in value]
    raise TypeError(f"outbox payload values must be JSON-like, not {type(value).__name__}")


async def emit(
    db: AsyncSession,
    type: str,
    *,
    payload: Mapping[str, Any],
    aggregate: tuple[str, uuid.UUID] | None = None,
    event_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
) -> OutboxEvent:
    """Add a domain event to ``db``'s transaction. It is dispatched only once that transaction
    commits, and never if it rolls back. Never commits or flushes on its own (like
    ``audit.record``). After committing, call ``outbox.after_commit(database)`` (usually as a
    FastAPI background task) so it is dispatched promptly.

    ``aggregate`` (``("team", team.id)``) names what the event is about: events of one
    aggregate reach each subscriber in the order they were emitted. Without one, no order is
    promised.

    ``payload`` holds IDs and values only: no secrets, no email addresses. Subscribers read
    anything else from the database.
    """
    aggregate_type, aggregate_id = aggregate if aggregate is not None else (None, None)
    if aggregate_type is not None and not AGGREGATE_TYPE.match(aggregate_type):
        raise ValueError(f"aggregate type {aggregate_type!r} must be short and lower case")
    row = OutboxEvent(
        id=uuid.uuid4(),
        type=check_event_type(type),
        payload=_json(dict(payload)),
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_id=event_id,
        team_id=team_id,
        attempts=0,
    )
    db.add(row)
    return row
