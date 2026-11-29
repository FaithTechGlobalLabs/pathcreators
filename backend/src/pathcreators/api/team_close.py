"""/api/team-close: team work after the event (E13.S2, D-10, CLS-02).

Team page (members, the event's managers, admins):

* ``GET  /teams/{team_id}``: what becomes of the repository, app and database, and when.
* ``POST /teams/{team_id}/transfer``: the leader's "Move it to my GitHub account" (to their
  own verified GitHub account), within the offer. Every member is emailed; the move runs after
  the notice period (``team_close_transfer_notice_hours``) unless someone cancels.
* ``POST /teams/{team_id}/transfer/cancel``: any member, or the event's managers (the console
  uses it too), during the notice period.
* ``POST /teams/{team_id}/database-download``: a download link for the database copy, for this
  member only, valid for a few minutes and only once.
* ``GET  /downloads/{token}``: the copy itself (decrypted as it streams), for the signed-in
  member the link was made for.

Close report (the event's managers and admins):

* ``GET  /events/{event_id}/report``: every team's outcome and failures.
* ``GET  /events/{event_id}/report.csv``: the same as CSV.
* ``POST /events/{event_id}/teams/{team_id}/steps/{step}/retry``: try a failed step again.

Every action is audited. See ``pathcreators/team_close``.
"""

from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response, StreamingResponse

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.security.auth.dependencies import Auth, CurrentUser, Db
from pathcreators.security.credentials.crypto import MasterKeyError
from pathcreators.settings import get_settings
from pathcreators.team_close import notify, service
from pathcreators.team_close.crypto import DumpKeys
from pathcreators.team_close.schemas import CloseReportOut, DownloadLinkOut, TeamCloseOut
from pathcreators.team_close.service import TeamCloseError
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import DumpStoreError, dump_store

router = APIRouter(prefix="/api/team-close", tags=["team-close"])

NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _fail(exc: TeamCloseError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


async def _out(db: Db, team_id: uuid.UUID, user: CurrentUser) -> TeamCloseOut:
    db.expire_all()
    try:
        return await service.overview(db, team_id, user, policy=get_settings(ClosePolicySettings))
    except TeamCloseError as exc:
        raise _fail(exc) from None


@router.get("/teams/{team_id}")
async def get_team_close(team_id: uuid.UUID, db: Db, user: CurrentUser) -> TeamCloseOut:
    return await _out(db, team_id, user)


@router.post("/teams/{team_id}/transfer")
async def request_transfer(
    team_id: uuid.UUID, db: Db, auth: Auth, user: CurrentUser
) -> TeamCloseOut:
    if not get_settings(OrchestratorSettings).orchestrator_requests_enabled:
        raise _fail(
            TeamCloseError(
                "requests_off",
                "This can't be done on this server right now. Ask your event manager.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        )
    try:
        notice = await service.request_transfer(
            db, team_id, user, settings=get_settings(TeamCloseSettings)
        )
    except TeamCloseError as exc:
        raise _fail(exc) from None
    await notify.send_transfer_notice(
        auth.email, notice, team_id=team_id, public_base_url=auth.config.public_base_url
    )
    return await _out(db, team_id, user)


@router.post("/teams/{team_id}/transfer/cancel")
async def cancel_transfer(team_id: uuid.UUID, db: Db, user: CurrentUser) -> TeamCloseOut:
    try:
        await service.cancel_transfer(db, team_id, user)
    except TeamCloseError as exc:
        raise _fail(exc) from None
    return await _out(db, team_id, user)


@router.post("/teams/{team_id}/database-download")
async def create_download_link(team_id: uuid.UUID, db: Db, user: CurrentUser) -> DownloadLinkOut:
    try:
        return await service.create_download_link(
            db, team_id, user, settings=get_settings(TeamCloseSettings)
        )
    except TeamCloseError as exc:
        raise _fail(exc) from None


@router.get(
    "/downloads/{token}",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download(token: str, db: Db, user: CurrentUser) -> StreamingResponse:
    try:
        store = dump_store(get_settings(TeamCloseSettings))
        keys = DumpKeys.from_settings()
    except (DumpStoreError, MasterKeyError):
        raise _fail(
            TeamCloseError(
                "downloads_unavailable",
                "Downloads aren't set up on this server yet. Ask your event manager.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        ) from None
    try:
        found = await service.open_download(db, token, user, store=store, keys=keys)
    except TeamCloseError as exc:
        raise _fail(exc) from None
    headers = {
        **NO_STORE,
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(found.filename)}",
    }
    if found.size is not None:
        headers["Content-Length"] = str(found.size)
    return StreamingResponse(found.chunks, media_type="application/octet-stream", headers=headers)


@router.get("/events/{event_id}/report")
async def close_report(event_id: uuid.UUID, db: Db, user: CurrentUser) -> CloseReportOut:
    try:
        return await service.report(db, event_id, user, policy=get_settings(ClosePolicySettings))
    except TeamCloseError as exc:
        raise _fail(exc) from None


@router.get(
    "/events/{event_id}/report.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
async def close_report_csv(event_id: uuid.UUID, db: Db, user: CurrentUser) -> Response:
    try:
        out = await service.report(db, event_id, user, policy=get_settings(ClosePolicySettings))
    except TeamCloseError as exc:
        raise _fail(exc) from None
    return Response(
        service.report_csv(out),
        media_type="text/csv; charset=utf-8",
        headers={
            **NO_STORE,
            "Content-Disposition": f'attachment; filename="close-report-{event_id}.csv"',
        },
    )


@router.post("/events/{event_id}/teams/{team_id}/steps/{step}/retry")
async def retry_step(
    event_id: uuid.UUID, team_id: uuid.UUID, step: str, db: Db, user: CurrentUser
) -> CloseReportOut:
    try:
        await service.retry_step(db, event_id, team_id, step, user)
    except TeamCloseError as exc:
        raise _fail(exc) from None
    db.expire_all()
    return await service.report(db, event_id, user, policy=get_settings(ClosePolicySettings))


__all__ = ["router"]
