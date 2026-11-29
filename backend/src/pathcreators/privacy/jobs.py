"""``privacy.retention``: apply every scheduled retention policy (``retention.py``), hourly by
default (``PATHCREATORS_PRIVACY_RETENTION_INTERVAL_SECONDS``). Each policy is idempotent: a
retry, or two runs close together, just finds nothing more to remove."""

from __future__ import annotations

from typing import Any

import structlog

from pathcreators.jobs import JobContext, Retry, job
from pathcreators.privacy.retention import run_retention
from pathcreators.privacy.settings import PrivacySettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

RETENTION_JOB = "privacy.retention"


@job(
    RETENTION_JOB,
    every=get_settings(PrivacySettings).privacy_retention_interval_seconds,
    retry=Retry(max_attempts=3, base_seconds=60, max_seconds=900),
)
async def apply_retention(ctx: JobContext, payload: dict[str, Any]) -> None:
    outcomes = await run_retention(ctx.database, scheduled_only=True)
    removed = {o.policy: o.removed for o in outcomes if o.removed}
    if removed:
        log.info("privacy.retention_run", removed=removed)
