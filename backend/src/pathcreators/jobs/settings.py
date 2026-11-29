"""Background job settings (env ``PATHCREATORS_JOBS_*``). Sizes are configuration (NFR-07).

==============================================  ===============================================
Environment variable                            Meaning
==============================================  ===============================================
``PATHCREATORS_JOBS_OUTBOX_VIA_WORKER``         The API hands outbox dispatch to the worker:
                                                after a commit it queues ``outbox.dispatch``
                                                instead of draining in its own process. On
                                                wherever a worker runs (the chart sets it);
                                                off for ``just up`` without a worker.
``PATHCREATORS_JOBS_CONCURRENCY``               Jobs one worker runs at the same time (8)
``PATHCREATORS_JOBS_TIMEOUT_SECONDS``           One run's time limit unless the job sets its
                                                own (1200)
``PATHCREATORS_JOBS_OUTBOX_DISPATCH_SECONDS``   How often the worker sweeps the outbox for
                                                retries and leftovers (60)
``PATHCREATORS_JOBS_AUTH_PURGE_SECONDS``        How often expired sessions are deleted (3600)
``PATHCREATORS_JOBS_HEALTH_PORT``               ``/healthz`` port (``PORT``, else 8000)
``PATHCREATORS_JOBS_HEALTH_HOST``               address it binds: 0.0.0.0 in a cluster (the
                                                pod IP), else 127.0.0.1
``PATHCREATORS_JOBS_SHUTDOWN_GRACE_SECONDS``    how long running jobs get after SIGTERM (20)
==============================================  ===============================================
"""

from __future__ import annotations

import os

from pydantic import Field

from pathcreators.settings import ModuleSettings


def _default_health_port() -> int:
    return int(os.environ.get("PORT") or 8000)


def _default_health_host() -> str:
    # In a pod the kubelet probes the pod IP (NetworkPolicy admits nobody else); anywhere
    # else, loopback only.
    return "0.0.0.0" if os.environ.get("KUBERNETES_SERVICE_HOST") else "127.0.0.1"  # noqa: S104


class JobsSettings(ModuleSettings):
    jobs_outbox_via_worker: bool = False
    jobs_concurrency: int = Field(default=8, ge=1, le=64)
    jobs_timeout_seconds: float = Field(default=1200.0, gt=0, le=86_400)
    jobs_outbox_dispatch_seconds: int = Field(default=60, ge=1, le=86_400)
    jobs_auth_purge_seconds: int = Field(default=3600, ge=60, le=86_400)
    jobs_health_port: int = Field(default_factory=_default_health_port, ge=0, le=65535)
    jobs_health_host: str = Field(default_factory=_default_health_host)
    jobs_shutdown_grace_seconds: float = Field(default=20.0, gt=0, le=600)
    """Running jobs get this long after SIGTERM, then are cancelled (and retried if they
    retry). Keep the pod's terminationGracePeriodSeconds above it (the chart: 45)."""
    jobs_queue_depth_seconds: float = Field(default=15.0, gt=0, le=3600)
    """How often the worker reports ``pathcreators_job_queue_depth``."""
    jobs_pool_size: int = Field(default=10, ge=2, le=100)
    """Postgres connections the worker's queue client may hold (one listens for new jobs)."""
