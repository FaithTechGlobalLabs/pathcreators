"""Per-request metadata (GW-05, GW-10): who, when, sizes, model, upstream, outcome, tokens.

``UsageRecord`` has no field that could hold content. ``LogUsageSink`` writes one log line
per request; E06.S3 (metering) registers a sink that stores records and prices them.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from typing import Protocol

import structlog

log = structlog.get_logger("pathcreators.gateway.usage")


@dataclass
class UsageRecord:
    route: str
    started_at: float
    builder_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    event_id: uuid.UUID | None = None
    token_id: uuid.UUID | None = None
    status: int = 0
    outcome: str = ""
    """ok, denied:<code>, refused:<code>, upstream_error, truncated, upstream_dropped,
    client_disconnected, no_upstream, internal_error."""
    requested_model: str = ""
    served_model: str = ""
    upstream: str = ""
    stream: bool = False
    request_bytes: int = 0
    response_bytes: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    complete: bool = False
    duration_s: float = 0.0
    attempts: list[str] = field(default_factory=list)


class UsageSink(Protocol):
    async def record(self, usage: UsageRecord) -> None: ...


class LogUsageSink:
    async def record(self, usage: UsageRecord) -> None:
        fields = {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in asdict(usage).items()}
        log.info("gateway.request", **fields)
