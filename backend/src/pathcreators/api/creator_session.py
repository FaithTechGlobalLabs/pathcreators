"""/api/creator/session and the FaithTech plugin channel (E06.S6; CRT-01 … CRT-03, CRT-06).

* ``GET /api/creator/session`` (builder token, ``Authorization: Bearer``): team, event window,
  AI budget, last deploy, skill level and the pinned plugin, for Creator's banner, pre-flight,
  status line, hooks and ``/team-status``. Creator caches it and asks at most once a minute;
  the answer says so (``max_age_seconds``, ``Cache-Control: private, max-age``).
* ``GET /api/creator/plugin``: the plugin version a new install gets (public).
* ``GET /api/creator/plugin/download/{name}``: a bundle or the signed checksums (public).

The feature lives in ``pathcreators/creator_session``.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Request, status
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from pathcreators.creator_session import plugins
from pathcreators.creator_session.schemas import CreatorSessionOut
from pathcreators.creator_session.service import session_status
from pathcreators.creator_session.settings import CreatorSessionSettings
from pathcreators.security.auth.dependencies import Db, problem
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.security.device.downloads import Release
from pathcreators.security.device.lookup import find_live_token, utcnow
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/creator", tags=["creator"])
NO_STORE = {"Cache-Control": "no-store"}


class PluginReleaseOut(BaseModel):
    available: bool
    version: str | None = None
    file: str | None = None
    sha256: str | None = None


def _base_url() -> str:
    return get_settings(AuthSettings).auth_public_base_url.rstrip("/")


def _bearer(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def _channel() -> Release | None:
    return plugins.load_channel(
        get_settings(CreatorSessionSettings).plugin_path(),
        get_settings(DeviceAuthSettings).creator_release_version,
    )


@router.get(
    "/session",
    response_model=CreatorSessionOut,
    summary="Your team, window, AI budget and pinned plugin, for Creator (builder token)",
    responses={401: {"description": "No valid builder token"}},
)
async def read_session(request: Request, db: Db) -> Response:
    device = get_settings(DeviceAuthSettings)
    settings = get_settings(CreatorSessionSettings)
    token, pepper, now = _bearer(request), device.pepper(), utcnow()
    live = None
    if token is not None and pepper is not None:
        live = await find_live_token(db, pepper, token, now=now, grace=device.grace())
    if live is None:
        return JSONResponse(
            {
                "detail": {
                    "code": "not_signed_in",
                    "message": "Your sign-in isn't valid any more. Run `creator login`.",
                }
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": 'Bearer realm="pathcreators"', **NO_STORE},
        )
    channel = _channel()
    pinned = settings.pinned_version(str(live.row.event_id))
    bundle = plugins.pinned_bundle(channel, pinned)
    if channel is not None and bundle is None:
        log.error("creator_session.pinned_plugin_missing", version=pinned or channel.version)
    body = await session_status(
        db,
        live.row,
        now=now,
        base_url=_base_url(),
        plugin=bundle,
        plugin_event_pinned=str(live.row.event_id) in settings.creator_plugin_event_pins,
        max_age_seconds=settings.creator_session_max_age_seconds,
    )
    return JSONResponse(
        body.model_dump(mode="json"),
        headers={"Cache-Control": f"private, max-age={settings.creator_session_max_age_seconds}"},
    )


@router.get(
    "/plugin", response_model=PluginReleaseOut, summary="The FaithTech plugin for new installs"
)
async def plugin_release() -> PluginReleaseOut:
    bundle = plugins.pinned_bundle(
        _channel(), get_settings(CreatorSessionSettings).creator_plugin_version
    )
    if bundle is None:
        return PluginReleaseOut(available=False)
    return PluginReleaseOut(
        available=True, version=bundle.version, file=bundle.name, sha256=bundle.sha256
    )


@router.get(
    "/plugin/download/{name}",
    response_class=FileResponse,
    responses={404: {"description": "Not part of the plugin channel"}},
    summary="A FaithTech plugin bundle, or the channel's signed checksums",
)
async def plugin_download(name: str) -> Response:
    path = plugins.servable(_channel(), name)
    if path is None:
        raise problem(404, "not_found", "That file isn't part of the FaithTech plugin channel.")
    media = "text/plain" if name.startswith("SHA256SUMS") else "application/gzip"
    return FileResponse(
        path,
        media_type=media,
        filename=name,
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )
