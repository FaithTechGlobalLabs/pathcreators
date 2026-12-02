"""/api/admin/people: People and roles (#48), FaithTech admins only.

The web version of ``python -m pathcreators.domain.users list | grant | revoke``, with the
same rules (``people.py``). Event managers and everyone else get 403 ``forbidden``.

* ``GET /api/admin/people?search=``: people with a granted role first, then everyone else.
* ``POST /api/admin/people/grants``: ``{email, role, event_id, reclaim}``. 409
  ``account_unproven`` for an invite-tainted account unless ``reclaim``; 404
  ``event_not_found``; 422 ``invalid_email`` / ``role_not_grantable``.
* ``POST /api/admin/people/{user_id}/revoke``: ``{role, event_id}``. 409 ``own_admin``
  (an admin can't remove their own admin role) and ``grant_not_found``; 404 ``not_found``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from pathcreators.domain.users import people
from pathcreators.domain.users.roles import Role
from pathcreators.gateway.access import revocations
from pathcreators.security.auth.dependencies import Db, problem, require_role
from pathcreators.security.auth.roles import Principal

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/admin/people", tags=["people"])

Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]

GrantableRole = Literal["admin", "event-manager"]

STATUS_OF = {
    "account_unproven": status.HTTP_409_CONFLICT,
    "own_admin": status.HTTP_409_CONFLICT,
    "last_admin": status.HTTP_409_CONFLICT,
    "grant_not_found": status.HTTP_409_CONFLICT,
    "not_found": status.HTTP_404_NOT_FOUND,
    "event_not_found": status.HTTP_404_NOT_FOUND,
}


class AdminPersonGrantOut(BaseModel):
    role: GrantableRole
    event_id: uuid.UUID | None = Field(description="None: every event")
    event_name: str | None


class AdminPersonOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    last_sign_in_at: datetime | None
    disabled: bool
    invite_unproven: bool = Field(
        description="Set up through an invite link and the address not proven by email yet: "
        "a grant is refused unless the account is wiped first (reclaim)"
    )
    grants: list[AdminPersonGrantOut]

    @classmethod
    def of(cls, person: people.Person) -> AdminPersonOut:
        return cls(
            user_id=person.user_id,
            email=person.email,
            display_name=person.display_name,
            last_sign_in_at=person.last_sign_in_at,
            disabled=person.disabled,
            invite_unproven=person.invite_unproven,
            grants=[
                AdminPersonGrantOut(
                    role="admin" if g.role == Role.ADMIN.value else "event-manager",
                    event_id=g.event_id,
                    event_name=g.event_name,
                )
                for g in person.grants
            ],
        )


class AdminPeopleOut(BaseModel):
    people: list[AdminPersonOut]
    truncated: bool = Field(description="There are more: search to narrow the list")


class RoleGrantIn(BaseModel):
    email: str = Field(max_length=320)
    role: GrantableRole
    event_id: uuid.UUID | None = Field(
        default=None, description="event-manager only; None: every event"
    )
    reclaim: bool = Field(
        default=False,
        description="If an invite link set up the account and the address is unproven: remove "
        "its password and end its sessions, tokens and Creator approvals first",
    )


class RoleGrantOut(BaseModel):
    person: AdminPersonOut
    granted: bool = Field(description="False: they already had it")
    created: bool = Field(description="A new account, theirs at their first sign-in")
    wiped: bool = Field(description="The invite-set password and sessions were removed first")


class RoleRevokeIn(BaseModel):
    role: GrantableRole
    event_id: uuid.UUID | None = None


def _refused(error: people.PeopleError) -> HTTPException:
    code = STATUS_OF.get(error.code, status.HTTP_422_UNPROCESSABLE_CONTENT)
    return problem(code, error.code, error.message)


@router.get("", summary="People and their granted roles", response_model=AdminPeopleOut)
async def read_people(
    user: Admin,
    db: Db,
    search: Annotated[str | None, Query(max_length=100)] = None,
) -> AdminPeopleOut:
    found, truncated = await people.list_people(db, search=search)
    return AdminPeopleOut(people=[AdminPersonOut.of(p) for p in found], truncated=truncated)


@router.post("/grants", summary="Give someone a role", response_model=RoleGrantOut)
async def create_grant(body: RoleGrantIn, user: Admin, db: Db) -> RoleGrantOut:
    try:
        result = await people.grant(
            db,
            email=body.email,
            role=body.role,
            event_id=body.event_id,
            reclaim=body.reclaim,
            by=user.user_id,
        )
    except people.PeopleError as error:
        await db.rollback()
        raise _refused(error) from None
    await db.commit()
    # A wipe revoked builder tokens: every gateway replica drops them now, not in 45 s.
    await revocations.announce(db)
    log.info(
        "people.role_granted",
        role=body.role,
        scope="event" if body.event_id else "every-event",
        granted=result.granted,
        wiped=result.wiped,
    )
    return RoleGrantOut(
        person=AdminPersonOut.of(result.person),
        granted=result.granted,
        created=result.created,
        wiped=result.wiped,
    )


@router.post("/{user_id}/revoke", summary="Take a role away", response_model=AdminPersonOut)
async def revoke_grant(
    user_id: uuid.UUID, body: RoleRevokeIn, user: Admin, db: Db
) -> AdminPersonOut:
    try:
        found = await people.revoke(
            db, user_id=user_id, role=body.role, event_id=body.event_id, by=user.user_id
        )
    except people.PeopleError as error:
        await db.rollback()
        raise _refused(error) from None
    await db.commit()
    return AdminPersonOut.of(found)
