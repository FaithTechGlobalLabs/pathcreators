"""Per-request metadata (GW-05, GW-10): who, when, sizes, model, upstream, outcome, tokens.

``UsageRecord`` has no field that could hold content. ``LogUsageSink`` writes one log line
per request; the gateway wraps it in ``gateway.metering.MeteringSink``, which prices each
record, settles the team's quota and stores it in batches (E06.S3).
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
    client_disconnected, drained (cut at the end of a shutdown drain), no_upstream,
    internal_error."""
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
    record_id: uuid.UUID = field(default_factory=uuid.uuid4)
    """Made when the request arrives: the usage row's idempotency key (a retried database
    write never counts a request twice)."""
    quota_lease: str | None = None
    """The quota step's lease (E06.S3): the metering sink settles it with the real cost."""
    quota_reserved_micros: int = 0
    """What the lease reserved (and what an abandoned request is charged, F-11)."""
    max_output_tokens: int = 0
    """The request's ``max_tokens``: the most output it could have produced, so the cap on an
    estimated charge (E14.S6 R-21). 0 when the request named none."""
    web_search_requests: int = 0
    """Server-side web searches the model ran (``usage.server_tool_use``), charged per search
    on top of tokens (E14.S6 F-11). Web fetch has no fee of its own: its tokens are counted."""
    abandoned: bool = False
    """The builder went away before any of the answer reached them, so no usage is known: the
    request is charged what it reserved, not $0 (F-11)."""
    output_estimated: bool = False
    """The stream was cut before the API's final usage arrived, so ``output_tokens`` is an
    estimate from the streamed text (about 4 characters per token)."""
    cost_micros: int = 0
    """What the request cost, in micro-dollars (D-06), priced by the metering sink."""
    price_ref: str = ""
    """Which ``model_prices`` row it was priced at."""


class UsageSink(Protocol):
    async def record(self, usage: UsageRecord) -> None: ...


class InFlightHooks(Protocol):
    """Quota calls while a request is in flight (``gateway.quota.service.QuotaHooks``)."""

    async def top_up(
        self, usage: UsageRecord, model: str, max_tokens: int, request_bytes: int
    ) -> None: ...

    async def renew(self, usage: UsageRecord) -> None: ...


class LogUsageSink:
    async def record(self, usage: UsageRecord) -> None:
        fields = {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in asdict(usage).items()}
        log.info("gateway.request", **fields)
