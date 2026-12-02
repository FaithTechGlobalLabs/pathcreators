"""/api/admin/people (#48): People and roles for FaithTech admins, on a real database.

The web version of the role commands, with their rules: admins only; an invite-tainted
account is refused unless the admin wipes it first (``reclaim``); every change is audited by
the admin who made it; an admin can't remove their own admin role.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from pathcreators.domain.users.roles import Role
from tests.db._auth_support import AuthHarness
from tests.db.test_invites import (
    ADMIN,
    MAYA,
    PASSWORD,
    _as_admin,
    _event,
    _grant,
    _password_sign_in,
    _scalar,
)
from tests.db.test_invites_cli import auth
from tests.db.test_invites_review import VICTIM, _squat

__all__ = ["auth"]

URL = "/api/admin/people"


def _person(body: dict[str, Any], email: str) -> dict[str, Any]:
    found: list[dict[str, Any]] = [p for p in body["people"] if p["email"] == email]
    assert found, body
    return found[0]


async def test_only_admins_reach_the_page(auth: AuthHarness) -> None:
    async with auth.from_ip("192.0.2.180") as signed_out:
        assert (await signed_out.client.get(URL)).status_code == 401
    await auth.sign_in(MAYA)
    await auth.refresh_csrf()
    assert (await auth.client.get(URL)).status_code == 403
    refused = await auth.post(f"{URL}/grants", {"email": MAYA, "role": "admin"})
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "forbidden"
    # An event manager (of every event) is refused too.
    await _grant(auth, MAYA, Role.EVENT_MANAGER)
    await auth.refresh_csrf()
    assert (await auth.client.get(URL)).status_code == 403
    assert (await auth.post(f"{URL}/grants", {"email": MAYA, "role": "admin"})).status_code == 403
    assert await _scalar_roles(auth) == 1  # only the manager grant made above


async def _scalar_roles(auth: AuthHarness) -> int:
    from sqlalchemy import func, select

    from pathcreators.db.session import Database
    from pathcreators.domain.users.models import RoleGrant

    database: Database = auth.app.state.database
    async with database.session() as db:
        return int(await db.scalar(select(func.count()).select_from(RoleGrant)) or 0)


async def test_an_admin_lists_grants_and_revokes_with_audit(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    await auth.refresh_csrf()
    event = await _event(auth)

    # A manager of one event, for someone who has never signed in: the account is made.
    made = await auth.post(
        f"{URL}/grants",
        {"email": "Sam@Example.org", "role": "event-manager", "event_id": str(event)},
    )
    assert made.status_code == 200, made.text
    body = made.json()
    assert (body["granted"], body["created"], body["wiped"]) == (True, True, False)
    assert body["person"]["email"] == "sam@example.org"
    assert body["person"]["grants"] == [
        {
            "role": "event-manager",
            "event_id": str(event),
            "event_name": body["person"]["grants"][0]["event_name"],
        }
    ]
    assert body["person"]["grants"][0]["event_name"]
    again = await auth.post(
        f"{URL}/grants",
        {"email": "sam@example.org", "role": "event-manager", "event_id": str(event)},
    )
    assert again.json()["granted"] is False
    # Every event, too.
    every = await auth.post(f"{URL}/grants", {"email": "sam@example.org", "role": "event-manager"})
    assert len(every.json()["person"]["grants"]) == 2

    listed = await auth.client.get(URL)
    assert listed.status_code == 200
    people = listed.json()
    assert people["truncated"] is False
    # People with a role come first.
    assert {p["email"] for p in people["people"][:2]} == {ADMIN, "sam@example.org"}
    assert _person(people, ADMIN)["grants"] == [
        {"role": "admin", "event_id": None, "event_name": None}
    ]
    searched = (await auth.client.get(URL, params={"search": "SAM@"})).json()
    assert [p["email"] for p in searched["people"]] == ["sam@example.org"]

    sam = body["person"]["user_id"]
    revoked = await auth.post(
        f"{URL}/{sam}/revoke", {"role": "event-manager", "event_id": str(event)}
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["grants"] == [
        {"role": "event-manager", "event_id": None, "event_name": None}
    ]
    gone = await auth.post(f"{URL}/{sam}/revoke", {"role": "event-manager", "event_id": str(event)})
    assert gone.status_code == 409
    assert gone.json()["detail"]["code"] == "grant_not_found"

    # Audited, by the admin (not the system's "admin-command").
    rows = await _scalar(
        engine,
        "SELECT string_agg(action || ':' || actor_type, ',' ORDER BY seq) FROM audit_events "
        "WHERE target_id = :t AND action LIKE 'role.%'",
        t=sam,
    )
    assert rows == "role.granted:user,role.granted:user,role.revoked:user"


async def test_refusals_say_what_to_do(auth: AuthHarness) -> None:
    await _as_admin(auth)
    await auth.refresh_csrf()
    event = await _event(auth)
    bad_email = await auth.post(f"{URL}/grants", {"email": "not an email", "role": "admin"})
    assert (bad_email.status_code, bad_email.json()["detail"]["code"]) == (422, "invalid_email")
    scoped_admin = await auth.post(
        f"{URL}/grants", {"email": MAYA, "role": "admin", "event_id": str(event)}
    )
    assert scoped_admin.json()["detail"]["code"] == "role_not_grantable"
    no_event = await auth.post(
        f"{URL}/grants",
        {
            "email": MAYA,
            "role": "event-manager",
            "event_id": "00000000-0000-4000-8000-000000000000",
        },
    )
    assert (no_event.status_code, no_event.json()["detail"]["code"]) == (404, "event_not_found")
    participant = await auth.post(f"{URL}/grants", {"email": MAYA, "role": "participant"})
    assert participant.status_code == 422
    me = _person((await auth.client.get(URL)).json(), ADMIN)["user_id"]
    own = await auth.post(f"{URL}/{me}/revoke", {"role": "admin"})
    assert (own.status_code, own.json()["detail"]["code"]) == (409, "own_admin")
    assert await _scalar_roles(auth) == 1


async def test_an_unproven_invite_account_is_refused_unless_wiped(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str], engine: AsyncEngine
) -> None:
    """The CLI's rule: a squatter set up the address through an unlocked invite link. A role
    given now would be theirs, so it is refused; "wipe and grant" removes their password and
    sessions first, and only the address's owner gets the role."""
    await _squat(auth, capsys, VICTIM)
    await _as_admin(auth)
    await auth.refresh_csrf()
    listed = (await auth.client.get(URL, params={"search": VICTIM})).json()
    assert _person(listed, VICTIM)["invite_unproven"] is True

    async with auth.from_ip("203.0.113.90") as squatter:
        assert (await _password_sign_in(squatter, VICTIM, PASSWORD)).status_code == 200
        refused = await auth.post(f"{URL}/grants", {"email": VICTIM, "role": "admin"})
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "account_unproven"
        message = refused.json()["detail"]["message"]
        # The reason, what fixes it (an email sign-in), and the admin's way through (#6).
        assert "invite link" in message
        assert "sign in with an email link or code first" in message
        assert '"Remove password and give role"' in message
        assert await _scalar_roles(auth) == 1  # only the admin's own
        # Still signed in: nothing was wiped by the refusal.
        assert (await squatter.client.get("/api/auth/me")).status_code == 200

        wiped = await auth.post(
            f"{URL}/grants", {"email": VICTIM, "role": "admin", "reclaim": True}
        )
        assert wiped.status_code == 200, wiped.text
        assert (wiped.json()["wiped"], wiped.json()["granted"]) == (True, True)
        assert wiped.json()["person"]["invite_unproven"] is False
        assert (await squatter.client.get("/api/auth/me")).status_code == 401
        assert (await _password_sign_in(squatter, VICTIM, PASSWORD)).status_code == 400

    actor = await _scalar(
        engine,
        # The newest: other tests in this database wipe accounts too (from the CLI, as system).
        "SELECT actor_type FROM audit_events WHERE action = 'account.wiped_before_grant'"
        " ORDER BY seq DESC LIMIT 1",
    )
    assert actor == "user"
    async with auth.from_ip("203.0.113.91") as owner:
        assert "admin" in (await owner.sign_in(VICTIM)).json()["user"]["roles"]


