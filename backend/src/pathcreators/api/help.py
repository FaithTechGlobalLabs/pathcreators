"""/api/help: help requests (E11.S2, TBX-04, INS-10). The feature lives in ``pathcreators.help``.

Members (team page, signed in on the web):

* ``POST /teams/{team_id}``: **Get help**, with an optional message. The server adds the team
  context (team, event, hosting space, repository, app).
* ``GET  /teams/{team_id}/mine``: your requests for this team and where each one is.
* ``GET  /teams/{team_id}``: the whole team's unresolved requests (``?include_resolved=true``
  for all), with counts. Someone else's message and the organiser's note to them stay private.
* ``GET  /teams/{team_id}/count``: the team's unresolved requests by status, for a badge.

Creator (``Authorization: Bearer <builder token>``):

* ``POST /creator``: ``creator doctor --send``, the doctor report plus an optional message,
  for the team the token belongs to. The body is size-capped before it is parsed.

The event's managers (and admins), on the console:

* ``GET   /events/{event_id}``: the inbox, filtered by ``status`` if given, with counts and
  whom requests can be assigned to.
* ``GET   /requests/{id}``: one request with its team context and doctor report.
* ``PATCH /requests/{id}``: assign (to a manager of the event, or nobody), set the status
  (open, in progress, resolved) and the short note the member sees.

Anyone else gets 404 for a team or request (as if it didn't exist) and 403 for an event's inbox.
Members may send ``help_requests_per_window`` requests per window (default 5 an hour); after
that, 429 with ``Retry-After``. Every change is audited (``help_request.*``); emails go to the
event's managers on a new request, to a manager given a request, and to the member when someone
picks it up and when it is resolved.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.help import notify, service
from pathcreators.help.models import HelpRequest, HelpSource
from pathcreators.help.schemas import (
    CreatorHelpRequestIn,
    HelpRequestCreatedOut,
    HelpRequestDetailOut,
    HelpRequestIn,
    HelpRequestUpdateIn,
    InboxOut,
    MyHelpRequestsOut,
    PersonOut,
    Status,
    TeamHelpCountOut,
    TeamHelpRequestsOut,
)
from pathcreators.help.service import HelpError
from pathcreators.security.auth.dependencies import (
    Auth,
    CurrentUser,
    Db,
    problem,
    require_event_role,
)
from pathcreators.security.auth.roles import Principal
from pathcreators.security.device.lookup import find_live_token
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/help", tags=["help"])

NO_STORE = {"Cache-Control": "no-store"}
# Room for the message and the JSON around the report, on top of the report's own cap.
BODY_SLACK_BYTES = 16_000

Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]


def utcnow() -> datetime:
    return datetime.now(UTC)


def _raise(exc: HelpError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(
        status_code=exc.status,
        detail={"code": exc.code, "message": exc.message},
        headers=headers,
    )


def _not_found() -> HTTPException:
    return problem(404, "not_found", "We can't find that help request.")


async def _created(
    db: Db, auth: Auth, created: service.Created, user_id: uuid.UUID
) -> HelpRequestCreatedOut:
    """Commit, tell the managers, and answer."""
    request = created.request
    await db.commit()
    log.info(
        "help.request_created",
        request_id=str(request.id),
        team_id=str(request.team_id),
        source=request.source,
        redactions=request.redactions,
    )
    managers = await service.managers_to_tell(db, request.event_id)
    await notify.send_new_request(
        auth.email,
        to=[m.email for m in managers if m.id != user_id],
        event_name=created.event.name,
        team_name=created.team.name,
        with_report=request.doctor_report is not None,
        public_base_url=auth.config.public_base_url,
    )
    await db.refresh(request)
    view = service.my_view(request, {})
    return HelpRequestCreatedOut(
        **view.model_dump(),
        team_id=request.team_id,
        team_page_url=notify.team_url(auth.config.public_base_url, request.team_id),
    )


# --- members -------------------------------------------------------------------------------


@router.post(
    "/teams/{team_id}",
    status_code=201,
    response_model=HelpRequestCreatedOut,
    summary="Ask your event's managers for help (team page)",
    responses={
        404: {"description": "No such team, or you're not on it"},
        409: {"description": "The team was withdrawn"},
        429: {"description": "Too many requests for now; see Retry-After"},
    },
)
async def ask_for_help(
    team_id: uuid.UUID, body: HelpRequestIn, user: CurrentUser, db: Db, auth: Auth
) -> JSONResponse:
    try:
        created = await service.create_request(
            db,
            team_id=team_id,
            user_id=user.user_id,
            source=HelpSource.WEB,
            message=body.message,
            raw_report=None,
            now=utcnow(),
        )
    except HelpError as exc:
        await db.rollback()
        raise _raise(exc) from None
    out = await _created(db, auth, created, user.user_id)
    return JSONResponse(out.model_dump(mode="json"), status_code=201, headers=NO_STORE)


@router.get(
    "/teams/{team_id}/mine",
    response_model=MyHelpRequestsOut,
    summary="Your help requests for this team, and where each one is",
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def my_help_requests(
    team_id: uuid.UUID, user: CurrentUser, db: Db, response: Response
) -> MyHelpRequestsOut:
    await _member_or_404(db, team_id, user)
    rate = await service.rate_state(db, user.user_id, utcnow())
    response.headers.update(NO_STORE)
    return MyHelpRequestsOut(
        team_id=team_id,
        requests=await service.my_requests(db, team_id, user.user_id),
        can_ask=rate.allowed,
        retry_after_seconds=rate.retry_after,
    )


async def _member_or_404(db: Db, team_id: uuid.UUID, user: Principal) -> None:
    if await membership_of(db, team_id, user.user_id) is None:
        raise problem(404, "not_found", "We can't find that team.")


@router.get(
    "/teams/{team_id}",
    response_model=TeamHelpRequestsOut,
    summary="Your team's help requests and where each one is (team members)",
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def team_help_requests(
    team_id: uuid.UUID,
    user: CurrentUser,
    db: Db,
    response: Response,
    include_resolved: bool = False,
) -> TeamHelpRequestsOut:
    await _member_or_404(db, team_id, user)
    response.headers.update(NO_STORE)
    return TeamHelpRequestsOut(
        team_id=team_id,
        counts=await service.team_counts(db, team_id),
        requests=await service.team_requests(
            db, team_id, user.user_id, include_resolved=include_resolved
        ),
    )


@router.get(
    "/teams/{team_id}/count",
    response_model=TeamHelpCountOut,
    summary="How many of your team's help requests are open, for a badge (team members)",
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def team_help_count(
    team_id: uuid.UUID, user: CurrentUser, db: Db, response: Response
) -> TeamHelpCountOut:
    await _member_or_404(db, team_id, user)
    response.headers.update(NO_STORE)
    counts = await service.team_counts(db, team_id)
    return TeamHelpCountOut(team_id=team_id, **counts.model_dump())


# --- Creator -------------------------------------------------------------------------------


def _creator_problem(status_code: int, code: str, message: str) -> JSONResponse:
    headers = dict(NO_STORE)
    if status_code == 401:
        headers["WWW-Authenticate"] = 'Bearer realm="pathcreators"'
    return JSONResponse(
        {"detail": {"code": code, "message": message}}, status_code=status_code, headers=headers
    )


async def _read_capped(request: Request, limit: int) -> bytes | None:
    """The body, or None if it is bigger than ``limit`` (checked on Content-Length first,
    then while reading, so a chunked upload can't get past it either)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            return None
    return bytes(body)


@router.post(
    "/creator",
    status_code=201,
    response_model=HelpRequestCreatedOut,
    summary="Ask for help from Creator, with the doctor report (`creator doctor --send`)",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": CreatorHelpRequestIn.model_json_schema()}},
        }
    },
    responses={
        401: {"description": "No valid builder token"},
        404: {"description": "You're no longer on the team"},
        413: {"description": "The request is too big"},
        422: {"description": "The doctor report isn't one Creator writes"},
        429: {"description": "Too many requests for now; see Retry-After"},
    },
)
async def ask_for_help_from_creator(request: Request, db: Db, auth: Auth) -> Response:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    device = get_settings(DeviceAuthSettings)
    pepper = device.pepper()
    if scheme.lower() != "bearer" or not token.strip() or pepper is None:
        return _creator_problem(
            401, "not_signed_in", "This computer isn't signed in. Run `creator login`."
        )
    now = utcnow()
    live = await find_live_token(db, pepper, token.strip(), now=now, grace=device.grace())
    if live is None:
        return _creator_problem(
            401,
            "not_signed_in",
            "Your sign-in isn't valid any more. Run `creator login` to sign in again.",
        )
    row = live.row
    # Refuse early, before reading a body, when this person has already sent enough.
    rate = await service.rate_state(db, row.user_id, now)
    if not rate.allowed:
        raise _raise(service.too_many(rate.retry_after))

    limit = service.settings().help_doctor_report_max_bytes + BODY_SLACK_BYTES
    raw = await _read_capped(request, limit)
    if raw is None:
        return _creator_problem(
            413,
            "too_large",
            "This help request is too big to send. Try again without the doctor report.",
        )
    try:
        body = CreatorHelpRequestIn.model_validate(json.loads(raw or b"{}"))
    except (ValueError, ValidationError):
        return _creator_problem(
            422,
            "invalid_request",
            "Creator sent a help request the server doesn't understand. Update Creator, then "
            "try again.",
        )
    try:
        created = await service.create_request(
            db,
            team_id=row.team_id,
            user_id=row.user_id,
            source=HelpSource.CREATOR,
            message=body.message,
            raw_report=body.doctor_report,
            now=now,
            # The token that sent this, wherever it appears, whatever its shape.
            literals=[token.strip()],
        )
    except HelpError as exc:
        await db.rollback()
        raise _raise(exc) from None
    out = await _created(db, auth, created, row.user_id)
    return JSONResponse(out.model_dump(mode="json"), status_code=201, headers=NO_STORE)


