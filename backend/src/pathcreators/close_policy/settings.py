"""Close policy settings (D-10; env ``PATHCREATORS_CLOSE_POLICY_*``).

Defaults are D-10's: the repository is archived in the FaithTech org with a transfer offer to
the leader for 30 days, the live app stays 14 days, and a database dump is offered before the
database is dropped after 30 days.

``close_policy_enabled`` says whether those actions run. **It stays off until E13.S2's engine
applies them**: the close reminders (``event_close``) describe the periods only while it is on,
so nobody is promised a transfer, a download or a removal date that won't happen. E13.S2 turns
it on (its default, or per environment) when it lands, and reads the periods from here.
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class ClosePolicySettings(ModuleSettings):
    close_policy_enabled: bool = False
    """The close policy engine (E13.S2) applies the periods below. Off: nothing is archived,
    removed or dropped automatically, and the reminders don't mention it."""
    close_policy_repo_transfer_days: int = Field(default=30, ge=1, le=365)
    """The repository is archived, and the leader may take it to their own GitHub account for
    this many days."""
    close_policy_app_keep_days: int = Field(default=14, ge=0, le=365)
    """The live app stays online this many days after the event, then it is removed."""
    close_policy_database_keep_days: int = Field(default=30, ge=0, le=365)
    """A download of the app's database is offered; the database is deleted after this many
    days."""