async def test_two_admins_removing_each_other_at_once_leave_one(auth: AuthHarness) -> None:
    """Security review #6: the admin grants are locked, so of two revokes at once the second
    sees it would leave no admin, and is refused."""
    import asyncio

    from pathcreators.db.session import Database
    from pathcreators.domain.users import people
    from pathcreators.domain.users.service import find_user_by_email

    other = "lee-admin@example.org"
    await _as_admin(auth)
    async with auth.from_ip("192.0.2.240") as lee:
        await lee.sign_in(other)
    await _grant(auth, other, Role.ADMIN)
    database: Database = auth.app.state.database
    async with database.session() as db:
        a = await find_user_by_email(db, ADMIN)
        b = await find_user_by_email(db, other)
        assert a is not None
        assert b is not None
        a_id, b_id = a.id, b.id

    first_done = asyncio.Event()

    async def revoke(target: Any, by: Any, wait: bool) -> str:
        async with database.session() as db:
            try:
                if wait:
                    await first_done.wait()
                await people.revoke(db, user_id=target, role="admin", event_id=None, by=by)
            except people.PeopleError as error:
                await db.rollback()
                return error.code
            if not wait:
                # Hold the locks a moment while the other revoke starts and waits on them.
                first_done.set()
                await asyncio.sleep(0.3)
            await db.commit()
            return "ok"

    results = await asyncio.gather(revoke(b_id, a_id, False), revoke(a_id, b_id, True))
    assert sorted(results) == ["last_admin", "ok"]
    assert await _scalar_roles(auth) == 1


