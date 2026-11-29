"""Settings for usage metering (the settings extension point, GW-05)."""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class MeteringSettings(ModuleSettings):
    metering_flush_seconds: float = Field(default=5.0, gt=0, le=60)
    """How often the gateway writes buffered usage records to the database. GW-05 asks for
    usage on the console within 5 minutes; this keeps it within seconds."""
    metering_batch_size: int = Field(default=500, ge=1, le=10_000)
    """Records per database write (a full batch is written at once, not on the timer)."""
    metering_max_buffer: int = Field(default=50_000, ge=100)
    """Records kept in memory while the database is unreachable. Beyond it the oldest are
    dropped (logged as an error); the live quota counters in Redis are unaffected."""
    metering_price_cache_seconds: float = Field(default=60.0, ge=0)
    """How long the gateway keeps the price table in memory (a new price applies within it)."""
    metering_builder_detail_days: int = Field(default=30, ge=0)
    """Days after an event ends that usage records keep *who* made each request (builder and
    token ids). Then the ``usage.records`` retention policy clears them: the rows stay, with
    their team, event, model, upstream, tokens and cost, so per-team and per-event usage is
    kept (D-10's 30-day window; NFR-11)."""
    metering_usage_record_days: int | None = Field(default=None, ge=1)
    """Days after an event ends that the (anonymised) per-request rows are kept at all. Unset:
    kept. Team totals in ``team_quotas`` are never deleted by this."""
