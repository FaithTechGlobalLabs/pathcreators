"""The team-page inspiration licence switch (the settings extension point, D-02, DES-06).

``PATHCREATORS_INSPIRATION_WEB_SEARCH``: ``true`` or ``false``. Unset, it is **on** locally and
in tests and **off** in staging and production: ADR-003 approved Mobbin for builders through
the design gateway (option A); showing results to participants without a Mobbin seat (option
B) waits for Mobbin's written yes. Turning it on is a go-live step, not a code change.
"""

from __future__ import annotations

from pathcreators.settings import Environment, ModuleSettings


class InspirationSettings(ModuleSettings):
    inspiration_web_search: bool | None = None
    """Let team members search Mobbin from the team page. ``None`` (unset): on locally and in
    tests, off in staging and production until D-02 is confirmed."""

    def web_search_on(self, environment: Environment) -> bool:
        if self.inspiration_web_search is not None:
            return self.inspiration_web_search
        return environment in (Environment.LOCAL, Environment.TEST)
