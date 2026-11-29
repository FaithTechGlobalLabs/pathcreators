"""Settings for Creator sessions and the FaithTech plugin channel (env ``PATHCREATORS_*``).

* ``CREATOR_PLUGIN_DIR``: folder ``creator-plugin/package.sh`` writes: the plugin bundles
  ``faithtech-plugin_<version>.tar.gz``, ``SHA256SUMS`` (first line ``version <v>``: the
  version packaged last, the default) and ``SHA256SUMS.sig``, signed with the Creator release
  key. Locally ``.run/creator-plugin``.
* ``CREATOR_PLUGIN_VERSION``: the plugin version every event gets unless pinned below. Unset:
  the signed ``version`` line of the folder (the version packaged last).
* ``CREATOR_PLUGIN_EVENT_PINS``: JSON object ``{"<event id>": "<version>"}`` pinning an event
  to a version (CRT-06), for example to keep a running event on the version it started with.
  A per-event column belongs to the Event entity (E09 adds ``skill_version`` there); until
  then the pin is configuration.
* ``CREATOR_SESSION_MAX_AGE_SECONDS``: how long Creator may reuse a session answer (60, the
  CRT-03 limit of one request a minute per builder).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from pathcreators.settings import ModuleSettings, find_repo_root


def _default_plugin_dir() -> str | None:
    root = find_repo_root()
    return str(root / ".run" / "creator-plugin") if root is not None else None


class CreatorSessionSettings(ModuleSettings):
    creator_plugin_dir: str | None = Field(default_factory=_default_plugin_dir)
    creator_plugin_version: str | None = None
    creator_plugin_event_pins: dict[str, str] = Field(default_factory=dict)
    creator_session_max_age_seconds: int = Field(default=60, ge=60, le=3600)

    def plugin_path(self) -> Path | None:
        return Path(self.creator_plugin_dir).expanduser() if self.creator_plugin_dir else None

    def pinned_version(self, event_id: str) -> str | None:
        """The version pinned for ``event_id``, or the global one (``None``: the channel's
        default)."""
        pinned = self.creator_plugin_event_pins.get(event_id) or self.creator_plugin_version
        return pinned.strip() if pinned and pinned.strip() else None
