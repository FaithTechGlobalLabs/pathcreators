"""The outbox's part of the API's start-up and shutdown (``pathcreators.api.outbox``).

* **Start-up:** drain once, in the background, so events left behind by a process that died
  between commit and dispatch (or whose retry timer died with it) are not stranded until the
  next change. Off with ``PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP=false``.
* **Shutdown:** let that drain finish (it is short: one batch per round, each event in its own
  short transactions), for at most ``SHUTDOWN_WAIT_SECONDS``; only then cancel it, and wait
  for the cancellation, so no event is cut off between its subscribers and its finish and
  every connection is back in the pool before the engine is disposed. Then cancel the retry
  timer the same way.

The drain task is ``app.state.outbox_startup_drain`` (tests wait on it).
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

SHUTDOWN_WAIT_SECONDS = 10.0


@asynccontextmanager
async def outbox_lifespan(app: FastAPI) -> AsyncIterator[None]:
    database: Database | None = getattr(app.state, "database", None)
    startup: asyncio.Task[None] | None = None
    if database is not None and get_settings(OutboxSettings).outbox_drain_on_startup:
        startup = asyncio.create_task(run_in_process(database), name="outbox-startup-drain")
    app.state.outbox_startup_drain = startup
    try:
        yield
    finally:
        if startup is not None and not startup.done():
            # wait_for cancels on timeout and waits for the cancellation to finish.
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(startup, SHUTDOWN_WAIT_SECONDS)
        await stop_scheduled_retry()
