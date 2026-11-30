"""The password policy, Argon2id hashing and the invite-link rules that need no database (X-8)."""

from __future__ import annotations

import pytest

from pathcreators.security.invites import service as invites
from pathcreators.security.invites.models import InviteRole
from pathcreators.security.passwords import hashing, policy

GOOD = "lamp river orange kite"


# --- the policy (NIST SP 800-63B: length and a block list, no composition rules) ---------------


def test_a_few_words_are_fine() -> None:
    assert policy.check(GOOD, email="maya@example.org") is None
    assert policy.check("x" * 11 + "y", email=None) is None  # 12 characters, nothing else asked


@pytest.mark.parametrize(
    ("password", "words"),
    [
        ("short pass", "at least 12"),
        ("eleven char", "at least 12"),
        ("a" * 129, "128 characters or fewer"),
        ("maya.cohen@example.org", "email address"),
        ("MAYA.COHEN@EXAMPLE.ORG", "email address"),
        ("maya.cohen.x", None),
        ("Password1234", "too easy"),
        ("passwordpassword", "too easy"),
        ("PathCreators123", "too easy"),
        ("zzzzzzzzzzzzzz", "too easy"),
    ],
)
def test_the_policy_says_why(password: str, words: str | None) -> None:
    problem = policy.check(password, email="maya.cohen@example.org")
    if words is None:
        assert problem is None
    else:
        assert problem is not None
        assert words in problem


def test_the_local_part_of_the_address_is_refused_too() -> None:
    assert policy.check("maya.cohen.studio", email="maya.cohen.studio@example.org") is not None


def test_no_composition_rules() -> None:
    """Lower-case words with spaces are fine: no digit, capital or symbol is asked for."""
    assert policy.check("correct horse battery", email=None) is None


def test_length_is_counted_after_nfkc() -> None:
    # Eleven full-width letters plus a space normalise to twelve ordinary characters.
    full_width = "".join(chr(0xFF41 + i) for i in range(11)) + " "
    assert len(policy.normalise(full_width)) == 12
    assert policy.check(full_width, email=None) is None
    assert policy.normalise("\ufb01") == "fi"  # the "fi" ligature


def test_the_common_list_is_small_and_long_entries_only() -> None:
    common = policy.common_passwords()
    assert 20 < len(common) < 500
    assert all(len(entry) >= policy.MIN_LENGTH for entry in common)


def test_the_summary_explains_the_rules_plainly() -> None:
    assert "12 characters" in policy.POLICY_SUMMARY
    assert "email" in policy.POLICY_SUMMARY


# --- Argon2id --------------------------------------------------------------------------------


def test_hashes_are_argon2id_with_our_parameters() -> None:
    stored = hashing.hash_password_sync(GOOD)
    assert stored.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert GOOD not in stored
    assert hashing.verify_sync(stored, GOOD)
    assert not hashing.verify_sync(stored, GOOD + "!")
    assert not hashing.verify_sync("not a hash", GOOD)
    assert hashing.hash_password_sync(GOOD) != stored  # salted


def test_the_same_password_typed_differently_matches() -> None:
    stored = hashing.hash_password_sync("\ufb01ve little words")
    assert hashing.verify_sync(stored, "five little words")


def test_weaker_parameters_are_rehashed_at_the_next_sign_in() -> None:
    from argon2 import PasswordHasher

    weak = PasswordHasher(time_cost=1, memory_cost=8 * 1024, parallelism=1).hash(GOOD)
    assert hashing.verify_sync(weak, GOOD)
    assert hashing.needs_rehash(weak)
    assert not hashing.needs_rehash(hashing.hash_password_sync(GOOD))


async def test_no_account_still_does_the_argon2_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """Timing parity: an unknown address is checked against the dummy hash."""
    seen: list[str] = []
    real = hashing.verify_sync

    def spy(stored: str, password: str) -> bool:
        seen.append(stored)
        return real(stored, password)

    monkeypatch.setattr(hashing, "verify_sync", spy)
    assert await hashing.verify_password(None, GOOD) is False
    assert seen == [hashing.dummy_hash()]
    assert seen[0].startswith("$argon2id$v=19$m=19456,t=2,p=1$")


async def test_hashing_runs_off_the_event_loop() -> None:
    stored = await hashing.hash_password(GOOD)
    assert await hashing.verify_password(stored, GOOD)
    assert not await hashing.verify_password(stored, "something else entirely")


# --- invite links: shape rules ---------------------------------------------------------------


def test_admin_can_never_be_granted_by_a_link() -> None:
    assert "admin" not in {r.value for r in InviteRole}
    with pytest.raises(invites.InviteFieldError, match="Admin can't be given"):
        invites.check_setup_request("admin", email=None, days=7, count=1)
    with pytest.raises(invites.InviteFieldError, match="participant or event manager"):
        invites.check_setup_request("leader", email=None, days=7, count=1)


@pytest.mark.parametrize(
    ("days", "count", "email", "field"),
    [
        (0, 1, None, "days"),
        (31, 1, None, "days"),
        (7, 0, None, "count"),
        (7, 51, None, "count"),
        (7, 2, "maya@example.org", "count"),
        (7, 1, "not an address", "email"),
    ],
)
def test_setup_request_limits(days: int, count: int, email: str | None, field: str) -> None:
    with pytest.raises(invites.InviteFieldError) as caught:
        invites.check_setup_request("participant", email=email, days=days, count=count)
    assert caught.value.field == field


def test_a_request_is_cleaned() -> None:
    role, email = invites.check_setup_request(
        "event-manager", email="  Sam@Example.org ", days=30, count=1
    )
    assert role is InviteRole.EVENT_MANAGER
    assert email == "sam@example.org"


def test_the_token_rides_in_the_fragment() -> None:
    url = invites.invite_url("https://pc.example.org/", "abc_DEF-123")
    assert url == "https://pc.example.org/invite#token=abc_DEF-123"


def test_tokens_are_stored_as_a_keyed_hash() -> None:
    a = invites.token_hash(b"k" * 32, "tok")
    assert len(a) == 32
    assert a != invites.token_hash(b"j" * 32, "tok")  # needs the secret
    assert b"tok" not in a
