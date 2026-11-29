"""The event close jobs on the worker (E13.S1).

* ``event_close.cut_off`` (every ``PATHCREATORS_EVENT_CLOSE_CHECK_SECONDS``, 60 s): for every
  event whose AI window closed, at its time or early, more than the builder-token grace period
  ago, record the close and revoke its builder tokens (``gateway/window/close.py``). The
  gateways refuse from the close second regardless. Idempotent, safe to re-run.
* ``event_close.reminders`` (every ``PATHCREATORS_EVENT_CLOSE_REMINDER_CHECK_SECONDS``, 300 s):
  the T-24 h and T-1 h close reminders (``reminders.py``).

Queue a run now with ``python -m pathcreators.jobs defer event_close.cut_off`` (or
``event_close.reminders``), optionally ``--payload '{"event_id": "<uuid>"}'`` for one event.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.event_close.reminders import send_due_reminders
from pathcreators.event_close.settings import EventCloseSettings
from pathcreators.gateway.window.close import close_due_events
from pathcreators.integrations.email import EmailService, build_transport
from pathcreators.integrations.email.settings import EmailSettings
from pathcreators.jobs import JobContext, Retry, job
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import Settings, get_settings

CUT_OFF_JOB = "event_close.cut_off"
REMINDERS_JOB = "event_close.reminders"

_settings = get_settings(EventCloseSettings)


def _event_id(payload: dict[str, Any]) -> uuid.UUID | None:
    raw = payload.get("event_id")
    return uuid.UUID(str(raw)) if raw else None


@job(
    CUT_OFF_JOB,
    every=_settings.event_close_check_seconds,
    retry=Retry(max_attempts=5, base_seconds=10, max_seconds=300),
)
async def cut_off(ctx: JobContext, payload: dict[str, Any]) -> None:
    settings = get_settings(EventCloseSettings)
    await close_due_events(
        ctx.database,
        now=datetime.now(UTC),
        grace=get_settings(DeviceAuthSettings).grace(),
        lookback=timedelta(hours=settings.event_close_lookback_hours),
        event_id=_event_id(payload),
    )


@job(
    REMINDERS_JOB,
    every=_settings.event_close_reminder_check_seconds,
    retry=Retry(max_attempts=5, base_seconds=60, max_seconds=900),
)
async def send_reminders(ctx: JobContext, payload: dict[str, Any]) -> None:
    email = EmailService(
        build_transport(get_settings(EmailSettings), get_settings(Settings).environment)
    )
    try:
        await send_due_reminders(
            ctx.database,
            email=email,
            settings=get_settings(EventCloseSettings),
            public_base_url=get_settings(AuthSettings).auth_public_base_url,
            policy=get_settings(ClosePolicySettings),
            event_id=_event_id(payload),
        )
    finally:
        await email.close()