# --- managers ------------------------------------------------------------------------------


@router.get(
    "/events/{event_id}",
    response_model=InboxOut,
    summary="The help inbox for an event (its managers)",
    responses={403: {"description": "You don't manage this event"}},
)
async def help_inbox(
    event_id: uuid.UUID,
    _manager: Manager,
    db: Db,
    response: Response,
    status_filter: Annotated[Status | None, Query(alias="status")] = None,
) -> InboxOut:
    if await db.get(Event, event_id) is None:
        raise problem(404, "not_found", "We can't find that event.")
    counts, requests = await service.inbox(db, event_id, status_filter)
    managers = await service.managers_of(db, event_id)
    response.headers.update(NO_STORE)
    return InboxOut(
        event_id=event_id,
        counts=counts,
        requests=requests,
        managers=[PersonOut(user_id=m.id, display_name=m.display_name) for m in managers],
    )


async def _managed(db: Db, request_id: uuid.UUID, user: Principal) -> HelpRequest:
    request = await db.get(HelpRequest, request_id)
    if request is None or not await user.has_event_role(db, request.event_id, Role.EVENT_MANAGER):
        raise _not_found()
    return request


@router.get(
    "/requests/{request_id}",
    response_model=HelpRequestDetailOut,
    summary="One help request with its team context and doctor report (the event's managers)",
    responses={404: {"description": "No such request, or you don't manage its event"}},
)
async def help_request_detail(
    request_id: uuid.UUID, user: CurrentUser, db: Db, response: Response
) -> HelpRequestDetailOut:
    request = await _managed(db, request_id, user)
    response.headers.update(NO_STORE)
    return await service.detail(db, request)


