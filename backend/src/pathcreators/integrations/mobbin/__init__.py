"""Mobbin, for the design gateway (C-10, ADR-003, DES-01, DES-07).

``client.py`` the ``MobbinClient`` interface and its real, fake and "not set up"
implementations; ``settings.py`` the key and the mode. ``make_client`` picks one.
"""

from __future__ import annotations

import httpx2 as httpx

from pathcreators.integrations.mobbin.client import (
    AuthRejectedError,
    DesignResult,
    FakeMobbinClient,
    Image,
    Kind,
    MobbinClient,
    MobbinError,
    NotConfiguredError,
    Platform,
    RateLimitedError,
    RealMobbinClient,
    UnconfiguredMobbinClient,
    UpstreamError,
)
from pathcreators.integrations.mobbin.settings import MobbinSettings
from pathcreators.settings import Environment


class MobbinConfigError(RuntimeError):
    """The Mobbin settings are wrong for where the gateway runs: design switches itself off
    (the AI gateway keeps serving) and the error is logged."""


def check_mode(settings: MobbinSettings, environment: Environment) -> None:
    """Raise ``MobbinConfigError`` for a mode not allowed where the gateway runs."""
    if settings.mobbin_mode == "fake" and environment not in (Environment.LOCAL, Environment.TEST):
        raise MobbinConfigError(
            f"mobbin_mode=fake is only allowed locally and in tests, not in {environment.value}"
        )


def make_client(
    settings: MobbinSettings, environment: Environment, http: httpx.AsyncClient
) -> MobbinClient:
    """The real API when there is a key (and the mode allows it); the fake only locally and
    in tests; otherwise "not set up". ``mobbin_mode=fake`` anywhere else is a configuration
    error: canned results would pass for Mobbin's."""
    local = environment in (Environment.LOCAL, Environment.TEST)
    mode = settings.mobbin_mode
    check_mode(settings, environment)
    if mode == "fake":
        return FakeMobbinClient()
    key = settings.api_key()
    if key is None:
        return FakeMobbinClient() if mode == "auto" and local else UnconfiguredMobbinClient()
    return RealMobbinClient(
        key,
        http=http,
        api_url=settings.mobbin_api_url,
        image_hosts=settings.mobbin_image_hosts,
        image_max_bytes=settings.mobbin_image_max_bytes,
    )


__all__ = [
    "AuthRejectedError",
    "DesignResult",
    "FakeMobbinClient",
    "Image",
    "Kind",
    "MobbinClient",
    "MobbinConfigError",
    "MobbinError",
    "MobbinSettings",
    "NotConfiguredError",
    "Platform",
    "RateLimitedError",
    "RealMobbinClient",
    "UnconfiguredMobbinClient",
    "UpstreamError",
    "check_mode",
    "make_client",
]
