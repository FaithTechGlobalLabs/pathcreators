"""/api/intake: each member's intake and the team's project summary (INT-01, INT-03).

Who may do what is in ``pathcreators.domain.intake.service``. In short:

* ``GET /api/intake/devices``: the supported-device matrix (D-12), for anyone signed in.
* ``GET`` / ``PATCH /api/intake/teams/{team_id}/me``: your own intake on that team. Send only
  the answers you're changing (save-as-you-go). Editable until the event starts.
* ``GET /api/intake/teams/{team_id}/members``: everyone's intake, including support needs
  (leader and the event's managers only).
* ``GET`` / ``PUT /api/intake/teams/{team_id}/project``: the project summary. Everyone on the
  team and the event's managers read it; the leader writes it.

The device matrix is loaded and checked when the app starts (this router's lifespan), so a
broken ``devices.yaml`` stops start-up with a message naming the problem.

Strangers get 404 for every team route, so team ids reveal nothing. Errors answer
``{"detail": {"code", "message"}}`` with words a person can act on.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, FastAPI, HTTPException, status

from pathcreators.domain.intake.devices import DeviceMatrix, Support, device_matrix
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake.schemas import (
    AnswersOut,
    DevicesOut,
    IntakePatch,
    MyIntakeOut,
    ProjectIn,
    ProjectOut,
    StatusCountsOut,
    TeamIntakesOut,
    member_intake_out,
)
from pathcreators.domain.intake.service import (
    IntakeError,
    IntakeStatus,
    TeamAccess,
    intake_of,
    missing_answers,
    project_of,
    save_own_intake,
    save_project,
    status_of,
    team_access,
    team_intakes,
)
from pathcreators.security.auth.dependencies import CurrentUser, Db


@asynccontextmanager
async def _check_device_matrix(app: FastAPI) -> AsyncIterator[None]:
    """Load and validate the device matrix at start-up, so a broken file stops the API from
    starting instead of failing the first intake request."""
    matrix = device_matrix()
    log.info("intake.device_matrix_loaded", options=len(matrix.options))
    yield


log = structlog.get_logger(__name__)


router = APIRouter(prefix="/api/intake", tags=["intake"], lifespan=_check_device_matrix)

STATUS_OF: dict[str, int] = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "forbidden": status.HTTP_403_FORBIDDEN,
    "intake_closed": status.HTTP_409_CONFLICT,
}
"""Every other code is a problem with what was sent (422)."""


def _now() -> datetime:
    return datetime.now(UTC)


def _http(problem: IntakeError) -> HTTPException:
    return HTTPException(
        status_code=STATUS_OF.get(problem.code, status.HTTP_422_UNPROCESSABLE_CONTENT),
        detail={"code": problem.code, "message": problem.message, **problem.extra},
    )


async def _access(db: Db, team_id: uuid.UUID, user: CurrentUser) -> TeamAccess:
    try:
        return await team_access(db, team_id, user)
    except IntakeError as problem:
        raise _http(problem) from None


def _my_intake_out(access: TeamAccess, intake: Intake | None, matrix: DeviceMatrix) -> MyIntakeOut:
    membership = access.membership
    assert membership is not None  # noqa: S101 - checked by the callers
    return MyIntakeOut(
        team_id=access.team.id,
        team_name=access.team.name,
        event_name=access.event.name,
        event_starts_at=access.event.starts_at,
        event_timezone=access.event.timezone,
        is_builder=membership.is_builder,
        is_leader=access.is_leader,
        viewer=access.viewer,
        editable=access.open(_now()),
        closed_because=access.closed_because(_now()),
        status=status_of(intake, is_builder=membership.is_builder, matrix=matrix),
        missing=missing_answers(intake, is_builder=membership.is_builder, matrix=matrix),
        answers=AnswersOut.of(intake, matrix),
    )


def _not_on_team() -> HTTPException:
    return _http(
        IntakeError(
            "not_found",
            "You're not on this team, so there's no intake to fill in. Ask the team leader to "
            "invite you.",
        )
    )


@router.get(
    "/devices",
    summary="The devices the intake offers, and which ones Creator supports (D-12)",
    response_model=DevicesOut,
)
async def read_devices(user: CurrentUser) -> DevicesOut:
    return DevicesOut.of(device_matrix())


@router.get(
    "/teams/{team_id}/me",
    summary="Your intake on this team",
    response_model=MyIntakeOut,
)
async def read_my_intake(team_id: uuid.UUID, user: CurrentUser, db: Db) -> MyIntakeOut:
    access = await _access(db, team_id, user)
    if access.membership is None:
        raise _not_on_team()
    return _my_intake_out(access, await intake_of(db, access.membership.id), device_matrix())


@router.patch(
    "/teams/{team_id}/me",
    summary="Save some of your intake answers (only the fields you send change)",
    response_model=MyIntakeOut,
)
async def save_my_intake(
    team_id: uuid.UUID, body: IntakePatch, user: CurrentUser, db: Db
) -> MyIntakeOut:
    access = await _access(db, team_id, user)
    if access.membership is None:
        raise _not_on_team()
    matrix = device_matrix()
    try:
        intake = await save_own_intake(
            db, access, body.model_dump(exclude_unset=True), matrix=matrix, now=_now()
        )
    except IntakeError as problem:
        raise _http(problem) from None
    await db.commit()
    return _my_intake_out(access, intake, matrix)


@router.get(
    "/teams/{team_id}/members",
    summary="Every member's intake, including support needs (leader and event managers)",
    response_model=TeamIntakesOut,
)
async def read_team_intakes(team_id: uuid.UUID, user: CurrentUser, db: Db) -> TeamIntakesOut:
    access = await _access(db, team_id, user)
    try:
        rows = await team_intakes(db, access)
    except IntakeError as problem:
        raise _http(problem) from None
    matrix = device_matrix()
    show_needs = access.sees_others_needs
    members = [
        member_intake_out(
            row,
            matrix,
            status_of(row.intake, is_builder=row.is_builder, matrix=matrix),
            missing_answers(row.intake, is_builder=row.is_builder, matrix=matrix),
            # Your own needs are yours to see, whatever the team's status.
            show_needs=show_needs or row.user_id == user.user_id,
        )
        for row in rows
    ]
    return TeamIntakesOut(
        team_id=team_id,
        viewer=access.viewer,
        needs_visible=show_needs,
        members=members,
        counts=StatusCountsOut(
            complete=sum(m.status == IntakeStatus.COMPLETE for m in members),
            in_progress=sum(m.status == IntakeStatus.IN_PROGRESS for m in members),
            not_started=sum(m.status == IntakeStatus.NOT_STARTED for m in members),
            device_flags=sum(
                m.answers.device is not None and m.answers.device.support != Support.SUPPORTED
                for m in members
            ),
        ),
    )


def _can_edit_project(access: TeamAccess) -> bool:
    return access.is_leader and access.open(_now())


@router.get(
    "/teams/{team_id}/project",
    summary="What the team plans to build (INT-03)",
    response_model=ProjectOut,
)
async def read_project(team_id: uuid.UUID, user: CurrentUser, db: Db) -> ProjectOut:
    access = await _access(db, team_id, user)
    return ProjectOut.of(team_id, await project_of(db, team_id), _can_edit_project(access))


@router.put(
    "/teams/{team_id}/project",
    summary="Set what the team plans to build (leader). An empty summary removes it",
    response_model=ProjectOut,
)
async def write_project(
    team_id: uuid.UUID, body: ProjectIn, user: CurrentUser, db: Db
) -> ProjectOut:
    access = await _access(db, team_id, user)
    try:
        project = await save_project(db, access, body.summary, actor_id=user.user_id, now=_now())
    except IntakeError as problem:
        raise _http(problem) from None
    await db.commit()
    return ProjectOut.of(team_id, project, _can_edit_project(access))
