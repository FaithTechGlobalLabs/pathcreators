"""Mobbin settings (the settings extension point; see pathcreators.settings).

The key is a secret file, ``.secrets/mobbin_api_key`` (in clusters the ``pathcreators-app``
Secret): FaithTech's **Mobbin Workspace API key** (Team or Enterprise plan, ADR-003). It is
read by the gateway only, never sent to a device (DES-01). The rest are environment
variables, ``PATHCREATORS_<FIELD>``.

=========================================  =======================================================
Environment variable                       Meaning
=========================================  =======================================================
``PATHCREATORS_MOBBIN_MODE``               ``auto`` (default): the real API when the key exists;
                                           without it, the built-in fake locally and in tests,
                                           and "not set up" in staging and production.
                                           ``real``: always the API (no key: "not set up").
                                           ``fake``: always the fake (local and test only)
``PATHCREATORS_MOBBIN_API_URL``            REST base URL (default ``https://api.mobbin.com``).
                                           Point it at the fake Mobbin
                                           (``python -m tests.fakes.mobbin``) locally
``PATHCREATORS_MOBBIN_IMAGE_HOSTS``        Hosts the gateway may fetch result images from
                                           (default ``mobbin.com`` and its subdomains, plus the
                                           API host). Anything else is linked, never fetched
``PATHCREATORS_MOBBIN_TIMEOUT_SECONDS``    Per-request timeout (default 15)
=========================================  =======================================================
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings

MobbinMode = Literal["auto", "real", "fake"]


class MobbinSettings(ModuleSettings):
    mobbin_api_key: SecretStr | None = None
    """FaithTech's Mobbin Workspace API key (``.secrets/mobbin_api_key``). Server-side only."""
    mobbin_mode: MobbinMode = "auto"
    mobbin_api_url: str = "https://api.mobbin.com"
    mobbin_image_hosts: list[str] = Field(default_factory=lambda: ["mobbin.com"])
    """A host here allows itself and its subdomains. The API host is always allowed."""
    mobbin_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    mobbin_image_max_bytes: int = Field(default=1_500_000, ge=10_000)
    """Images larger than this are linked instead of shown to Claude."""

    def api_key(self) -> str | None:
        value = self.mobbin_api_key.get_secret_value().strip() if self.mobbin_api_key else ""
        return value or None
