"""``intake.reminders`` on the worker: hourly by default (INT-05). Queue a run now with
``python -m pathcreators.jobs defer intake.reminders`` (optionally
``--payload '{"event_id": "<uuid>"}'`` for one event)."""

from __future__ import annotations

import uuid
from typing import Any

from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.intake_summary.reminders import send_due_reminders
from pathcreators.domain.intake_summary.settings import IntakeReminderSettings
from pathcreators.integrations.email import EmailService, build_transport
from pathcreators.integrations.email.settings import EmailSettings
from pathcreators.jobs import JobContext, Retry, job
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import Settings, get_settings

REMINDERS_JOB = "intake.reminders"


@job(
    REMINDERS_JOB,
    every=get_settings(IntakeReminderSettings).intake_reminder_check_seconds,
    retry=Retry(max_attempts=5, base_seconds=60, max_seconds=1800),
)
async def send_reminders(ctx: JobContext, payload: dict[str, Any]) -> None:
    raw = payload.get("event_id")
    email = EmailService(
        build_transport(get_settings(EmailSettings), get_settings(Settings).environment)
    )
    try:
        await send_due_reminders(
            ctx.database,
            email=email,
            matrix=device_matrix(),
            settings=get_settings(IntakeReminderSettings),
            public_base_url=get_settings(AuthSettings).auth_public_base_url,
            event_id=uuid.UUID(str(raw)) if raw else None,
        )
    finally:
        await email.close()
