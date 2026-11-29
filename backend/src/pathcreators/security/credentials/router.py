"""/api/admin/credentials: the write-only org-credential admin API (NFR-01, GW-12).

FaithTech admins only (``require_role(Role.ADMIN)``; event managers get 403). Credentials can
be listed, created and rotated. No route returns a value, and responses are ``no-store``.
A rotation tells the gateways at once (``notify.py``): the next request uses the new value,
and a request racing the rotation is retried with it, so builders never notice (E12.S4).

Retire / restore take a credential out of use and back (refused with 409
``credential_in_use`` while an enabled upstream uses it; a retired one can't be rotated: 409
``credential_retired``).

Errors: 422 ``invalid_credential`` with ``fields``, 409 ``credential_name_taken``, 404
``not_found``, 503 ``credential_store_unavailable`` when the master key is missing.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status

from pathcreators.domain import audit
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import Db, problem, require_role
from pathcreators.security.auth.roles import Principal
from pathcreators.security.credentials.crypto import MasterKeyError
from pathcreators.security.credentials.models import CREDENTIAL_KINDS
from pathcreators.security.credentials.notify import credentials_changed
from pathcreators.security.credentials.schemas import (
    CredentialIn,
    CredentialKindsOut,
    CredentialOut,
    CredentialRotateIn,
)
from pathcreators.security.credentials.service import (
    CredentialError,
    CredentialInUseError,
    CredentialNameTakenError,
    CredentialNotFoundError,
    CredentialRetiredError,
    CredentialStore,
)
from pathcreators.security.credentials.settings import CredentialSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/admin/credentials", tags=["credentials"])

Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]


def get_store() -> CredentialStore:
    try:
        keyring = get_settings(CredentialSettings).keyring()
    except MasterKeyError as error:
        log.error("credentials.unavailable", reason=str(error))
        raise problem(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "credential_store_unavailable",
            "The credential store isn't set up on this server yet (its master key is missing). "
            "Ask the platform team.",
        ) from None
    return CredentialStore(keyring)


Store = Annotated[CredentialStore, Depends(get_store)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _refused(error: CredentialError) -> HTTPException:
    if isinstance(error, CredentialNotFoundError):
        return problem(status.HTTP_404_NOT_FOUND, error.code, error.message)
    detail: dict[str, object] = {"code": error.code, "message": error.message}
    if error.field:
        detail["fields"] = {error.field: error.message}
    if isinstance(error, CredentialInUseError):
        detail["upstreams"] = error.upstreams
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(
            error, CredentialNameTakenError | CredentialInUseError | CredentialRetiredError
        )
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(status_code=code, detail=detail)


@router.get("", summary="Org credentials (never their values)", response_model=list[CredentialOut])
async def read_credentials(
    user: Admin, db: Db, store: Store, response: Response
) -> list[CredentialOut]:
    _no_store(response)
    return [CredentialOut.of(c) for c in await store.list(db)]


@router.get("/kinds", summary="What a credential can be for", response_model=CredentialKindsOut)
async def read_kinds(user: Admin) -> CredentialKindsOut:
    return CredentialKindsOut(kinds=list(CREDENTIAL_KINDS))


@router.post(
    "",
    summary="Add a credential (write-only)",
    response_model=CredentialOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_credential(
    body: CredentialIn, user: Admin, db: Db, store: Store, response: Response
) -> CredentialOut:
    _no_store(response)
    try:
        credential = await store.create(
            db,
            name=body.name,
            kind=body.kind,
            value=body.value,
            description=body.description,
            actor=audit.Actor.user(user.user_id),
        )
    except CredentialError as error:
        raise _refused(error) from None
    await db.commit()
    return CredentialOut.of(credential)


@router.post(
    "/{credential_id}/rotate",
    summary="Replace a credential's value (write-only)",
    response_model=CredentialOut,
)
async def rotate_credential(
    credential_id: uuid.UUID,
    body: CredentialRotateIn,
    user: Admin,
    db: Db,
    store: Store,
    response: Response,
) -> CredentialOut:
    _no_store(response)
    try:
        credential = await store.rotate(
            db, credential_id, value=body.value, actor=audit.Actor.user(user.user_id)
        )
    except CredentialError as error:
        raise _refused(error) from None
    await db.commit()
    await credentials_changed()  # gateways switch to the new value within about a second
    return CredentialOut.of(credential)


@router.post(
    "/{credential_id}/retire",
    summary="Retire a credential: it is never used again until restored",
    response_model=CredentialOut,
)
async def retire_credential(
    credential_id: uuid.UUID, user: Admin, db: Db, store: Store, response: Response
) -> CredentialOut:
    _no_store(response)
    try:
        credential = await store.retire(db, credential_id, actor=audit.Actor.user(user.user_id))
    except CredentialError as error:
        raise _refused(error) from None
    await db.commit()
    await credentials_changed()
    return CredentialOut.of(credential)


@router.post(
    "/{credential_id}/restore",
    summary="Bring a retired credential back",
    response_model=CredentialOut,
)
async def restore_credential(
    credential_id: uuid.UUID, user: Admin, db: Db, store: Store, response: Response
) -> CredentialOut:
    _no_store(response)
    try:
        credential = await store.restore(db, credential_id, actor=audit.Actor.user(user.user_id))
    except CredentialError as error:
        raise _refused(error) from None
    await db.commit()
    await credentials_changed()
    return CredentialOut.of(credential)
