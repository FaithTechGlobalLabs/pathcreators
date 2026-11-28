"""Roles and permission guards (E04.S1.T3), plus the dev-only local login (T2)."""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import APIRouter, Depends, FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.security.auth.dependencies import (
    CurrentUser,
    require_event_role,
    require_role,
)
from pathcreators.security.auth.roles import (
    register_event_role_source,
    unregister_event_role_source,
)
from pathcreators.settings import Environment
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._events_support import insert_event

EVENT_A = uuid.uuid4()
EVENT_B = uuid.uuid4()


def _guarded_app(database_url: str) -> FastAPI:
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(database_url)))
    r = APIRouter(prefix="/t")

    @r.get("/user")
    async def any_user(user: CurrentUser) -> dict[str, str]:
        return {"id": str(user.user_id)}

    @r.post("/user")
    async def any_user_post(user: CurrentUser) -> dict[str, str]:
        return {"id": str(user.user_id)}

    @r.get("/manager", dependencies=[Depends(require_role(Role.EVENT_MANAGER))])
    async def manager() -> dict[str, bool]:
        return {"ok": True}

    @r.get("/admin", dependencies=[Depends(require_role(Role.ADMIN))])
    async def admin() -> dict[str, bool]:
        return {"ok": True}

    for name, role in (
        ("manage", Role.EVENT_MANAGER),
        ("lead", Role.LEADER),
        ("build", Role.BUILDER),
        ("participate", Role.PARTICIPANT),
    ):
        r.add_api_route(
            f"/events/{{event_id}}/{name}",
            _ok,
            methods=["GET"],
            dependencies=[Depends(require_event_role(role))],
        )
    app.include_router(r)
    return app


async def _ok() -> dict[str, bool]:
    return {"ok": True}


class FakeTeams:
    """Stands in for team membership (domain-teams, E04.S3)."""

    def __init__(self) -> None:
        self.roles: dict[tuple[uuid.UUID, uuid.UUID], set[Role]] = {}

    async def roles_for(
        self, db: AsyncSession, user_id: uuid.UUID, event_id: uuid.UUID
    ) -> set[Role]:
        return self.roles.get((user_id, event_id), set())


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(
        migrated_database_url, monkeypatch, app=_guarded_app(migrated_database_url)
    ) as harness:
        yield harness


@pytest.fixture
def teams() -> Iterator[FakeTeams]:
    source = FakeTeams()
    register_event_role_source(source)
    yield source
    unregister_event_role_source(source)


async def _grant(auth: AuthHarness, email: str, role: Role, event: uuid.UUID | None = None) -> None:
    database: Database = auth.app.state.database
    async with database.session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        if event is not None:
            await insert_event(db, event)  # role_grants.event_id references events (E04.S2)
        await grant_role(db, user.id, role, event_id=event)
        await db.commit()


async def _status(auth: AuthHarness, path: str) -> int:
    return (await auth.client.get(path)).status_code


async def test_signed_out_people_get_401(auth: AuthHarness) -> None:
    response = await auth.client.get("/t/user")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "not_signed_in"
    assert await _status(auth, "/t/manager") == 401
    assert await _status(auth, f"/t/events/{EVENT_A}/participate") == 401


async def test_guards_check_csrf_on_state_changes(auth: AuthHarness) -> None:
    await auth.sign_in("maya@example.org")
    assert (await auth.client.post("/t/user")).status_code == 403
    assert (await auth.post("/t/user")).status_code == 200


async def test_a_new_account_is_a_participant_only(auth: AuthHarness) -> None:
    await auth.sign_in("maya@example.org")
    assert await _status(auth, "/t/user") == 200
    assert await _status(auth, "/t/manager") == 403
    assert await _status(auth, "/t/admin") == 403
    assert (await auth.client.get("/t/admin")).json()["detail"]["code"] == "forbidden"
    assert await _status(auth, f"/t/events/{EVENT_A}/manage") == 403
    # Being a participant of an event needs a team:
    assert await _status(auth, f"/t/events/{EVENT_A}/participate") == 403


async def test_platform_event_manager(auth: AuthHarness) -> None:
    await auth.sign_in("sam@example.org")
    await _grant(auth, "sam@example.org", Role.EVENT_MANAGER)
    assert await _status(auth, "/t/manager") == 200
    assert await _status(auth, "/t/admin") == 403
    assert await _status(auth, f"/t/events/{EVENT_A}/manage") == 200
    assert await _status(auth, f"/t/events/{EVENT_B}/manage") == 200
    assert await _status(auth, f"/t/events/{EVENT_A}/lead") == 403
    session = (await auth.client.get("/api/auth/session")).json()
    assert session["user"]["roles"] == ["event-manager", "participant"]


