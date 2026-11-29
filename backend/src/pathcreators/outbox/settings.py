"""Settings for the outbox dispatcher. Each is read from ``PATHCREATORS_<FIELD>`` (upper case).

==============================================  ===============================================
Environment variable                            Meaning
==============================================  ===============================================
``PATHCREATORS_OUTBOX_MAX_ATTEMPTS``            Attempts before an event is marked failed
                                                (default 8)
``PATHCREATORS_OUTBOX_RETRY_BASE_SECONDS``      First retry delay; doubles each time, capped at
                                                an hour (default 5)
``PATHCREATORS_OUTBOX_BATCH_SIZE``              Events claimed per dispatch round (default 50)
``PATHCREATORS_OUTBOX_SUBSCRIBER_TIMEOUT_SECONDS``  How long one subscriber may take before it
                                                counts as failed (default 60)
``PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP``        The API drains the outbox once when it starts
                                                (default true)
``PATHCREATORS_OUTBOX_IN_PROCESS_RETRY``        The in-process dispatcher schedules its own
                                                retries (default true). Off once the job runner
                                                owns dispatch.
==============================================  ===============================================
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class OutboxSettings(ModuleSettings):
    outbox_max_attempts: int = Field(default=8, ge=1, le=100)
    outbox_retry_base_seconds: float = Field(default=5.0, gt=0, le=3600)
    outbox_batch_size: int = Field(default=50, ge=1, le=1000)
    outbox_subscriber_timeout_seconds: float = Field(default=60.0, gt=0, le=3600)
    outbox_in_process_retry: bool = True
    outbox_drain_on_startup: bool = True
