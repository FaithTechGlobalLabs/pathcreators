"""Which ``GitHubClient`` this process uses, and the FastAPI dependency that hands it out.

``build_github_client`` picks the implementation from ``GitHubSettings`` (see settings.py for
the modes). The client lives on ``app.state.github``, one per process, because the App client
caches its tokens. Routers that need GitHub call ``install_github_client(app)`` from their
lifespan (so a bad configuration stops start-up) and take ``GitHubDep`` in their routes.
Tests put their own client on ``app.state.github`` first.
"""

from __future__ import annotations

from typing import Annotated

import structlog
from cryptography.hazmat.primitives import serialization
from fastapi import Depends, FastAPI, Request
from pydantic import SecretStr

from pathcreators.integrations.github.client import GitHubAppClient, GitHubClient
from pathcreators.integrations.github.errors import GitHubConfigError
from pathcreators.integrations.github.memory import InMemoryGitHubClient, UnconfiguredGitHubClient
from pathcreators.integrations.github.settings import GitHubSettings
from pathcreators.settings import Environment, Settings, get_settings

log = structlog.get_logger(__name__)

DEV_ENVIRONMENTS = (Environment.LOCAL, Environment.TEST)


def check_github_settings(settings: GitHubSettings, environment: Environment) -> None:
    """Refuse settings that are incomplete, or that would fake GitHub on a real server."""
    if settings.github_mode == "fake":
        if environment not in DEV_ENVIRONMENTS:
            raise GitHubConfigError(
                f"github_mode=fake accepts made-up usernames; {environment.value} must use the "
                "GitHub App (or leave it unset until the App exists)"
            )
        return
    if environment not in DEV_ENVIRONMENTS and not settings.github_api_url.startswith("https://"):
        raise GitHubConfigError(
            f"github_api_url must use https in {environment.value}: the App's tokens travel on it"
        )
    if settings.github_mode == "app" and not settings.has_app_credentials:
        raise GitHubConfigError(
            "github_mode=app needs the secret files github_app_id and github_app_private_key"
        )
    if settings.has_app_credentials:
        if not (settings.github_app_id or "").strip().isdigit():
            raise GitHubConfigError("github_app_id must be the App's numeric id")
        if not _is_private_key(settings.github_app_private_key):
            raise GitHubConfigError(
                "github_app_private_key isn't a PEM private key: save the .pem file GitHub "
                "generated for the App, unchanged"
            )
        if not settings.github_org:
            raise GitHubConfigError(
                "Set PATHCREATORS_GITHUB_ORG to the org the GitHub App is installed on"
            )


def _is_private_key(key: SecretStr | None) -> bool:
    if key is None:
        return False
    try:
        serialization.load_pem_private_key(key.get_secret_value().encode(), password=None)
    except (ValueError, TypeError):
        return False
    return True


def build_github_client(settings: GitHubSettings, environment: Environment) -> GitHubClient:
    """The client the settings ask for, after ``check_github_settings``."""
    check_github_settings(settings, environment)
    if settings.github_mode == "fake" or (
        settings.github_mode == "auto"
        and not settings.has_app_credentials
        and environment in DEV_ENVIRONMENTS
    ):
        return InMemoryGitHubClient(
            settings.fake_usernames(), org=settings.github_org or "faithtech-local"
        )
    if not settings.has_app_credentials:
        return UnconfiguredGitHubClient()
    app_id, key, org = (
        settings.github_app_id,
        settings.github_app_private_key,
        settings.github_org,
    )
    if not (app_id and key and org):  # pragma: no cover - check_github_settings ensures it
        raise GitHubConfigError("GitHub App settings are incomplete")
    return GitHubAppClient(
        app_id=app_id.strip(),
        private_key=key.get_secret_value(),
        org=org,
        api_url=settings.github_api_url,
        timeout=settings.github_timeout_seconds,
        max_rate_limit_wait=settings.github_max_rate_limit_wait_seconds,
    )


def install_github_client(app: FastAPI) -> GitHubClient:
    """Put the process's client on ``app.state.github`` unless one is there already."""
    client: GitHubClient | None = getattr(app.state, "github", None)
    if client is None:
        core: Settings = getattr(app.state, "settings", None) or get_settings()
        client = build_github_client(get_settings(GitHubSettings), core.environment)
        app.state.github = client
        if client.mode == "unconfigured":
            log.warning(
                "github.not_configured",
                detail="GitHub usernames are saved unchecked until the GitHub App is set up",
            )
        else:
            log.info("github.client_ready", mode=client.mode)
    return client


async def close_github_client(app: FastAPI) -> None:
    """Close the process's client (its connection pool), at shutdown."""
    client = getattr(app.state, "github", None)
    close = getattr(client, "aclose", None)
    if close is not None:
        await close()


def get_github_client(request: Request) -> GitHubClient:
    return install_github_client(request.app)


GitHubDep = Annotated[GitHubClient, Depends(get_github_client)]
