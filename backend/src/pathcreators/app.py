"""FastAPI app factory for the ``api`` process."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
import uvicorn
from fastapi import FastAPI
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from pathcreators import __version__
from pathcreators.api import discover_routers
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.observability.logging import configure_logging
from pathcreators.observability.request_id import RequestContextMiddleware
from pathcreators.observability.setup import install_observability
from pathcreators.settings import Settings, check_deployment, get_settings

log = structlog.get_logger(__name__)


def create_app(
    settings: Settings | None = None, database_settings: DatabaseSettings | None = None
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.json_logs)
    check_deployment(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database.from_settings(
            database_settings or get_settings(DatabaseSettings), serving=True
        )
        app.state.database = database
        log.info(
            "api.start",
            environment=settings.environment.value,
            version=__version__,
            database="configured" if database else "not_configured",
        )
        try:
            yield
        finally:
            if database is not None:
                await database.dispose()
            log.info("api.stop")

    app = FastAPI(
        title="PathCreators API",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = settings
    install_observability(app, settings, component="api")
    app.add_middleware(RequestContextMiddleware)
    if settings.trusted_proxies:
        # Outermost, so every layer (logs, rate limits) sees the real client address.
        # X-Forwarded-For is honoured only from these proxies; the app is the single
        # source of this trust, so uvicorn runs with proxy headers off (see run()).
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxies)

    for name, router in discover_routers():
        app.include_router(router)
        log.debug("api.router_registered", module=name)
    return app


def run() -> None:
    """Entry point for ``pathcreators-api``: serve the app with uvicorn."""
    settings = get_settings()
    uvicorn.run(
        "pathcreators.app:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
        log_config=None,
        access_log=False,
        # The app trusts X-Forwarded-For only from trusted_proxy_cidrs (create_app).
        proxy_headers=False,
    )
