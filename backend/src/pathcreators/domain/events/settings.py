"""Settings for events (EVT-01, EVT-02).

Until the upstream pool exists (E06.S2, GW-12) and admins can edit capacity as data (E12.S4),
upstream capacity is configuration. Each field is read from ``PATHCREATORS_<FIELD>`` (upper
case). Leave a capacity unset and the estimate says that measure "isn't set" instead of
guessing; set it to 0 and the estimate says there is no capacity.

==================================================  ==========================================
Environment variable                                Meaning
==================================================  ==========================================
``PATHCREATORS_CAPACITY_AI_TOKENS_PER_HOUR``        Claude tokens per hour across every
                                                    upstream key (input + output)
``PATHCREATORS_CAPACITY_AI_REQUESTS_PER_HOUR``      Claude requests per hour across every key
``PATHCREATORS_CAPACITY_AI_CONCURRENT_BUILDERS``    Builders who can work with Claude at the
                                                    same time without hitting rate limits
``PATHCREATORS_CAPACITY_DESIGN_REQUESTS_PER_HOUR``  Mobbin calls per hour the organisation
                                                    licence allows (A-3)
``PATHCREATORS_CAPACITY_PEAK_FACTOR``               How much busier the busiest hour is than
                                                    the average one (default 2.0)
``PATHCREATORS_EVENTS_DEFAULT_TIMEZONE``            IANA time zone new events start with
                                                    (default ``UTC``)
==================================================  ==========================================
"""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator

from pathcreators.settings import ModuleSettings


def is_timezone(name: str) -> bool:
    """A real IANA zone name like ``Asia/Beirut`` (not an abbreviation or a file path)."""
    if not name or len(name) > 64 or name.startswith(("/", ".")) or ".." in name:
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


class EventSettings(ModuleSettings):
    capacity_ai_tokens_per_hour: int | None = Field(default=None, ge=0)
    capacity_ai_requests_per_hour: int | None = Field(default=None, ge=0)
    capacity_ai_concurrent_builders: int | None = Field(default=None, ge=0)
    capacity_design_requests_per_hour: int | None = Field(default=None, ge=0)
    capacity_peak_factor: float = Field(default=2.0, ge=1.0, le=20.0)
    events_default_timezone: str = "UTC"

    @field_validator("events_default_timezone")
    @classmethod
    def _real_zone(cls, value: str) -> str:
        if not is_timezone(value):
            raise ValueError(f"{value!r} is not an IANA time zone, e.g. Asia/Beirut or UTC")
        return value
