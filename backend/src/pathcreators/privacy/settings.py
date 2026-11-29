"""Retention periods for personal data (NFR-11; env ``PATHCREATORS_PRIVACY_*``).

NFR-11 leaves the periods "TBD with FaithTech". The defaults follow the requirements as they
stand: intake data is used "only for event preparation and repo access", so support needs go
when the event ends (preparation is over) and the rest of the intake 30 days later, when the
close policy (D-10) stops offering the repository transfer and drops the team database. The
operational logs (outbox, webhook deliveries, old email invites) hold ids and addresses that
nothing needs after a month.

=================================================  ===========================================
Environment variable (``PATHCREATORS_PRIVACY_*``)  Meaning (default)
=================================================  ===========================================
``RETENTION_INTERVAL_SECONDS``                     How often the worker applies retention
                                                   (3600). Must divide an hour or a day.
``INTAKE_NEEDS_DAYS``                              Days after the event ends that support needs
                                                   are cleared (0: as soon as it ends)
``INTAKE_DAYS``                                    Days after the event ends that the whole
                                                   intake and its reminder log go (30)
``EMAIL_INVITE_DAYS``                              Days after an email invite stopped working
                                                   (used, revoked, expired) that it goes (30)
``OUTBOX_DAYS``                                    Days a handled domain event and its delivery
                                                   rows are kept (30)
``OUTBOX_FAILED_DAYS``                             Days a failed domain event is kept for a
                                                   person to retry (90)
``WEBHOOK_DELIVERY_DAYS``                          Days a GitHub webhook delivery id is kept to
                                                   ignore redeliveries (30)
``GITHUB_REMOVAL_DAYS``                            Days after GitHub last refused to take a
                                                   former member's access away that the stored
                                                   GitHub login is dropped and flagged (7)
``EXPORT_LIMIT_PER_HOUR``                          Exports one member may download an hour (3)
=================================================  ===========================================
"""

from __future__ import annotations

from pydantic import Field, field_validator

from pathcreators.settings import ModuleSettings

DAY = 86_400
HOUR = 3_600


class PrivacySettings(ModuleSettings):
    privacy_retention_interval_seconds: int = Field(default=HOUR, ge=60, le=DAY)
    privacy_intake_needs_days: int = Field(default=0, ge=0, le=3650)
    privacy_intake_days: int = Field(default=30, ge=0, le=3650)
    privacy_email_invite_days: int = Field(default=30, ge=0, le=3650)
    privacy_outbox_days: int = Field(default=30, ge=1, le=3650)
    privacy_outbox_failed_days: int = Field(default=90, ge=1, le=3650)
    privacy_webhook_delivery_days: int = Field(default=30, ge=1, le=3650)
    privacy_github_removal_days: int = Field(default=7, ge=0, le=3650)
    privacy_export_limit_per_hour: int = Field(default=3, ge=1, le=100)

    @field_validator("privacy_retention_interval_seconds")
    @classmethod
    def _divides_a_day(cls, value: int) -> int:
        if HOUR % value and DAY % value:
            raise ValueError("the retention interval must divide an hour or a day")
        return value
