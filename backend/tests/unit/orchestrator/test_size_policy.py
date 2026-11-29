"""The database size policy (DATA-03, ADR-005): flag at 80 %, read-only at 100 %, stop at
120 %, unlock only under 80 %."""

from __future__ import annotations

import pytest

from pathcreators.integrations.teams_database.admin import (
    RoleSettings,
    SizeState,
    _plain_dsn,
    _ssl_from_query,
    decide_size_state,
    ident,
)

MB = 1024 * 1024


@pytest.mark.parametrize(
    ("size_mb", "previous", "expected"),
    [
        (10, None, SizeState.OK),
        (79, SizeState.OK, SizeState.OK),
        (80, SizeState.OK, SizeState.NEAR_LIMIT),
        (99, SizeState.NEAR_LIMIT, SizeState.NEAR_LIMIT),
        (100, SizeState.NEAR_LIMIT, SizeState.READ_ONLY),
        (119, SizeState.READ_ONLY, SizeState.READ_ONLY),
        (120, SizeState.READ_ONLY, SizeState.STOPPED),
        # Hysteresis: once locked, only back under 80 % unlocks.
        (90, SizeState.READ_ONLY, SizeState.READ_ONLY),
        (110, SizeState.STOPPED, SizeState.STOPPED),
        (90, SizeState.STOPPED, SizeState.STOPPED),
        (79, SizeState.STOPPED, SizeState.OK),
        (79, SizeState.READ_ONLY, SizeState.OK),
    ],
)
def test_decide(size_mb: int, previous: SizeState | None, expected: SizeState) -> None:
    assert decide_size_state(size_mb * MB, 100, previous, cleanup_open=False) is expected


def test_cleanup_window_wins() -> None:
    assert (
        decide_size_state(500 * MB, 100, SizeState.STOPPED, cleanup_open=True) is SizeState.CLEANUP
    )


@pytest.mark.parametrize("bad", ['x"; DROP ROLE admin; --', "Upper", "1abc", "a" * 64, ""])
def test_ident_refuses_anything_odd(bad: str) -> None:
    with pytest.raises(ValueError, match="identifier"):
        ident(bad)


def test_role_settings_validated() -> None:
    with pytest.raises(ValueError, match="connection_limit"):
        RoleSettings(connection_limit=0)
    with pytest.raises(ValueError, match="timeout"):
        RoleSettings(statement_timeout="30s'; DROP")


def test_dsn_handling() -> None:
    assert _plain_dsn("postgresql+asyncpg://u:p@h:5/db") == "postgresql://u:p@h:5/db"
    with pytest.raises(ValueError, match="postgresql"):
        _plain_dsn("mysql://u@h/db")
    dsn, ctx = _ssl_from_query("postgresql://u:p@h:5/db?sslmode=verify-full&application_name=x")
    assert dsn == "postgresql://u:p@h:5/db?application_name=x"
    assert not isinstance(ctx, str)
    assert ctx is not None
    assert ctx.check_hostname
    assert _ssl_from_query("postgresql://u@h/db?sslmode=require")[1] == "require"
    assert _ssl_from_query("postgresql://u@h/db")[1] is None


def test_scram_verifier_matches_the_rfc_test_vector() -> None:
    # RFC 7677 §3: user "user", password "pencil", salt "W22ZaJ0SNY7soEsUEjb6gQ==", i=4096.
    import base64

    from pathcreators.integrations.teams_database.admin import scram_sha256_verifier

    salt = base64.b64decode("W22ZaJ0SNY7soEsUEjb6gQ==")
    verifier = scram_sha256_verifier("pencil", salt=salt)
    iterations_salt, keys = verifier.removeprefix("SCRAM-SHA-256$").split("$")
    assert iterations_salt == "4096:W22ZaJ0SNY7soEsUEjb6gQ=="
    stored, server = keys.split(":")
    # ServerSignature in the RFC is HMAC(ServerKey, AuthMessage); check ServerKey through it.
    import hashlib
    import hmac

    auth_message = (
        "n=user,r=rOprNGfwEbeRWgbNEkqO,"
        "r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096,"
        "c=biws,r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0"
    )
    signature = hmac.new(base64.b64decode(server), auth_message.encode(), hashlib.sha256)
    assert base64.b64encode(signature.digest()).decode() == (
        "6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4="
    )
    assert len(base64.b64decode(stored)) == 32


def test_the_password_never_appears_in_ddl() -> None:
    from pathcreators.integrations.teams_database import TeamsDatabaseAdmin

    admin = TeamsDatabaseAdmin("postgresql://admin@db/postgres")
    sql = admin.role_statement("pc_e07s1_team", "s3cret-password-value", 3)
    assert "s3cret-password-value" not in sql
    assert "PASSWORD 'SCRAM-SHA-256$4096:" in sql
    assert "CONNECTION LIMIT 3" in sql
    for superuser_only in ("SUPERUSER", "REPLICATION", "BYPASSRLS"):
        assert superuser_only not in sql
