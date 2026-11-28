"""Small pieces of sign-in: tokens, hashes, rate limits, emails, names, roles."""

from __future__ import annotations

import uuid

import pytest

from pathcreators.domain.users.identity import InvalidEmailError, normalise_email
from pathcreators.domain.users.roles import Role, implied_roles
from pathcreators.domain.users.service import (
    Grant,
    clean_display_name,
    display_name_from_email,
)
from pathcreators.security.auth.ratelimit import InMemoryRateLimiter, RedisRateLimiter
from pathcreators.security.auth.roles import Principal
from pathcreators.security.auth.router import safe_next_path
from pathcreators.security.auth.tokens import (
    email_ref,
    keyed_hash,
    new_code,
    new_link_token,
    session_hash,
)


def test_codes_are_six_digits_and_tokens_are_long() -> None:
    codes = {new_code() for _ in range(200)}
    assert all(len(c) == 6 and c.isdigit() for c in codes)
    assert len(codes) > 150
    token = new_link_token()
    assert len(token) >= 43  # 32 random bytes, url-safe base64 (>= 128 bits per ADR-006)
    assert token != new_link_token()


def test_hashes_are_keyed_and_separated_by_purpose() -> None:
    key, other = b"k" * 32, b"o" * 32
    assert keyed_hash(key, "code", "x") != keyed_hash(other, "code", "x")
    assert keyed_hash(key, "code", "x") != keyed_hash(key, "link", "x")
    assert len(keyed_hash(key, "code", "x")) == 32 == len(session_hash("t"))
    assert email_ref(key, "maya@example.org") == email_ref(key, "maya@example.org")
    assert "maya" not in email_ref(key, "maya@example.org")


async def test_in_memory_rate_limit_resets_each_window() -> None:
    now = [0.0]
    limiter = InMemoryRateLimiter(clock=lambda: now[0])
    assert [await limiter.hit("k", 2, 60) for _ in range(3)] == [True, True, False]
    assert await limiter.hit("other", 2, 60) is True
    now[0] = 60.0
    assert await limiter.hit("k", 2, 60) is True


async def test_redis_rate_limit_fails_open_in_development() -> None:
    limiter = RedisRateLimiter.from_url("redis://127.0.0.1:1/0", fail_open=True)
    try:
        assert await limiter.hit("k", 1, 60) is True
    finally:
        await limiter.close()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("  Maya.Cohen@Example.ORG ", "maya.cohen@example.org"), ("a+b@x.io", "a+b@x.io")],
)
def test_emails_are_normalised(raw: str, expected: str) -> None:
    assert normalise_email(raw) == expected


@pytest.mark.parametrize("raw", ["", "maya", "maya@", "@x.org", "a b@x.org", "a@x", "a@@x.org"])
def test_bad_emails_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidEmailError):
        normalise_email(raw)


def test_names_from_email_and_cleaning() -> None:
    assert display_name_from_email("maya.cohen+build@x.org") == "Maya Cohen"
    assert display_name_from_email("daniel_o-neil@x.org") == "Daniel O Neil"
    assert clean_display_name("  Maya \t Cohen\n") == "Maya Cohen"
    with pytest.raises(ValueError, match="Add a name"):
        clean_display_name(" \u0000 ")
    with pytest.raises(ValueError, match="100"):
        clean_display_name("x" * 101)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/teams/1", "/teams/1"),
        ("/device?code=AB-CD", "/device?code=AB-CD"),
        (None, None),
        ("", None),
        ("https://evil.example", None),
        ("//evil.example", None),
        ("/\\evil.example", None),
        ("/ok\nSet-Cookie: x", None),
        ("/sign-in", None),
        ("teams", None),
    ],
)
def test_next_paths_stay_on_this_site(value: str | None, expected: str | None) -> None:
    assert safe_next_path(value) == expected


def test_implied_roles() -> None:
    assert implied_roles({Role.LEADER}) == {Role.LEADER, Role.PARTICIPANT}
    assert implied_roles({Role.ADMIN}) == {Role.ADMIN, Role.EVENT_MANAGER}
    assert implied_roles(set()) == frozenset()


def test_principal_roles() -> None:
    event = uuid.uuid4()

    def principal(*grants: Grant) -> Principal:
        return Principal(uuid.uuid4(), "m@x.org", "M", uuid.uuid4(), "pathcreators:email", grants)

    plain = principal()
    assert plain.roles == {Role.PARTICIPANT}
    assert not plain.has_role(Role.EVENT_MANAGER)
    scoped = principal(Grant(Role.EVENT_MANAGER, event))
    assert not scoped.has_role(Role.EVENT_MANAGER)  # only for one event
    admin = principal(Grant(Role.ADMIN, None))
    assert admin.has_role(Role.LEADER)  # admins pass every check
