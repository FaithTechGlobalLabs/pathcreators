"""Team-context settings (env ``PATHCREATORS_TEAM_CONTEXT_*``). No secrets."""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class TeamContextSettings(ModuleSettings):
    team_context_collect: bool | None = None
    """Run the log collector job. Unset: wherever the orchestrator runs (the worker, which
    holds the cluster identity it needs)."""
    team_context_collect_seconds: int = 30
    """How often recent logs are read (HOST-05: within a minute). Must divide a minute."""
    team_context_snapshot_ttl_seconds: int = Field(default=600, ge=60)
    """How long a reading is kept (Redis). Logs are never stored anywhere else."""
    team_context_log_lines: int = Field(default=100, ge=1, le=1000)
    """Last lines per container (and per previous run of a restarted container)."""
    team_context_log_bytes: int = Field(default=16_384, ge=1024, le=262_144)
    """Bytes per container read from the cluster."""
    team_context_log_total_bytes: int = Field(default=49_152, ge=4096, le=524_288)
    """All the logs of one team, after redaction (what Claude and the page get)."""
    team_context_max_pods: int = Field(default=4, ge=1, le=20)
    team_context_build_lines: int = Field(default=150, ge=10, le=2000)
    """Lines of a failed deploy's output kept."""
    team_context_build_bytes: int = Field(default=24_576, ge=2048, le=262_144)
    team_context_build_download_bytes: int = Field(default=262_144, ge=8192, le=4_194_304)
    """How much of the end of a job's log is downloaded from GitHub."""
    team_context_line_chars: int = Field(default=2000, ge=80)
    """A longer line is cut (minified bundles, base64 dumps)."""
    team_context_concurrency: int = Field(default=4, ge=1, le=32)
    """Teams read at once (and the log reader's own threads)."""
    team_context_team_deadline_seconds: float = Field(default=15.0, ge=2, le=120)
    """One team's reading stops starting new requests after this long."""
