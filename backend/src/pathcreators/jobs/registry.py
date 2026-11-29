"""The background-job extension point.

A feature adds a job with one private file, ``<feature>/jobs.py``, anywhere under
``backend/src/pathcreators/``; nothing central is edited::

    from pathcreators.jobs import JobContext, Retry, job


    @job("intake.reminders", every=3600, retry=Retry(max_attempts=5))
    async def send_reminders(ctx: JobContext, payload: dict[str, Any]) -> None:
        async with ctx.database.session() as db:
            ...

The worker imports every module called ``jobs`` (``load_jobs``) and registers each job on its
runner. ``every`` (seconds) also runs it periodically with an empty payload; it must divide a
minute, an hour or a day. Anyone may queue a job by name (``ctx.runner.defer(...)``, or
``python -m pathcreators.jobs defer <name>``).

**Jobs must be idempotent.** A job can run more than once (a retry after a failure part-way
through, a worker that died mid-run), so key what it does on something stable and check
before acting. They must be ``async`` and never block the event loop.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib import import_module
from typing import TYPE_CHECKING, Any

import structlog

from pathcreators.discovery import walk_modules
from pathcreators.jobs.runner import Retry

if TYPE_CHECKING:
    from pathcreators.db.session import Database
    from pathcreators.jobs.runner import ProcrastinateRunner

log = structlog.get_logger(__name__)

MODULE_NAME = "jobs"


@dataclass(frozen=True)
class JobContext:
    """What a job gets besides its payload."""

    database: Database
    runner: ProcrastinateRunner


JobFunction = Callable[[JobContext, dict[str, Any]], Awaitable[None]]


@dataclass(frozen=True)
class JobSpec:
    name: str
    function: JobFunction
    every: float | None = None
    retry: Retry | None = None
    timeout: float | None = None
    periodic_lock: bool = True


class DuplicateJobError(ValueError):
    pass


class JobRegistry:
    def __init__(self) -> None:
        self._by_name: dict[str, JobSpec] = {}

    def add(self, spec: JobSpec) -> None:
        existing = self._by_name.get(spec.name)
        if existing is not None and existing.function is not spec.function:
            raise DuplicateJobError(f"two jobs are called {spec.name!r}")
        self._by_name[spec.name] = spec

    def remove(self, name: str) -> None:
        self._by_name.pop(name, None)

    def specs(self) -> list[JobSpec]:
        return [self._by_name[n] for n in sorted(self._by_name)]


job_registry = JobRegistry()


def job(
    name: str,
    *,
    every: float | None = None,
    retry: Retry | None = None,
    timeout: float | None = None,
    periodic_lock: bool = True,
) -> Callable[[JobFunction], JobFunction]:
    """Register the decorated coroutine as a background job (see the module docstring)."""

    def register(function: JobFunction) -> JobFunction:
        job_registry.add(JobSpec(name, function, every, retry, timeout, periodic_lock))
        return function

    return register


def install_jobs(runner: ProcrastinateRunner, context: JobContext) -> list[str]:
    """Register every job from the registry on ``runner``. Returns their names."""

    def bound(spec: JobSpec) -> Callable[[dict[str, Any]], Awaitable[None]]:
        async def handler(payload: dict[str, Any]) -> None:
            await spec.function(context, payload)

        return handler

    names = []
    for spec in job_registry.specs():
        runner.register(
            spec.name,
            bound(spec),
            every=spec.every,
            retry=spec.retry,
            timeout=spec.timeout,
            periodic_lock=spec.periodic_lock,
        )
        names.append(spec.name)
    return names


_loaded = False


def load_jobs(*, force: bool = False) -> list[str]:
    """Import every ``jobs`` module under ``pathcreators`` (once per process), plus the
    platform's own (``pathcreators.jobs.builtin``). A broken module raises, like a broken
    router stops the API."""
    global _loaded
    if _loaded and not force:
        return []
    import pathcreators

    imported = []
    for module in ["pathcreators.jobs.builtin", *walk_modules(pathcreators)]:
        parts = module.split(".")
        is_feature_jobs = parts[-1] == MODULE_NAME and parts[1] != MODULE_NAME
        if module != "pathcreators.jobs.builtin" and not is_feature_jobs:
            continue
        try:
            import_module(module)
        except Exception:
            log.exception("jobs.import_failed", module=module)
            raise
        imported.append(module)
    _loaded = True
    return imported
