"""Settings for teams (REG-02). Each is read from ``PATHCREATORS_<FIELD>`` (upper case).

=========================================  ==================================================
Environment variable                       Meaning
=========================================  ==================================================
``PATHCREATORS_TEAMS_INVITE_TTL_HOURS``     How long an email invite works (default 7 days)
``PATHCREATORS_TEAMS_JOIN_LINK_TTL_HOURS``  How long a join link works (default 7 days)
=========================================  ==================================================

Neither outlives registration: an invite or link made close to the event stops working when
the event starts.
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class TeamSettings(ModuleSettings):
    teams_invite_ttl_hours: int = Field(default=168, ge=1, le=24 * 60)
    teams_join_link_ttl_hours: int = Field(default=168, ge=1, le=24 * 60)
