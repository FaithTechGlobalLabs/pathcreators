"""``GET /api/gateway/client-config``: what Creator needs to point Claude Code at the gateway.

Served by the **api** process (it is the address Creator already knows), public (the
gateway address is not a secret) and never cached. In clusters the chart sets
``PATHCREATORS_GATEWAY_PUBLIC_URL`` from ``routes.gatewaySubdomain`` and ``domain``.
``creator setup`` checks that the address belongs to this server, then writes it into
Claude Code's settings as ``ANTHROPIC_BASE_URL``, with ``apiKeyHelper`` = ``creator token``.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from pathcreators.gateway.proxy.settings import GatewayProxySettings
from pathcreators.security.auth.dependencies import problem
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import get_settings

router = APIRouter(prefix="/api/gateway", tags=["gateway"])

ATTRIBUTION = "runs Claude Code"
"""How PathCreators describes its relation to Claude Code (ADR-009/ADR-010)."""


class GatewayClientConfigOut(BaseModel):
    base_url: str = Field(description="The AI gateway, for Claude Code's ANTHROPIC_BASE_URL")
    attribution: str = Field(description="How Creator names Claude Code (ADR-009)")


def gateway_public_url() -> str | None:
    configured = get_settings(GatewayProxySettings).gateway_public_url
    if configured:
        return configured.rstrip("/")
    public = urlsplit(get_settings(AuthSettings).auth_public_base_url)
    if public.scheme == "https" and public.hostname:
        return f"https://gateway.{public.hostname}"
    return None


@router.get(
    "/client-config",
    response_model=GatewayClientConfigOut,
    summary="Where Claude Code reaches the AI gateway (for `creator setup`)",
)
async def client_config(response: Response) -> GatewayClientConfigOut:
    url = gateway_public_url()
    if url is None:
        raise problem(
            503,
            "gateway_not_configured",
            "The AI gateway's address isn't set on this server yet. Ask the platform team "
            "(setting gateway_public_url).",
        )
    # no-store: a cached answer must never outlive a change of address (Creator writes it
    # into Claude Code, and checks it against this server every time).
    response.headers["Cache-Control"] = "no-store"
    return GatewayClientConfigOut(base_url=url, attribution=ATTRIBUTION)
