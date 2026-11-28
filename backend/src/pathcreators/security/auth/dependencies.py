"""Permission guards: reusable FastAPI dependencies.

    from pathcreators.domain.users.roles import Role
    from pathcreators.security.auth.dependencies import (
        CurrentUser, OptionalUser, require_event_role, require_role,
    )

    @router.get("/api/me/things")
    async def mine(user: CurrentUser): ...                     # any signed-in person (401)

    @router.post("/api/events", dependencies=[Depends(require_role(Role.EVENT_MANAGER))])
    async def create_event(...): ...                           # 403 unless event manager/admin

    @router.post("/api/events/{event_id}/teams")
    async def register_team(
        event_id: UUID, user: Principal = Depends(require_event_role(Role.PARTICIPANT))
    ): ...

Every guard checks CSRF on POST/PUT/PATCH/DELETE. Admins pass every role check. The same
guards serve the Creator device flow (E06.S1): its approval endpoint depends on
``require_user`` and gets the person signed in on the web.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import get_session
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import grants_of
from pathcreators.security.auth.csrf import csrf_ok
from pathcreators.security.auth.roles import Principal
from pathcreators.security.auth.runtime import AuthRuntime


def problem(status_code: int, code: str, message: str) -> HTTPException:
    """An error the web app and Creator can act on: a stable ``code`` and plain words."""
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def get_auth(request: Request) -> AuthRuntime:
    runtime: AuthRuntime | None = getattr(request.app.state, "auth", None)
    if runtime is None:
        raise problem(503, "auth_unavailable", "Sign-in isn't available right now.")
    return runtime


Auth = Annotated[AuthRuntime, Depends(get_auth)]
Db = Annotated[AsyncSession, Depends(get_session)]


async def csrf_protect(request: Request, auth: Auth) -> None:
    """Refuse a state-changing request without a valid CSRF token (403 ``csrf_failed``)."""
    if not csrf_ok(request, auth.config):
        raise problem(
            status.HTTP_403_FORBIDDEN,
            "csrf_failed",
            "This page is out of date. Reload it, then try again.",
        )


async def get_principal(request: Request, auth: Auth, db: Db) -> Principal | None:
    """The signed-in person, or None. Never raises for a missing or stale session.
    FastAPI resolves it once per request, however many guards depend on it."""
    principal: Principal | None = None
    token = request.cookies.get(auth.config.session_cookie)
    if token:
        session = await auth.sessions.resolve(db, token)
        user = await db.get(User, session.user_id) if session else None
        if session is not None and user is not None and user.disabled_at is None:
            principal = Principal(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                session_id=session.id,
                issuer=session.issuer,
                grants=tuple(await grants_of(db, user.id)),
            )
        await db.commit()  # persists a last_seen_at touch or an expired-session delete
    return principal


OptionalUser = Annotated[Principal | None, Depends(get_principal)]


async def require_user(request: Request, auth: Auth, principal: OptionalUser) -> Principal:
    """A signed-in person (401 ``not_signed_in``), with CSRF checked on unsafe methods."""
    if principal is None:
        raise problem(
            status.HTTP_401_UNAUTHORIZED, "not_signed_in", "Sign in to PathCreators to continue."
        )
    await csrf_protect(request, auth)
    return principal


CurrentUser = Annotated[Principal, Depends(require_user)]


def _forbidden() -> HTTPException:
    return problem(
        status.HTTP_403_FORBIDDEN,
        "forbidden",
        "Your account can't do this. Ask a FaithTech admin if you think it should.",
    )


def require_role(*roles: Role) -> Callable[[Principal], Awaitable[Principal]]:
    """A person with any of ``roles`` platform-wide (admins always pass)."""
    if not roles:
        raise ValueError("require_role needs at least one role")

    async def guard(principal: CurrentUser) -> Principal:
        if not principal.has_role(*roles):
            raise _forbidden()
        return principal

    return guard


def require_event_role(
    *roles: Role, param: str = "event_id"
) -> Callable[..., Awaitable[Principal]]:
    """A person with any of ``roles`` in the event named by the path parameter ``param``.
    Granted roles (platform-wide or for that event) and team roles both count."""
    if not roles:
        raise ValueError("require_event_role needs at least one role")

    async def guard(request: Request, principal: CurrentUser, db: Db) -> Principal:
        raw: Any = request.path_params.get(param)
        try:
            event_id = uuid.UUID(str(raw))
        except ValueError:
            raise problem(404, "not_found", "We can't find that event.") from None
        if not await principal.has_event_role(db, event_id, *roles):
            raise _forbidden()
        return principal

    return guard
