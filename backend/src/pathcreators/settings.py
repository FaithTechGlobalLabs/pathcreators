"""Settings for PathCreators.

Two rules from docs/plan/implementation-plan.md §6:

* **One secret per file, and the file name is the setting name.** Secrets are read from
  ``.secrets/`` locally and from files mounted at ``/run/secrets`` in clusters. Code never
  parses ``.env`` files for secrets.
* **Every module owns its settings.** Core settings live here. A feature declares its own
  class in its own package instead of editing this file::

      # backend/src/pathcreators/gateway/proxy/settings.py
      from pydantic import SecretStr
      from pathcreators.settings import ModuleSettings

      class ProxySettings(ModuleSettings):
          anthropic_api_key: SecretStr | None = None   # read from .secrets/anthropic_api_key
          proxy_timeout_seconds: float = 600           # env PATHCREATORS_PROXY_TIMEOUT_SECONDS

  and reads it with ``get_settings(ProxySettings)``. Field names are global: they are the
  secret file names and (upper-cased, prefixed ``PATHCREATORS_``) the environment variable
  names, so prefix them with your module name. A test fails if two modules declare the
  same field or if a secret field is missing from ``config/secrets.manifest.yaml``.

Sources, highest priority first: constructor arguments, environment variables
(``PATHCREATORS_<FIELD>``), secret files (``<secrets dir>/<field>``), field defaults.
"""

from __future__ import annotations

import ipaddress
import os
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, overload

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SecretsSettingsSource,
    SettingsConfigDict,
)

ENV_PREFIX = "PATHCREATORS_"
SECRETS_DIR_ENV = "PATHCREATORS_SECRETS_DIR"
CLUSTER_SECRETS_DIR = Path("/run/secrets")
MANIFEST_RELATIVE_PATH = Path("config") / "secrets.manifest.yaml"


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


def find_repo_root(start: Path | None = None) -> Path | None:
    """Return the nearest parent of ``start`` that holds ``config/secrets.manifest.yaml``."""
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / MANIFEST_RELATIVE_PATH).is_file():
            return candidate
    return None


def resolve_secrets_dirs() -> list[Path]:
    """Directories to read secret files from, lowest priority first.

    ``PATHCREATORS_SECRETS_DIR`` (an ``os.pathsep``-separated list) wins outright. Otherwise
    the repo's ``.secrets/`` and ``/run/secrets`` are used when they exist. Missing
    directories are skipped so a fresh checkout starts without warnings.
    """
    override = os.environ.get(SECRETS_DIR_ENV)
    if override:
        return [Path(p).expanduser() for p in override.split(os.pathsep) if p]

    dirs: list[Path] = []
    if CLUSTER_SECRETS_DIR.is_dir():
        dirs.append(CLUSTER_SECRETS_DIR)
    root = find_repo_root()
    if root is not None and (root / ".secrets").is_dir():
        dirs.append(root / ".secrets")
    return dirs


