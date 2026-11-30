"""Settings for event-manager alerts (E12.S3, OPS-04, NFR-04). Each is read from
``PATHCREATORS_<FIELD>``; nothing here is a secret.

=================================================  =========================================
Environment variable                               Meaning (default)
=================================================  =========================================
``PATHCREATORS_ALERTS_ENABLED``                     Evaluate and send alerts (true)
``PATHCREATORS_ALERTS_CHECK_SECONDS``               How often the worker evaluates (60)
``PATHCREATORS_ALERTS_REFIRE_COOLDOWN_MINUTES``     After an alert was sent, the same alert
                                                    (same kind, same team/upstream/token) is
                                                    not sent again for this long, even if it
                                                    recovered and crossed again (30)
``PATHCREATORS_ALERTS_EVENT_HOURLY_LIMIT``          At most this many alerts sent per event
                                                    per hour; more are kept on the console but
                                                    not emailed (20)
``PATHCREATORS_ALERTS_LOOKAHEAD_DAYS``              Team alerts (setup, quota) cover events
                                                    starting within this many days (14)
``PATHCREATORS_ALERTS_AFTER_EVENT_HOURS``           ... and until this long after they end (6)
``PATHCREATORS_ALERTS_UPSTREAM_NEAR_PERCENT``       An upstream is near its limit at this share
                                                    of its per-minute limits (80)
``PATHCREATORS_ALERTS_UPSTREAM_FAILURES``           An upstream is unhealthy after this many
                                                    failures in a row (3)
``PATHCREATORS_ALERTS_ERROR_WINDOW_SECONDS``        Gateway error spike window (300)
``PATHCREATORS_ALERTS_ERROR_MIN_REQUESTS``          ... needs at least this many requests (20)
``PATHCREATORS_ALERTS_ERROR_PERCENT``               ... and at least this share failing (10)
``PATHCREATORS_ALERTS_TOKEN_NETWORKS``              A token seen from this many networks
                                                    (IPv4 /24s, IPv6 /64s; a dual-stack pair in
                                                    the same minute counts once) ... (4)
``PATHCREATORS_ALERTS_TOKEN_NETWORK_WINDOW_MINUTES`` ... within this many minutes is flagged
                                                    (10)
``PATHCREATORS_ALERTS_TOKEN_BURST_REQUESTS``        A token sending this many requests, of any
                                                    outcome ... (900)
``PATHCREATORS_ALERTS_TOKEN_BURST_WINDOW_SECONDS``  ... within this window is flagged (300).
                                                    Why these numbers: see ``BURST_RATIONALE``
``PATHCREATORS_ALERTS_SIGHTING_RETENTION_HOURS``    Hashed network sightings are deleted after
                                                    this long (24)
``PATHCREATORS_ALERTS_SIGHTING_FLUSH_SECONDS``      The gateway writes sightings this often (5)
``PATHCREATORS_ALERTS_WEBHOOK_TIMEOUT_SECONDS``     Chat webhook request time limit (10)
=================================================  =========================================
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings

BURST_RATIONALE = """
A burst must be more than one person's Claude Code can do, however hard it works. Claude Code
runs up to 10 subagents in parallel, plus small side calls (titles, summaries, token counts),
and retries a refused request only after the ``retry-after`` the gateway sends. The team's
quota caps what any of that can get served: ``quota_max_concurrent`` (12) requests at once and
``quota_rate_per_minute`` (120) with a ``quota_burst`` of 60, so one token is served at most
60 + 120 x 5 = 660 requests in 5 minutes, and only when one builder takes the whole team's
share. 900 requests in 5 minutes (3 a second, sustained) therefore takes a client that keeps
going through refusals, or several computers sharing one token: not a person in Claude Code.
Raise it with the team limits if you raise those.
"""


class AlertSettings(ModuleSettings):
    alerts_enabled: bool = True
    alerts_check_seconds: int = Field(default=60, ge=10, le=3600)
    alerts_refire_cooldown_minutes: int = Field(default=30, ge=0, le=24 * 60)
    alerts_event_hourly_limit: int = Field(default=20, ge=1, le=1000)
    alerts_lookahead_days: int = Field(default=14, ge=0, le=365)
    alerts_after_event_hours: int = Field(default=6, ge=0, le=24 * 30)
    alerts_upstream_near_percent: int = Field(default=80, ge=1, le=100)
    alerts_upstream_failures: int = Field(default=3, ge=1, le=100)
    alerts_error_window_seconds: int = Field(default=300, ge=60, le=3600)
    alerts_error_min_requests: int = Field(default=20, ge=1, le=100_000)
    alerts_error_percent: int = Field(default=10, ge=1, le=100)
    alerts_database_percent: int = Field(default=90, ge=1, le=100)
    """A team's database at this share of its size limit raises ``database_near_limit``."""
    alerts_teams_disk_percent: int = Field(default=80, ge=1, le=100)
    """The team databases together at this share of ``teams_database_server_disk_mb`` raise
    ``teams_disk_high`` (off while that is unset)."""
    alerts_token_networks: int = Field(default=4, ge=2, le=100)
    alerts_token_network_window_minutes: int = Field(default=10, ge=1, le=24 * 60)
    alerts_token_burst_requests: int = Field(default=900, ge=2, le=100_000)
    alerts_token_burst_window_seconds: int = Field(default=300, ge=10, le=3600)
    alerts_sighting_retention_hours: int = Field(default=24, ge=1, le=24 * 30)
    alerts_sighting_flush_seconds: float = Field(default=5.0, gt=0, le=300)
    alerts_webhook_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
