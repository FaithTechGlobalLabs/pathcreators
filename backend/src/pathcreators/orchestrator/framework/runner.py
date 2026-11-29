"""A small job-runner interface, and an in-process implementation of it.

The orchestrator only ever talks to ``JobRunner``. E05.S3 brings Procrastinate (the plan's
queue, implementation-plan §3.2); its adapter maps one to one:

=====================================  ==================================================
``JobRunner``                           Procrastinate
=====================================  ==================================================
``register(name, handler)``             ``app.task(name=name)(handler)``
``register(..., every=s)``              ``app.periodic(cron=...)`` on the same task
``defer(name, payload, lock, run_at)``  ``task.configure(queueing_lock=lock, lock=lock,
                                        schedule_at=run_at).defer_async(**payload)``
``start()`` / ``stop()``                the worker (``app.run_worker_async``)
=====================================  ==================================================

So the semantics here are Procrastinate's:

* **queueing lock**: at most one *waiting* job per ``lock``. Deferring again while one waits
  keeps one job, due at the earlier of the two times. (A job that is already running does not
  count, so a change made during a run is picked up by the next one.)
* **lock**: jobs with the same ``lock`` never run at the same time.
* Handlers are retried by the *orchestrator* (with its own backoff and per-part attempt counts
  in the database, PROV-02), not by the runner, so moving to Procrastinate changes nothing
  about retries. A handler that raises is logged and dropped.

``InProcessRunner`` runs jobs as asyncio tasks in the current process, at most
``concurrency`` at a time. One job failing, hanging (``job_timeout``) or crashing never stops
the others (PROV-04). Its queue is in memory: jobs waiting at shutdown are lost, which is why
the orchestrator also runs a periodic sweep that re-derives every due job from the database.
"""

from __future__ import annotations

import asyncio
import contextlib
import heapq
import itertools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import structlog

from pathcreators.observability.metrics import declare_jobs, track_job

log = structlog.get_logger(__name__)

JobHandler = Callable[[dict[str, Any]], Awaitable[None]]


class JobRunner(Protocol):
    def register(self, name: str, handler: JobHandler, *, every: float | None = None) -> None:
        """Make ``name`` runnable. With ``every`` (seconds), also run it periodically with an
        empty payload."""

    async def defer(
        self,
        name: str,
        payload: dict[str, Any] | None = None,
        *,
        lock: str | None = None,
        run_at: datetime | None = None,
    ) -> None:
        """Queue a job (see the module docstring for ``lock``)."""

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


class UnknownJobError(KeyError):
    pass


@dataclass(order=True)
class _Queued:
    run_at: float
    seq: int
    name: str = field(compare=False)
    payload: dict[str, Any] = field(compare=False)
    lock: str | None = field(compare=False)
    cancelled: bool = field(default=False, compare=False)


