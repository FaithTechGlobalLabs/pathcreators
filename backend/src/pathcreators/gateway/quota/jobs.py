"""``quota.ensure_missing`` on the worker: every approved team has its AI quota.

A safety net for the ``team.approved`` subscriber (an event that failed for good, a team
approved before this feature existed). Runs every ``quota_sweep_seconds`` (5 min); queue a
run now with ``python -m pathcreators.jobs defer quota.ensure_missing``.
"""

from __future__ import annotations

from typing import Any

import structlog

from pathcreators.gateway.quota.provision import ensure_team_quota, teams_missing_quota
from pathcreators.gateway.quota.settings import QuotaSettings
from pathcreators.jobs import JobContext, Retry, job
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

SWEEP_JOB = "quota.ensure_missing"


@job(
    SWEEP_JOB,
    every=get_settings(QuotaSettings).quota_sweep_seconds,
    retry=Retry(max_attempts=3, base_seconds=30, max_seconds=300),
)
async def ensure_missing_quotas(ctx: JobContext, payload: dict[str, Any]) -> None:
    async with ctx.database.session() as db:
        missing = await teams_missing_quota(db)
        for team_id in missing:
            await ensure_team_quota(db, team_id)
        await db.commit()
    if missing:
        log.warning("quota.created_by_sweep", teams=len(missing))