@router.patch(
    "/requests/{request_id}",
    response_model=HelpRequestDetailOut,
    summary="Assign a help request, set its status or its note (the event's managers)",
    responses={
        404: {"description": "No such request, or you don't manage its event"},
        422: {"description": "The person isn't one of the event's managers"},
    },
)
async def update_help_request(
    request_id: uuid.UUID,
    body: HelpRequestUpdateIn,
    user: CurrentUser,
    db: Db,
    auth: Auth,
    response: Response,
) -> HelpRequestDetailOut:
    request = await _managed(db, request_id, user)
    fields: dict[str, Any] = {name: getattr(body, name) for name in body.model_fields_set}
    if "status" in fields and fields["status"] is None:
        del fields["status"]
    try:
        changes = await service.update_request(
            db, request, actor_id=user.user_id, fields=fields, now=utcnow()
        )
    except HelpError as exc:
        await db.rollback()
        raise _raise(exc) from None
    await db.commit()
    await db.refresh(request)
    await _tell(db, auth, request, changes, user)
    response.headers.update(NO_STORE)
    return await service.detail(db, request)


async def _tell(
    db: Db, auth: Auth, request: HelpRequest, changes: service.Changes, actor: Principal
) -> None:
    """Email the manager given the request (unless they took it themselves) and the member
    when someone picked it up or it was resolved."""
    if changes.assigned_to is None and not changes.resolved:
        return
    team = await db.get(Team, request.team_id)
    event = await db.get(Event, request.event_id)
    if team is None or event is None:  # pragma: no cover - foreign keys
        return
    base = auth.config.public_base_url
    assignee = changes.assigned_to
    if assignee is not None and assignee.id != actor.user_id and assignee.disabled_at is None:
        await notify.send_assigned(
            auth.email,
            to=assignee.email,
            assigned_by=actor.display_name,
            event_name=event.name,
            team_name=team.name,
            public_base_url=base,
        )
    requester = await db.get(User, request.raised_by_user_id)
    if requester is None or requester.disabled_at is not None:
        return
    # Resolved: whoever resolved it. Picked up: whoever it was given to.
    who = actor.display_name if changes.resolved or assignee is None else assignee.display_name
    await notify.send_update(
        auth.email,
        to=requester.email,
        resolved=changes.resolved,
        manager=who,
        team_name=team.name,
        team_id=team.id,
        note=request.note,
        public_base_url=base,
    )


__all__ = ["router"]
