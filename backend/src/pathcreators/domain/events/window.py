"""Close AI access early, or extend it (EVT-03, GW-07, E06.S4).

Both move the event's ``window_closes_at`` itself, so everything computed from it follows
without further work:

* the gateways' window step (``gateway/window``) answers "event closed" after it, and
  "continue" again after an extension;
* builder tokens (E06.S1, ``security/device/lookup.py``) expire at the *current* close plus
  grace, so nobody needs a new token after an extension, and nothing needs doing on devices
  after an early close.

Each change is audited and emits ``event.updated`` (``changed: ["window_closes_at"]``) in the
same transaction. The gateway-core outbox subscriber (``gateway/access/subscribers.py``)
turns that into a Redis message that drops every gateway replica's cached window at once; the
caches' own short lifetime (``builder_token_cache_seconds``) is the fallback.

**The event's end does not move.** ``ends_at`` is the schedule people were given, and other
features key off it (registration and approvals close, privacy retention, repo credentials'
grace). An extension may run past it, up to ``ends_at`` + the builder-token hard cap
(``builder_token_hard_cap_seconds``, 24 h by default): every token issued for the event stops
working by then whatever the window says, so a later close would only look open.

Functions here never commit; the API commits once the change and its audit entry are both in
the session. Load the event with ``get_event(..., for_update=True)``.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.events.service import EventStatus, draft_of, status_of
from pathcreators.domain.events.validation import validate
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import get_settings
from pathcreators.spend.costs import spend_problem

REASON_MAX_LENGTH = 500


class WindowError(ValueError):
    """The change can't be made. ``code`` and ``message`` go to the API as they are."""

    def __init__(self, code: str, message: str, *, field: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.field = field


def token_hard_cap() -> timedelta:
    return get_settings(DeviceAuthSettings).hard_cap()


def latest_close(event: Event) -> datetime:
    """The latest AI access may be extended to: the event's end plus the token hard cap."""
    return event.ends_at + token_hard_cap()


def clean_reason(raw: str | None) -> str | None:
    text = " ".join((raw or "").split())
    if len(text) > REASON_MAX_LENGTH:
        raise WindowError(
            "reason_too_long",
            f"Keep the reason to {REASON_MAX_LENGTH} characters or fewer.",
            field="reason",
        )
    return text or None


async def _record(
    db: AsyncSession,
    event: Event,
    *,
    action: str,
    actor_id: uuid.UUID,
    previous: datetime,
    reason: str | None,
) -> None:
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action=action,
        target_type="event",
        target_id=event.id,
        event_id=event.id,
        details={
            "changed": {
                "window_closes_at": {
                    "from": previous.isoformat(),
                    "to": event.window_closes_at.isoformat(),
                }
            },
            "reason": reason,
        },
    )
    await outbox.emit(
        db,
        "event.updated",
        payload={
            "event_id": event.id,
            "changed": ["window_closes_at"],
            "window": action.removeprefix("event.window_"),
        },
        aggregate=("event", event.id),
        event_id=event.id,
    )
    await db.flush()
    await db.refresh(event)


async def close_early(
    db: AsyncSession,
    event: Event,
    *,
    actor_id: uuid.UUID,
    now: datetime,
    reason: str | None = None,
) -> None:
    """End AI access now. Only while it is open (409-style ``WindowError`` otherwise)."""
    reason = clean_reason(reason)
    state = status_of(event, now)
    if state is EventStatus.UPCOMING:
        raise WindowError(
            "window_not_open",
            "AI access for this event hasn't opened yet, so there is nothing to close. To "
            "change when it opens or closes, edit the event.",
        )
    if state is EventStatus.ENDED:
        raise WindowError("window_already_closed", "AI access for this event has already closed.")
    previous = event.window_closes_at
    closes = now.replace(microsecond=0)
    if closes < event.window_opens_at:  # opened less than a second ago
        closes = event.window_opens_at
    event.window_closes_at = closes
    event.window_closed_early_at = closes
    await _record(
        db,
        event,
        action="event.window_closed_early",
        actor_id=actor_id,
        previous=previous,
        reason=reason,
    )


async def extend(
    db: AsyncSession,
    event: Event,
    closes_at: datetime,
    *,
    actor_id: uuid.UUID,
    now: datetime,
    reason: str | None = None,
) -> None:
    """Move the close later, also after an early close (which reopens AI access) and past the
    event's end (up to ``latest_close``). The rest of the event's rules still hold."""
    reason = clean_reason(reason)
    closes_at = closes_at.replace(microsecond=0)
    if closes_at <= now:
        raise WindowError(
            "invalid_window",
            "Pick a time in the future for AI access to close.",
            field="closes_at",
        )
    if closes_at <= event.window_closes_at:
        raise WindowError(
            "invalid_window",
            "Pick a time later than when AI access closes now. To end it sooner, close it now.",
            field="closes_at",
        )
    current = draft_of(event)
    moved = dataclasses.replace(current, window_closes_at=closes_at)
    problems = validate(moved, now, previous=current, latest_close=latest_close(event))
    if "window_closes_at" in problems:
        raise WindowError("invalid_window", problems["window_closes_at"], field="closes_at")
    # A longer window costs more hosting and CI (COST-01): it must still fit in the cap.
    over_cap = await spend_problem(db, moved, event_id=event.id, previous=current)
    if over_cap:
        raise WindowError("invalid_window", over_cap, field="closes_at")
    previous = event.window_closes_at
    event.window_closes_at = closes_at
    event.window_closed_early_at = None
    await _record(
        db,
        event,
        action="event.window_extended",
        actor_id=actor_id,
        previous=previous,
        reason=reason,
    )
