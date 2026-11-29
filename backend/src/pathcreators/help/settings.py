"""Settings for help requests (E11.S2). Each is read from ``PATHCREATORS_<FIELD>``.

==============================================  =============================================
Environment variable                            Meaning
==============================================  =============================================
``PATHCREATORS_HELP_REQUESTS_PER_WINDOW``        Requests one person may send per window (5)
``PATHCREATORS_HELP_RATE_WINDOW_SECONDS``        The window (1 hour)
``PATHCREATORS_HELP_DOCTOR_REPORT_MAX_BYTES``    Largest doctor report accepted (64 KB)
``PATHCREATORS_HELP_RETENTION_DAYS``             Days after the event ends that requests are
                                                 deleted (30, the close policy D-10)
==============================================  =============================================

Nothing here is a secret.
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class HelpSettings(ModuleSettings):
    help_requests_per_window: int = Field(default=5, ge=1, le=100)
    help_rate_window_seconds: int = Field(default=3600, ge=60, le=24 * 3600)
    help_doctor_report_max_bytes: int = Field(default=64_000, ge=1_000, le=1_000_000)
    help_retention_days: int = Field(default=30, ge=0, le=365)
