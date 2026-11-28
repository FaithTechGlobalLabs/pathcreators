"""Readiness and the health summary shown on the web page, read through the database."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from pathcreators import __version__
from pathcreators.db.session import Database, DatabaseState, DatabaseStatus
from pathcreators.settings import Settings

router = APIRouter(tags=["health"])


class DatabaseHealth(BaseModel):
    status: DatabaseState
    schema_revision: str | None = None
    latency_ms: float | None = None


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded"]
    version: str
    environment: str
    database: DatabaseHealth


async def _probe(request: Request) -> DatabaseStatus:
    database: Database | None = getattr(request.app.state, "database", None)
    if database is None:
        return DatabaseStatus(DatabaseState.NOT_CONFIGURED)
    return await database.probe()


@router.get("/api/health", summary="API and database health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    db = await _probe(request)
    settings: Settings = request.app.state.settings
    return HealthResponse(
        status="healthy" if db.state is DatabaseState.CONNECTED else "degraded",
        version=__version__,
        environment=settings.environment.value,
        database=DatabaseHealth(
            status=db.state, schema_revision=db.schema_revision, latency_ms=db.latency_ms
        ),
    )


@router.get("/readyz", summary="Readiness: the database answers")
async def readyz(request: Request, response: Response) -> dict[str, str]:
    db = await _probe(request)
    if db.state is not DatabaseState.CONNECTED:
        response.status_code = 503
    return {"status": "ready" if db.state is DatabaseState.CONNECTED else "not_ready"}
