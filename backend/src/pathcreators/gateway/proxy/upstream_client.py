"""The upstream HTTP client the draining server gives the gateway (E14.S2 tuning).

Same timeouts and connection cap as the app factory's default client, plus a keep-alive pool
sized for a burst: up to ``gateway_upstream_max_keepalive_connections`` idle connections kept
``gateway_upstream_keepalive_expiry_seconds`` (the factory's default keeps 100 for httpx's 5 s,
so after a wave of streams most connections close and the next requests each pay a new TLS
handshake). ``serve.py`` passes it to ``create_app(http_client=…)``.
"""

from __future__ import annotations

import httpx2 as httpx

from pathcreators.gateway.providers.settings import GatewayProviderSettings
from pathcreators.gateway.proxy.settings import GatewayProxySettings


def upstream_client(
    provider: GatewayProviderSettings, proxy: GatewayProxySettings
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=provider.gateway_upstream_connect_timeout_seconds,
            read=provider.gateway_upstream_read_timeout_seconds,
            write=provider.gateway_upstream_write_timeout_seconds,
            pool=provider.gateway_upstream_pool_timeout_seconds,
        ),
        limits=httpx.Limits(
            max_connections=provider.gateway_upstream_max_connections,
            max_keepalive_connections=min(
                proxy.gateway_upstream_max_keepalive_connections,
                provider.gateway_upstream_max_connections,
            ),
            keepalive_expiry=proxy.gateway_upstream_keepalive_expiry_seconds,
        ),
        trust_env=provider.gateway_upstream_trust_env,
        follow_redirects=False,
    )
