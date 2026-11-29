"""Intake reminder settings (INT-05; env ``PATHCREATORS_INTAKE_REMINDER_*``).

``PATHCREATORS_INTAKE_REMINDER_DAYS_BEFORE`` is a JSON list, for example ``[7, 2]`` (the
default) or ``[10, 3, 1]``. Each number is one reminder, sent that many days before the event
starts to everyone whose intake still needs something.
"""

from __future__ import annotations

from pydantic import Field, field_validator

from pathcreators.settings import ModuleSettings


class IntakeReminderSettings(ModuleSettings):
    intake_reminders_enabled: bool = True
    intake_reminder_days_before: list[int] = Field(default_factory=lambda: [7, 2])
    intake_reminder_check_seconds: int = Field(default=3600, ge=60, le=86_400)
    """How often the worker looks for reminders that are due. Must divide an hour or a day."""
    intake_reminder_stuck_minutes: int = Field(default=30, ge=5, le=10_080)
    """A reminder claimed this long ago and never confirmed sent is reported (error log and
    ``pathcreators_intake_reminders_stuck``); it is never resent automatically."""

    @field_validator("intake_reminder_days_before")
    @classmethod
    def _sorted_positive(cls, value: list[int]) -> list[int]:
        if not value:
            raise ValueError("give at least one number of days, or turn reminders off")
        if any(d <= 0 or d > 60 for d in value):
            raise ValueError("each reminder must be between 1 and 60 days before the event")
        return sorted(set(value), reverse=True)
