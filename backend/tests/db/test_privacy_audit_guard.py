"""The audit log stays append-only after E14.S5: the pseudonymise functions are the only way
to change an entry, they only work inside a real account deletion, and they (and the trigger)
only touch the deleted person's references (migration ``0141565d72c4``).

The first two tests are the reviewer's attack probes, turned into tests that the attack fails.
Everything runs as the least-privilege app role unless it says "owner".
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from pathcreators.privacy.erasure import DELETED_EMAIL, DELETED_NAME

PLACEHOLDER = "INSERT INTO users (id, email, display_name, disabled_at) VALUES (:p, :e, :n, now())"
NOT_THIS_TRANSACTION = "only an account this transaction is deleting can be pseudonymised"


@pytest.fixture
async def app(app_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(app_database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database_url)
    yield engine
    await engine.dispose()


async def _placeholder(conn: AsyncConnection) -> uuid.UUID:
    pseudonym = uuid.uuid4()
    await conn.execute(text(PLACEHOLDER), {"p": pseudonym, "e": DELETED_EMAIL, "n": DELETED_NAME})
    return pseudonym


async def _user(conn: AsyncConnection) -> uuid.UUID:
    user_id = uuid.uuid4()
    await conn.execute(
        text("INSERT INTO users (id, email, display_name) VALUES (:u, :e, 'Someone')"),
        {"u": user_id, "e": f"{user_id.hex[:10]}@example.org"},
    )
    return user_id


async def _audit(
    conn: AsyncConnection,
    *,
    action: str = "test.done",
    actor: uuid.UUID | None = None,
    target_type: str = "test",
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> uuid.UUID:
    entry = uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO audit_events (id, actor_type, actor_user_id, actor_name, action,"
            " target_type, target_id, details) VALUES (:id, :at, :au, :an, :a, :tt, :ti,"
            " CAST(:d AS jsonb))"
        ),
        {
            "id": entry,
            "at": "user" if actor else "system",
            "au": actor,
            "an": None if actor else "test",
            "a": action,
            "tt": target_type,
            "ti": target_id,
            "d": json.dumps(details or {}),
        },
    )
    return entry


async def _entry(engine: AsyncEngine, entry: uuid.UUID) -> tuple[Any, ...]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT actor_user_id, target_id, details FROM audit_events WHERE id = :i"),
                {"i": entry},
            )
        ).one()
    return tuple(row)


async def _pseudonymise(
    app: AsyncEngine, subject: uuid.UUID, *, delete_user: bool = False, begin: bool = False
) -> None:
    """An attempt in one transaction: optionally begin, delete the user, add a placeholder."""
    async with app.begin() as c:
        if begin:
            await c.execute(text("SELECT privacy_begin_erasure(:u)"), {"u": subject})
        if delete_user:
            await c.execute(text("DELETE FROM users WHERE id = :u"), {"u": subject})
        pseudonym = await _placeholder(c)
        await c.execute(
            text("SELECT privacy_pseudonymise_audit(:s, :p)"), {"s": subject, "p": pseudonym}
        )


# --- the reviewer's probes ---------------------------------------------------------------------


async def test_probe_cannot_rewrite_a_teams_history(app: AsyncEngine) -> None:
    team = uuid.uuid4()
    async with app.begin() as c:
        entry = await _audit(
            c,
            action="team.approved",
            target_type="team",
            target_id=str(team),
            details={"team": str(team), "github_login": "x"},
        )
    with pytest.raises(DBAPIError, match=NOT_THIS_TRANSACTION):
        await _pseudonymise(app, team)
    assert await _entry(app, entry) == (None, str(team), {"team": str(team), "github_login": "x"})


async def test_probe_cannot_delete_a_live_user_then_pseudonymise(app: AsyncEngine) -> None:
    async with app.begin() as c:
        victim = await _user(c)
        entry = await _audit(c, action="quota.changed", actor=victim, target_type="team")
    with pytest.raises(DBAPIError, match=NOT_THIS_TRANSACTION):
        await _pseudonymise(app, victim, delete_user=True)
    assert (await _entry(app, entry))[0] == victim


# --- the proof of a deletion -------------------------------------------------------------------


async def test_the_deletion_must_be_audited_in_the_same_transaction(app: AsyncEngine) -> None:
    async with app.begin() as c:
        victim = await _user(c)
        # An account.deleted written earlier, in another transaction, doesn't count.
        await _audit(c, action="account.deleted", target_type="user", target_id=str(victim))
    with pytest.raises(DBAPIError, match=r"must be audited \(account.deleted\) in this"):
        await _pseudonymise(app, victim, delete_user=True, begin=True)


async def test_a_role_holder_cannot_be_erased(app: AsyncEngine, owner: AsyncEngine) -> None:
    async with owner.begin() as c:
        admin = await _user(c)
        await c.execute(
            text("INSERT INTO role_grants (user_id, role) VALUES (:u, 'admin')"), {"u": admin}
        )
    with pytest.raises(DBAPIError, match="granted role"):
        async with app.begin() as c:
            await c.execute(text("SELECT privacy_begin_erasure(:u)"), {"u": admin})
    # Removing the grant behind the audit log's back doesn't help: its history still shows it.
    async with app.begin() as c:
        await c.execute(text("DELETE FROM role_grants WHERE user_id = :u"), {"u": admin})
        await _audit(c, action="role.granted", target_type="user", target_id=str(admin))
    with pytest.raises(DBAPIError, match="granted and never lost"):
        async with app.begin() as c:
            await c.execute(text("SELECT privacy_begin_erasure(:u)"), {"u": admin})


async def test_a_begun_deletion_must_finish_or_roll_back(app: AsyncEngine) -> None:
    async with app.begin() as c:
        victim = await _user(c)
    with pytest.raises(DBAPIError, match="not pseudonymised"):
        async with app.begin() as c:
            await c.execute(text("SELECT privacy_begin_erasure(:u)"), {"u": victim})
    async with app.connect() as c:
        assert await c.scalar(text("SELECT count(*) FROM users WHERE id = :u"), {"u": victim})


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM privacy_erasure_marks",
        "INSERT INTO privacy_erasure_marks (subject, txid, audit_seq) VALUES"
        " (gen_random_uuid(), pg_current_xact_id()::text::bigint, 0)",
        "UPDATE audit_events SET details = '{}'::jsonb",
    ],
)
async def test_the_app_role_cannot_forge_a_mark_or_update_directly(
    app: AsyncEngine, sql: str
) -> None:
    async with app.connect() as c:
        await c.execute(
            text("SELECT set_config('pathcreators.audit_pseudonymising', 'scrub', false)")
        )
        with pytest.raises(DBAPIError, match="permission denied"):
            await c.execute(text(sql))
        await c.rollback()


# --- what a real deletion rewrites -------------------------------------------------------------


async def test_only_the_persons_references_change(app: AsyncEngine) -> None:
    async with app.begin() as c:
        victim, other = await _user(c), await _user(c)
        v, o = str(victim), str(other)
        acted = await _audit(c, actor=victim, target_type="team", target_id=v)
        targeted = await _audit(c, target_type="user", target_id=v, details={"github_user_id": 5})
        nested = await _audit(
            c,
            target_type="team",
            details={
                "from_user_id": v,
                "to_user_id": o,
                "team": v,
                "member_user_ids": [o, v],
                "changes": {"decided_by_user_id": v, "note": v},
            },
        )
        untouched = await _audit(c, actor=other, details={"user_id": o, "github_login": "keep"})
    async with app.begin() as c:
        await c.execute(text("SELECT privacy_begin_erasure(:u)"), {"u": victim})
        await _audit(c, action="account.deleted", target_type="user", target_id=v)
        await c.execute(text("DELETE FROM users WHERE id = :u"), {"u": victim})
        pseudonym = await _placeholder(c)
        await c.execute(
            text("SELECT privacy_pseudonymise_audit(:s, :p)"), {"s": victim, "p": pseudonym}
        )
    p = str(pseudonym)
    # A user actor is rewritten; a *team* target that happens to hold the same string isn't.
    assert await _entry(app, acted) == (pseudonym, v, {})
    assert await _entry(app, targeted) == (None, p, {"github_user_id": "[removed]"})
    assert (await _entry(app, nested))[2] == {
        "from_user_id": p,
        "to_user_id": o,
        "team": v,
        "member_user_ids": [o, p],
        "changes": {"decided_by_user_id": p, "note": v},
    }
    assert await _entry(app, untouched) == (other, None, {"user_id": o, "github_login": "keep"})


@pytest.mark.parametrize(
    "change",
    [
        "action = 'test.changed'",
        "target_id = 'someone-else'",
        "details = jsonb_set(details, '{team}', '\"x\"')",
        "actor_user_id = gen_random_uuid()",
    ],
)
async def test_the_trigger_allows_only_the_rule_even_for_the_owner(
    owner: AsyncEngine, change: str
) -> None:
    subject, pseudonym = uuid.uuid4(), uuid.uuid4()
    async with owner.connect() as c:
        await _audit(
            c,
            action="test.guarded",
            target_type="team",
            target_id=str(subject),
            details={"team": "t", "user_id": str(subject)},
        )
        await c.execute(
            text("SELECT set_config('pathcreators.audit_pseudonymising', :m, true)"),
            {"m": f"rewrite:{subject}:{pseudonym}"},
        )
        with pytest.raises(DBAPIError, match="append-only"):
            async with c.begin_nested():
                await c.execute(
                    text(f"UPDATE audit_events SET {change} WHERE action = 'test.guarded'")  # noqa: S608
                )
        with pytest.raises(DBAPIError, match="append-only"):
            async with c.begin_nested():
                await c.execute(text("DELETE FROM audit_events WHERE action = 'test.guarded'"))
        await c.rollback()