class ModuleSettings(BaseSettings):
    """Base class for every settings class in PathCreators.

    Subclasses are registered automatically (see ``registered_settings_classes``) so tests
    can check them against the secrets manifest.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        extra="ignore",
        case_sensitive=False,
        frozen=True,
    )

    _registry: ClassVar[list[type[ModuleSettings]]] = []

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        ModuleSettings._registry.append(cls)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Secret files are named after the bare field (no env prefix), and the directory is
        # resolved when settings are built, not at import time. `_secrets_dir=` passed to the
        # constructor (handy in tests) still wins.
        explicit = getattr(file_secret_settings, "secrets_dir", None)
        secrets_dir = explicit if explicit is not None else resolve_secrets_dirs()
        secrets = SecretsSettingsSource(settings_cls, secrets_dir=secrets_dir, env_prefix="")
        # No dotenv source on purpose: secrets come from files, config from env vars.
        return init_settings, env_settings, secrets


def registered_settings_classes() -> list[type[ModuleSettings]]:
    """All ``ModuleSettings`` subclasses imported so far."""
    return list(ModuleSettings._registry)


class Settings(ModuleSettings):
    """Core settings shared by the api, worker and gateway processes."""

    environment: Environment = Environment.LOCAL
    log_level: str = "INFO"
    log_json: bool | None = None
    """JSON logs. Defaults to on everywhere except local."""

    api_host: str = "127.0.0.1"
    api_port: int = 58000

    trusted_proxy_cidrs: str | None = None
    """Comma-separated CIDRs of the reverse proxies (ingress) in front of the API, e.g.
    ``10.244.0.0/16``. Only connections from these may set ``X-Forwarded-For``, so per-IP
    limits see the real client. Required in staging and production (the app is the single
    place proxy headers are trusted; run uvicorn without ``--forwarded-allow-ips='*'``).
    Falls back to ``FORWARDED_ALLOW_IPS``, which the Helm chart sets. ``*`` is refused."""

    redis_url: SecretStr | None = None
    """Redis for counters and rate limits (secret file ``redis_url``). Required outside
    local/test."""

    @model_validator(mode="before")
    @classmethod
    def _forwarded_allow_ips_fallback(cls, data: Any) -> Any:
        # The Helm chart already sets FORWARDED_ALLOW_IPS (uvicorn's name) from
        # trustedProxyCIDRs; read it when PATHCREATORS_TRUSTED_PROXY_CIDRS isn't set.
        fallback = os.environ.get("FORWARDED_ALLOW_IPS")
        if isinstance(data, dict) and fallback and not data.get("trusted_proxy_cidrs"):
            return {**data, "trusted_proxy_cidrs": fallback}
        return data

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def _valid_cidrs(cls, value: str | None) -> str | None:
        if value is None:
            return None
        for cidr in (c.strip() for c in value.split(",")):
            ipaddress.ip_network(cidr, strict=False)  # raises ValueError on a typo
        return value

    @property
    def trusted_proxies(self) -> list[str]:
        return [c.strip() for c in (self.trusted_proxy_cidrs or "").split(",") if c.strip()]

    @property
    def json_logs(self) -> bool:
        if self.log_json is not None:
            return self.log_json
        return self.environment not in (Environment.LOCAL, Environment.TEST)


class DeploymentConfigError(RuntimeError):
    """Core settings are unsafe for where the process runs. The API refuses to start."""


def check_deployment(settings: Settings) -> None:
    """Refuse to start a misconfigured deployment.

    * In a container on Kubernetes, ``PATHCREATORS_ENVIRONMENT`` must be set explicitly: the
      ``local`` default would switch on development behaviour in a real cluster.
    * Staging and production must say which proxies they trust (``trusted_proxy_cidrs``).
    """
    if "environment" not in settings.model_fields_set and os.environ.get("KUBERNETES_SERVICE_HOST"):
        raise DeploymentConfigError(
            "Set PATHCREATORS_ENVIRONMENT (staging or production): running on Kubernetes "
            "without it would default to local"
        )
    deployed = settings.environment in (Environment.STAGING, Environment.PRODUCTION)
    if deployed and not settings.trusted_proxies:
        raise DeploymentConfigError(
            f"trusted_proxy_cidrs is required in {settings.environment.value} "
            "(PATHCREATORS_TRUSTED_PROXY_CIDRS, the ingress pod or load-balancer range)"
        )


class _SettingsCache:
    """Builds each settings class once per process."""

    def __init__(self) -> None:
        self._instances: dict[type[ModuleSettings], ModuleSettings] = {}

    @overload
    def __call__(self) -> Settings: ...
    @overload
    def __call__[S: ModuleSettings](self, cls: type[S]) -> S: ...
    def __call__(self, cls: type[ModuleSettings] = Settings) -> ModuleSettings:
        instance = self._instances.get(cls)
        if instance is None:
            instance = self._instances[cls] = cls()
        return instance

    def cache_clear(self) -> None:
        self._instances.clear()


get_settings = _SettingsCache()
"""``get_settings()`` for core settings, ``get_settings(MyModuleSettings)`` for a module's.
Call ``get_settings.cache_clear()`` in tests."""
