"""The platform's own jobs: outbox dispatch, expired-session purge, job-table cleanup and the
recovery of jobs a dead worker left behind (``jobs.retry_stalled``).

Feature jobs live in their features (``<feature>/jobs.py``); these three belong to no single
feature, or to a zone that only calls in (the auth purge's unit of work is
``security/auth/maintenance.purge_expired``).

**Outbox dispatch** (``outbox.dispatch``). The outbox (``pathcreators/outbox``) stays the
domain-event mechanism; the worker owns dispatch:

* after a commit that emitted events, the API (``api/jobs.py``) and the worker queue
  ``outbox.dispatch`` (``enqueue_dispatch``, set as the outbox's dispatch trigger). The
  queueing lock keeps one waiting run however many commits ask;
* a run drains everything due, then queues itself for the earliest retry (backoff or an
  expired lease), so a retry is punctual rather than waiting for the sweep;
* the periodic sweep (``PATHCREATORS_JOBS_OUTBOX_DISPATCH_SECONDS``, 60 s) catches anything
  else, so a lost trigger costs at most one interval;
* a run that fails (the database is down) is retried with backoff.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog

from pathcreators.db.session import Database
from pathcreators.jobs.registry import JobContext, job
from pathcreators.jobs.runner import ProcrastinateRunner, Retry
from pathcreators.jobs.settings import JobsSettings
from pathcreators.outbox import DispatchTrigger, drain
from pathcreators.outbox.dispatcher import next_retry_in
from pathcreators.security.auth.maintenance import purge_expired
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

OUTBOX_JOB = "outbox.dispatch"
AUTH_PURGE_JOB = "auth.purge_expired"
CLEANUP_JOB = "jobs.cleanup"
STALLED_JOB = "jobs.retry_stalled"
KEEP_SUCCEEDED_HOURS = 24

_settings = get_settings(JobsSettings)


@job(
    OUTBOX_JOB,
    every=_settings.jobs_outbox_dispatch_seconds,
    retry=Retry(max_attempts=6, base_seconds=5, max_seconds=300),
)
async def dispatch_outbox(ctx: JobContext, payload: dict[str, Any]) -> None:
    report = await drain(ctx.database)
    if report.claimed or report.failed:
        log.info(
            "outbox.drained",
            claimed=report.claimed,
            dispatched=report.dispatched,
            retrying=report.retrying,
            failed=report.failed,
        )
    delay = await next_retry_in(ctx.database)
    if delay is not None:
        await ctx.runner.defer(OUTBOX_JOB, lock=OUTBOX_JOB, run_at=datetime.now(UTC) + delay)


def enqueue_dispatch(runner: ProcrastinateRunner) -> DispatchTrigger:
    """The outbox's dispatch trigger for a process with ``runner``: queue a dispatch run.
    Never raises: the events are already committed, and the sweep finds them anyway."""

    async def trigger(database: Database) -> None:
        try:
            await runner.defer(OUTBOX_JOB, lock=OUTBOX_JOB)
        except Exception as exc:
            log.warning("outbox.enqueue_failed", error=type(exc).__name__)

    return trigger


@job(
    AUTH_PURGE_JOB,
    every=_settings.jobs_auth_purge_seconds,
    retry=Retry(max_attempts=3, base_seconds=30, max_seconds=600),
)
async def purge_auth(ctx: JobContext, payload: dict[str, Any]) -> None:
    """Delete expired sessions and old sign-in emails (``security/auth/maintenance``)."""
    idle = get_settings(AuthSettings).auth_session_idle_seconds
    async with ctx.database.session() as db:
        result = await purge_expired(db, idle_seconds=idle)
    log.info("auth.purged", sessions=result.sessions, sign_in_emails=result.sign_in_emails)


@job(CLEANUP_JOB, every=3600, retry=Retry(max_attempts=3, base_seconds=60, max_seconds=600))
async def cleanup_jobs(ctx: JobContext, payload: dict[str, Any]) -> None:
    """Forget succeeded jobs after a day. Failed ones stay: they are the job log."""
    await ctx.runner.delete_old_jobs(hours=KEEP_SUCCEEDED_HOURS)


@job(STALLED_JOB, every=60, timeout=50, periodic_lock=False)
async def retry_stalled_jobs(ctx: JobContext, payload: dict[str, Any]) -> None:
    """Free the jobs (and their locks) a dead worker left in ``doing`` (``runner.py``,
    "Stalled jobs"). No lock of its own, so it never waits behind a stalled one."""
    await ctx.runner.retry_stalled()
