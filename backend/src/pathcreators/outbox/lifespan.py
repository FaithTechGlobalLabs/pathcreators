"""The outbox's part of the API's start-up and shutdown (``pathcreators.api.outbox``).

* **Start-up:** drain once, in the background, so events left behind by a process that died
  between commit and dispatch (or whose retry timer died with it) are not stranded until the
  next change. Off with ``PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP=false``.
* **Shutdown:** stop that drain if it is still running, and cancel the retry timer.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from pathcreators.db.session import Database
from pathcreators.outbox.dispatcher import run_in_process, stop_scheduled_retry
from pathcreators.outbox.settings import OutboxSettings
from pathcreators.settings import get_settings


@asynccontextmanager
async def outbox_lifespan(app: FastAPI) -> AsyncIterator[None]:
    database: Database | None = getattr(app.state, "database", None)
    startup: asyncio.Task[None] | None = None
    if database is not None and get_settings(OutboxSettings).outbox_drain_on_startup:
        startup = asyncio.create_task(run_in_process(database), name="outbox-startup-drain")
    try:
        yield
    finally:
        if startup is not None and not startup.done():
            startup.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await startup
        await stop_scheduled_retry()
