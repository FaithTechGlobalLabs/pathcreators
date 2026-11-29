"""Close policy settings (D-10; env ``PATHCREATORS_CLOSE_POLICY_*``).

Defaults are D-10's: the repository is archived in the FaithTech org with a transfer offer to
the leader for 30 days, the live app stays 14 days, and a database dump is offered before the
database is dropped after 30 days.

``close_policy_enabled`` says whether those actions run. E13.S2's engine
(``orchestrator/framework/close.py``) applies them, so it is on by default. The close reminders
(``event_close``) describe the periods only while it is on, so nobody is promised a transfer, a
download or a removal date that won't happen; turn it off (``PATHCREATORS_CLOSE_POLICY_ENABLED
=false``) and environments still close, but nothing is archived, removed or dropped.
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from pathcreators.settings import ModuleSettings


class ClosePolicySettings(ModuleSettings):
    close_policy_enabled: bool = True
    """The close policy engine (E13.S2) applies the periods below. Off: nothing is archived,
    removed or dropped automatically, and the reminders don't mention it."""
    close_policy_repo_transfer_days: int = Field(default=30, ge=1, le=365)
    """The repository is archived, and the leader may take it to their own GitHub account for
    this many days."""
    close_policy_app_keep_days: int = Field(default=14, ge=0, le=365)
    """The live app stays online this many days after the event, then it is removed."""
    close_policy_database_keep_days: int = Field(default=30, ge=0, le=365)
    """A download of the app's database is offered; the database is deleted after this many
    days. Never before the app is removed (the app would break, and the last copy is taken
    once it is gone)."""

    @model_validator(mode="after")
    def _database_outlives_app(self) -> Self:
        if self.close_policy_database_keep_days < self.close_policy_app_keep_days:
            raise ValueError(
                "close_policy_database_keep_days must be at least close_policy_app_keep_days: "
                "the database can't go before the app that uses it"
            )
        return self
