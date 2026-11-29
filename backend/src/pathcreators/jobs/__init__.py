"""Background jobs (zone be-jobs): the Procrastinate worker and the job extension point.

A feature adds a job with one private file, ``<feature>/jobs.py``::

    from pathcreators.jobs import JobContext, Retry, job

    @job("intake.reminders", every=3600, retry=Retry(max_attempts=5))
    async def send_reminders(ctx: JobContext, payload: dict[str, Any]) -> None: ...

See ``README.md`` for the worker, retries, schedules and the outbox hand-over.
"""

from pathcreators.jobs.registry import JobContext, JobSpec, job, job_registry, load_jobs
from pathcreators.jobs.runner import ProcrastinateRunner, Retry, UnknownJobError, every_to_cron

__all__ = [
    "JobContext",
    "JobSpec",
    "ProcrastinateRunner",
    "Retry",
    "UnknownJobError",
    "every_to_cron",
    "job",
    "job_registry",
    "load_jobs",
]
