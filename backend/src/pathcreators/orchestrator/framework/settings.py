"""Orchestrator settings (env ``PATHCREATORS_ORCHESTRATOR_*``). Sizes are configuration
(NFR-07)."""

from __future__ import annotations

from pathcreators.settings import ModuleSettings


class OrchestratorSettings(ModuleSettings):
    orchestrator_enabled: bool = False
    """Run the reconcilers in this process. Only the worker (E05.S3) turns it on; the
    internet-facing API refuses it outside local and test (it holds no cluster or teams-DB
    credentials). The API only records requests; the worker carries them out."""
    orchestrator_requests_enabled: bool = True
    """The console may ask for provisioning, retries and maintenance (recorded for the
    worker). Off: status is shown, actions are refused."""
    orchestrator_provision_approved_teams: bool = True
    """The sweep also starts provisioning for approved teams that have no environment yet, so
    a missed ``team.approved`` never leaves a team without one."""

    orchestrator_max_attempts: int = 5
    """Automatic attempts per part before it gives up and alerts (PROV-02)."""
    orchestrator_backoff_base_seconds: float = 10.0
    orchestrator_backoff_max_seconds: float = 600.0
    orchestrator_step_timeout_seconds: float = 300.0
    orchestrator_sweep_interval_seconds: float = 60.0
    orchestrator_concurrency: int = 4
    """Teams reconciled at the same time in one process."""

    orchestrator_namespace_prefix: str = "team-"
    orchestrator_database_prefix: str = "t_"
