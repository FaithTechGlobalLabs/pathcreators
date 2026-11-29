"""No endpoints: this router plugs the job queue into the API's lifespan.

With ``PATHCREATORS_JOBS_OUTBOX_VIA_WORKER`` on (wherever a worker runs; the chart sets it),
the API hands outbox dispatch to the worker: after a commit that emitted domain events it
queues ``outbox.dispatch`` (a row in Postgres and a NOTIFY the worker wakes on) instead of
running subscribers in the web process. Set ``PATHCREATORS_OUTBOX_IN_PROCESS_RETRY=false``
and ``PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP=false`` there too: the worker owns retries and
drains at its own start. Off (``just up`` without a worker), the outbox keeps dispatching in
process. See ``pathcreators/jobs/README.md``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI

from pathcreators.db.settings import DatabaseSettings
from pathcreators.jobs.builtin import enqueue_dispatch
from pathcreators.jobs.runner import ProcrastinateRunner
from pathcreators.jobs.settings import JobsSettings
from pathcreators.outbox import set_dispatch_trigger
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)


@asynccontextmanager
async def jobs_lifespan(app: FastAPI) -> AsyncIterator[None]:
    url = get_settings(DatabaseSettings).database_url
    app.state.job_queue = None
    if not get_settings(JobsSettings).jobs_outbox_via_worker or url is None:
        yield
        return
    # Only defers: no handlers, no worker loop. Two connections are plenty.
    queue = ProcrastinateRunner.for_database(
        url.get_secret_value(), application_name="pathcreators-api", pool_size=2
    )
    await queue.open()
    app.state.job_queue = queue
    set_dispatch_trigger(enqueue_dispatch(queue))
    log.info("jobs.outbox_via_worker")
    try:
        yield
    finally:
        set_dispatch_trigger(None)
        app.state.job_queue = None
        await queue.close()


router = APIRouter(lifespan=jobs_lifespan)
