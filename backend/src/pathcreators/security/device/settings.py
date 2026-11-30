"""Settings for builder tokens, the Creator device flow and Creator downloads.

Secret (file ``.secrets/builder_token_pepper``, ``just init-secrets`` writes a local one):

* ``builder_token_pepper``: HMAC key for builder tokens, device codes and user codes at rest.
  Required in staging and production (the API refuses to start without it); locally the
  device flow answers 503 until it exists. Rotating it signs every builder out.

Everything else is an environment variable ``PATHCREATORS_<FIELD>``.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from pydantic import Field, SecretStr

from pathcreators.settings import Environment, ModuleSettings, find_repo_root

MIN_PEPPER_LENGTH = 32
RELEASE_NUMBER = re.compile(r"v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
"""A Creator release number ("1.4.0", "v1.4.0-rc.1"), the form Creator can order (F-18)."""
PEPPER_SECRET = "builder_token_pepper"  # noqa: S105 - a file name


class DeviceAuthConfigError(RuntimeError):
    """The device flow is misconfigured for where it runs. The API refuses to start."""


def _default_release_dir() -> str | None:
    root = find_repo_root()
    return str(root / ".run" / "creator-release") if root is not None else None


class DeviceAuthSettings(ModuleSettings):
    builder_token_pepper: SecretStr | None = None
    """HMAC key for builder tokens, device codes and user codes (at least 32 characters)."""

    device_code_ttl_seconds: int = Field(default=600, ge=60, le=1800)
    """How long a `creator login` request waits for approval in the browser (RFC 8628
    ``expires_in``)."""
    device_poll_interval_seconds: int = Field(default=5, ge=1, le=60)
    """How often Creator may ask whether the request was approved (RFC 8628 ``interval``).
    Polling faster gets ``slow_down`` and 5 more seconds."""
    device_start_limit_per_ip: int = Field(default=1000, ge=1)
    """`creator login` requests per IP per hour. A ceiling against bulk abuse only: a whole
    venue signs in from one NAT address (E14.S6 R-14), like the web sign-in limits."""
    device_verify_limit_per_user: int = Field(default=30, ge=1)
    """Codes one signed-in person may look up per hour (wrong ones included)."""
    device_verify_limit_per_ip: int = Field(default=3000, ge=1)
    """Approval-page hits per IP per hour (each `creator login` makes two: look up, then
    approve). A ceiling for one venue NAT; guessing is capped per person
    (``device_verify_limit_per_user``)."""

    builder_token_grace_seconds: int = Field(default=3600, ge=0, le=7 * 24 * 3600)
    """A builder token stops working this long after the event's AI window closes. The
    gateway already refuses requests after the close; the grace only covers `creator whoami`
    and clock skew."""
    builder_tokens_per_builder: int = Field(default=5, ge=1, le=50)
    """Working tokens one builder may hold for one team (one per computer). Signing in on
    one more computer retires the oldest."""
    builder_token_cache_seconds: float = Field(default=10.0, ge=0, le=60)
    """How long the gateway remembers a valid token before asking the database again. A
    revocation reaches the gateway within this time."""

    builder_token_hard_cap_seconds: int = Field(default=24 * 3600, ge=3600, le=30 * 24 * 3600)
    """A token never works later than this long after its event ends (or its window closes,
    if later), as it stood when the token was issued. Within that cap, the token follows the
    event's *current* window: extending or moving the window just works."""
    device_poll_limit_per_ip: int = Field(default=6000, ge=1)
    """Token-endpoint polls per IP per hour (a build night's builders share one network)."""

    creator_release_dir: str | None = Field(default_factory=_default_release_dir)
    """Folder with the Creator release the download endpoint serves: ``SHA256SUMS`` (its
    first line is ``version <v>``), ``SHA256SUMS.sig``, the binaries it lists, and
    ``install.sh`` / ``install.ps1``. Locally ``cli/release/build-local.sh`` writes
    ``.run/creator-release``. Or the release pipeline's storage root (``channel.json`` plus
    ``<version>/creator/``): then the pinned version, else the one ``channel.json`` points at."""
    creator_signing_public_key: str | None = None
    """The RSA (3072-bit or more) public key that signs ``SHA256SUMS``: PEM, or the base64 of
    its DER on one line. Baked into the install scripts, which refuse a release it didn't
    sign. Not a secret, but it is the trust root: set it from configuration, never from the
    release folder."""
    creator_release_version: str | None = None
    """The Creator version the install scripts must get. Unset: the version ``channel.json``
    points at (storage root) or the one signed into the folder's ``SHA256SUMS``. With a storage
    root it picks that version's folder; with a plain folder, any other version is refused.
    Required in production, as a release number (E14.S6 F-18): unpinned, whatever older signed
    release lands in the folder or the channel is what fresh installs get."""

    def pepper(self) -> bytes | None:
        """The pepper as bytes, or ``None`` if it is missing or too short to use."""
        if self.builder_token_pepper is None:
            return None
        value = self.builder_token_pepper.get_secret_value().strip()
        if len(value) < MIN_PEPPER_LENGTH:
            return None
        return value.encode()

    def grace(self) -> timedelta:
        return timedelta(seconds=self.builder_token_grace_seconds)

    def hard_cap(self) -> timedelta:
        return timedelta(seconds=self.builder_token_hard_cap_seconds)

    def release_path(self) -> Path | None:
        return Path(self.creator_release_dir).expanduser() if self.creator_release_dir else None


def check_device_config(environment: Environment, settings: DeviceAuthSettings) -> None:
    """Staging and production refuse to start without a usable pepper; production also
    without a pinned Creator release number (F-18), and a pin anywhere must be one."""
    deployed = environment in (Environment.STAGING, Environment.PRODUCTION)
    if deployed and settings.pepper() is None:
        raise DeviceAuthConfigError(
            f"secret {PEPPER_SECRET!r} is missing or shorter than {MIN_PEPPER_LENGTH} "
            f"characters: builder tokens can't be issued or checked in {environment.value}"
        )
    pinned = (settings.creator_release_version or "").strip()
    if environment is Environment.PRODUCTION and not pinned:
        raise DeviceAuthConfigError(
            "PATHCREATORS_CREATOR_RELEASE_VERSION is not set: production pins the Creator "
            "release the install scripts serve (for example 1.4.0)"
        )
    if deployed and pinned and RELEASE_NUMBER.fullmatch(pinned) is None:
        raise DeviceAuthConfigError(
            f"PATHCREATORS_CREATOR_RELEASE_VERSION {pinned!r} is not a release number "
            "(for example 1.4.0): Creator couldn't tell an older release from it"
        )
