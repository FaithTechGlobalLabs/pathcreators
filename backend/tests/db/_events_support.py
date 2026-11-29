"""Helpers for tests that need events: a valid event body and a raw insert."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession


def event_times(start_in: timedelta = timedelta(days=2)) -> dict[str, datetime]:
    """A 6-hour build night ``start_in`` from now: AI access 6 pm to 11:30 pm. By default two
    days ahead, inside the provisioning lead time (72 h, E13.S3), so an approved team is
    provisioned at once, as it would be for an event this close."""
    starts = datetime.now(UTC).replace(microsecond=0) + start_in
    return {
        "starts_at": starts,
        "ends_at": starts + timedelta(hours=6),
        "build_starts_at": starts + timedelta(minutes=30),
        "window_opens_at": starts,
        "window_closes_at": starts + timedelta(hours=5, minutes=30),
    }


def event_body(**overrides: Any) -> dict[str, Any]:
    """A JSON body for ``POST /api/events`` that passes every rule."""
    body: dict[str, Any] = {
        "name": "Build Night Beirut",
        "timezone": "Asia/Beirut",
        **{k: v.isoformat() for k, v in event_times().items()},
        "max_teams": 10,
        "max_team_size": 6,
        "default_quotas": {"ai_tokens": 2_000_000, "ai_requests": 2_000, "design_requests": 200},
        "spend_cap_usd": 50,
    }
    body.update(overrides)
    return body


async def insert_event(
    db: AsyncSession | AsyncConnection, event_id: uuid.UUID | None = None
) -> uuid.UUID:
    """Insert a valid event straight into the table (no API, no audit). Idempotent per id."""
    event_id = event_id or uuid.uuid4()
    t = event_times()
    await db.execute(
        text(
            "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
            " window_opens_at,"
            " window_closes_at, max_teams, max_team_size, quota_ai_tokens, quota_ai_requests,"
            " quota_design_requests, spend_cap_usd) VALUES (:id, 'Test event', 'UTC', :starts_at,"
            " :ends_at, :build_starts_at, :window_opens_at, :window_closes_at, 10, 6, 1000, 100,"
            " 10, 50) ON CONFLICT (id) DO NOTHING"
        ),
        {"id": event_id, **t},
    )
    return event_id