async def test_event_manager_for_one_event(auth: AuthHarness) -> None:
    await auth.sign_in("sam@example.org")
    await _grant(auth, "sam@example.org", Role.EVENT_MANAGER, EVENT_A)
    assert await _status(auth, f"/t/events/{EVENT_A}/manage") == 200
    assert await _status(auth, f"/t/events/{EVENT_B}/manage") == 403
    assert await _status(auth, "/t/manager") == 403  # not platform-wide
    user = (await auth.client.get("/api/auth/me")).json()
    assert user["roles"] == ["participant"]
    assert user["event_roles"] == [{"event_id": str(EVENT_A), "role": "event-manager"}]


async def test_admin_passes_every_guard(auth: AuthHarness) -> None:
    await auth.sign_in("root@example.org")
    await _grant(auth, "root@example.org", Role.ADMIN)
    for path in ("/t/manager", "/t/admin", f"/t/events/{EVENT_B}/lead"):
        assert await _status(auth, path) == 200, path
    roles = (await auth.client.get("/api/auth/me")).json()["roles"]
    assert roles == ["admin", "event-manager", "participant"]


async def test_team_roles_come_from_registered_sources(auth: AuthHarness, teams: FakeTeams) -> None:
    leader = (await auth.sign_in("lea@example.org")).json()["user"]["id"]
    teams.roles[(uuid.UUID(leader), EVENT_A)] = {Role.LEADER}
    assert await _status(auth, f"/t/events/{EVENT_A}/lead") == 200
    assert await _status(auth, f"/t/events/{EVENT_A}/participate") == 200  # implied
    assert await _status(auth, f"/t/events/{EVENT_A}/build") == 403
    assert await _status(auth, f"/t/events/{EVENT_A}/manage") == 403
    assert await _status(auth, f"/t/events/{EVENT_B}/lead") == 403

    teams.roles[(uuid.UUID(leader), EVENT_B)] = {Role.BUILDER}
    assert await _status(auth, f"/t/events/{EVENT_B}/build") == 200
    assert await _status(auth, f"/t/events/{EVENT_B}/participate") == 200


async def test_a_bad_event_id_is_not_found(auth: AuthHarness) -> None:
    await auth.sign_in("maya@example.org")
    assert await _status(auth, "/t/events/not-a-uuid/manage") == 404


async def test_team_roles_cannot_be_granted(auth: AuthHarness) -> None:
    from pathcreators.domain.users.service import RoleNotGrantableError

    await auth.sign_in("maya@example.org")
    with pytest.raises(RoleNotGrantableError):
        await _grant(auth, "maya@example.org", Role.LEADER, EVENT_A)
    with pytest.raises(RoleNotGrantableError):
        await _grant(auth, "maya@example.org", Role.ADMIN, EVENT_A)


# --- dev-only local login ---------------------------------------------------------------


async def test_dev_login_is_off_unless_switched_on(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url, monkeypatch, PATHCREATORS_ENVIRONMENT="local"
    ) as auth:
        await auth.refresh_csrf()
        response = await auth.post("/api/auth/dev-login", {"email": "dev@example.org"})
        assert response.status_code == 404
        assert (await auth.client.get("/api/auth/session")).json()["dev_login"] is False


async def test_dev_login_works_locally_when_switched_on(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url,
        monkeypatch,
        PATHCREATORS_ENVIRONMENT="local",
        PATHCREATORS_AUTH_DEV_LOGIN_ENABLED="true",
    ) as auth:
        await auth.refresh_csrf()
        assert (await auth.client.get("/api/auth/session")).json()["dev_login"] is True
        no_csrf = await auth.client.post("/api/auth/dev-login", json={"email": "dev@example.org"})
        assert no_csrf.status_code == 403
        response = await auth.post("/api/auth/dev-login", {"email": "Dev@Example.org"})
        assert response.status_code == 200
        assert response.json()["user"]["email"] == "dev@example.org"
        assert auth.outbox == []
        assert (await auth.client.get("/api/auth/me")).status_code == 200


async def test_dev_login_is_hard_disabled_outside_local_even_if_config_slips(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Belt and braces: config.py refuses to start, and the endpoint itself also checks."""
    async with auth_harness(migrated_database_url, monkeypatch) as auth:
        runtime = auth.runtime
        for environment in (Environment.STAGING, Environment.PRODUCTION, Environment.TEST):
            runtime.config = dataclasses.replace(
                runtime.config, environment=environment, dev_login_enabled=True
            )
            await auth.refresh_csrf()
            response = await auth.post("/api/auth/dev-login", {"email": "dev@example.org"})
            assert response.status_code == 404, environment