class InProcessRunner:
    """``JobRunner`` on asyncio tasks in this process (see the module docstring)."""

    def __init__(
        self,
        *,
        concurrency: int = 4,
        job_timeout: float | None = 600.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self._handlers: dict[str, JobHandler] = {}
        self._periodic: dict[str, float] = {}
        self._heap: list[_Queued] = []
        self._waiting: dict[str, _Queued] = {}
        self._running_locks: set[str] = set()
        self._running: set[asyncio.Task[None]] = set()
        self._seq = itertools.count()
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._semaphore = asyncio.Semaphore(concurrency)
        self._timeout = job_timeout
        self._loop_task: asyncio.Task[None] | None = None
        self._periodic_tasks: list[asyncio.Task[None]] = []
        self._clock = clock or (lambda: asyncio.get_running_loop().time())
        self._started = False

    # --- JobRunner ----------------------------------------------------------------------

    def register(self, name: str, handler: JobHandler, *, every: float | None = None) -> None:
        if name in self._handlers:
            raise ValueError(f"job {name!r} is already registered")
        self._handlers[name] = handler
        if every is not None:
            if every <= 0:
                raise ValueError("every must be positive")
            self._periodic[name] = every
        declare_jobs(name)

    async def defer(
        self,
        name: str,
        payload: dict[str, Any] | None = None,
        *,
        lock: str | None = None,
        run_at: datetime | None = None,
    ) -> None:
        if name not in self._handlers:
            raise UnknownJobError(name)
        due = self._clock()
        if run_at is not None:
            due += max(0.0, (run_at - datetime.now(UTC)).total_seconds())
        if lock is not None and lock in self._waiting:
            existing = self._waiting[lock]
            if existing.run_at <= due:
                return
            existing.cancelled = True
        job = _Queued(due, next(self._seq), name, dict(payload or {}), lock)
        heapq.heappush(self._heap, job)
        if lock is not None:
            self._waiting[lock] = job
        self._idle.clear()
        self._wake.set()

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._loop_task = asyncio.create_task(self._loop(), name="jobs-in-process")
        for name, every in self._periodic.items():
            self._periodic_tasks.append(
                asyncio.create_task(self._every(name, every), name=f"jobs-every-{name}")
            )
        log.info("jobs.runner_started", runner="in-process", jobs=sorted(self._handlers))

    async def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        tasks = [t for t in (self._loop_task, *self._periodic_tasks) if t is not None]
        for task in tasks:
            task.cancel()
        for task in list(self._running):
            task.cancel()
        for task in [*tasks, *self._running]:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._periodic_tasks.clear()
        self._loop_task = None
        log.info("jobs.runner_stopped", dropped=sum(1 for j in self._heap if not j.cancelled))

    # --- test helpers -------------------------------------------------------------------

    async def wait_idle(self, within: float = 30.0) -> None:
        """Wait until no job is queued (due now or later) or running."""
        async with asyncio.timeout(within):
            while True:
                await self._idle.wait()
                if self._is_idle():
                    return
                self._idle.clear()

    def queued(self) -> list[tuple[str, dict[str, Any]]]:
        return [(j.name, j.payload) for j in sorted(self._heap) if not j.cancelled]

    # --- internals ----------------------------------------------------------------------

    def _is_idle(self) -> bool:
        busy = any(not t.done() and t is not asyncio.current_task() for t in self._running)
        return not busy and not any(not j.cancelled for j in self._heap)

    async def _every(self, name: str, every: float) -> None:
        while True:
            await self.defer(name, {}, lock=f"periodic:{name}")
            await asyncio.sleep(every)

    def _next_runnable(self, now: float) -> tuple[_Queued | None, float | None]:
        """Pop the first due job whose lock is free; else say how long until one is due."""
        skipped: list[_Queued] = []
        found: _Queued | None = None
        wait: float | None = None
        while self._heap:
            job = heapq.heappop(self._heap)
            if job.cancelled:
                continue
            if job.run_at > now:
                wait = job.run_at - now
                heapq.heappush(self._heap, job)
                break
            if job.lock is not None and job.lock in self._running_locks:
                skipped.append(job)
                continue
            found = job
            break
        for job in skipped:
            heapq.heappush(self._heap, job)
        return found, wait

    async def _loop(self) -> None:
        while True:
            await self._semaphore.acquire()
            job, wait = self._next_runnable(self._clock())
            if job is None:
                self._semaphore.release()
                if self._is_idle():
                    self._idle.set()
                self._wake.clear()
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(wait):
                        await self._wake.wait()
                continue
            if job.lock is not None:
                self._waiting.pop(job.lock, None)
                self._running_locks.add(job.lock)
            task = asyncio.create_task(self._run(job), name=f"job-{job.name}")
            self._running.add(task)
            task.add_done_callback(self._running.discard)

    async def _run(self, job: _Queued) -> None:
        try:
            with track_job(job.name):
                async with asyncio.timeout(self._timeout):
                    await self._handlers[job.name](job.payload)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:  # one job never takes the runner down
            log.exception("jobs.failed", job_name=job.name, error=type(exc).__name__)
        finally:
            if job.lock is not None:
                self._running_locks.discard(job.lock)
            self._semaphore.release()
            self._wake.set()
            if self._is_idle():
                self._idle.set()
