"""Event close settings (E13.S1; env ``PATHCREATORS_EVENT_CLOSE_*``).

The close policy's periods, which the reminders describe once it is on, live in the shared
``pathcreators.close_policy`` (D-10, E13.S2).
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class EventCloseSettings(ModuleSettings):
    event_close_check_seconds: int = Field(default=60, ge=10, le=3600)
    """How often the worker looks for windows that have closed. Must divide a minute or an
    hour. Access already ends at the gateways on the second; this is how soon builder tokens
    are revoked and ``event.access_closed`` goes out."""
    event_close_lookback_hours: int = Field(default=72, ge=1, le=24 * 30)
    """Only windows that closed this recently are handled (a worker down for longer skips
    them; their tokens expired by themselves within a day of the event's end)."""

    event_close_reminders_enabled: bool = True
    event_close_reminder_check_seconds: int = Field(default=300, ge=60, le=3600)
    """How often the worker looks for close reminders that are due. Must divide an hour."""
    event_close_reminder_stuck_minutes: int = Field(default=30, ge=5, le=10_080)
    """A reminder claimed this long ago and never confirmed sent is reported (error log and
    ``pathcreators_event_close_reminders_stuck``); it is never resent automatically."""