async def test_a_grant_checks_the_account_made_a_moment_before_under_its_lock(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review #7: an invite link setting up the address between the check and the
    grant can't slip through: the check runs after the account exists, under its lock."""
    from pathcreators.domain.users import people
    from pathcreators.security.passwords.service import set_password_hash

    original = people.ensure_user_for_email  # type: ignore[attr-defined]

    async def made_by_an_invite_meanwhile(db: Any, email: str) -> Any:
        user, created = await original(db, email)
        # As if an unlocked invite link had just set up this address, with its password.
        await set_password_hash(
            db, user.id, "$argon2id$v=19$m=1,t=1,p=1$c2FsdA$aGFzaA", source="invite_setup"
        )
        return user, created

    monkeypatch.setattr(people, "ensure_user_for_email", made_by_an_invite_meanwhile)
    await _as_admin(auth)
    await auth.refresh_csrf()
    refused = await auth.post(f"{URL}/grants", {"email": "new@example.org", "role": "admin"})
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "account_unproven"


async def test_search_matches_percent_and_underscore_literally(auth: AuthHarness) -> None:
    """Security review #9: % and _ in the search box are characters, not wildcards."""
    await _as_admin(auth)
    await auth.refresh_csrf()
    for email in ("a_b@example.org", "axb@example.org"):
        made = await auth.post(f"{URL}/grants", {"email": email, "role": "event-manager"})
        assert made.status_code == 200, made.text
    found = (await auth.client.get(URL, params={"search": "a_b"})).json()["people"]
    assert [p["email"] for p in found] == ["a_b@example.org"]
    assert (await auth.client.get(URL, params={"search": "%"})).json()["people"] == []


async def test_the_list_reads_manager_set_passwords_in_one_query(auth: AuthHarness) -> None:
    """Review nit: no query per person, however many have a password."""
    from sqlalchemy import event

    from pathcreators.db.session import Database
    from pathcreators.domain.users import people
    from pathcreators.domain.users.service import ensure_user_for_email
    from pathcreators.security.passwords.service import set_password_hash

    database: Database = auth.app.state.database

    async def statements(count: int) -> int:
        async with database.session() as db:
            for i in range(count):
                user, _ = await ensure_user_for_email(db, f"n1-{count}-{i}@example.org")
                await set_password_hash(db, user.id, "$argon2id$x", source="manager_reset")
            await db.commit()
        seen: list[str] = []

        def count_it(*args: Any) -> None:
            seen.append(str(args[2]))

        engine = database.engine.sync_engine
        event.listen(engine, "before_cursor_execute", count_it)
        try:
            async with database.session() as db:
                found, _ = await people.list_people(db, search=f"n1-{count}-")
                assert len(found) == count
                assert all(p.invite_unproven for p in found)
        finally:
            event.remove(engine, "before_cursor_execute", count_it)
        return len(seen)

    assert await statements(1) == await statements(4)
