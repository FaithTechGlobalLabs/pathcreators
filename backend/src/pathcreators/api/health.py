"""Liveness endpoint: no dependencies, so it answers whenever the process is up.

Readiness and the database-backed health live in ``api/status.py``.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/healthz", summary="Liveness: the process is up")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
