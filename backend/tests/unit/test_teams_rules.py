"""Team rules that need no database: names, tokens, roles from membership, the emails."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import MemberRole, Membership
from pathcreators.domain.teams.notify import TEMPLATES, join_url, send_invite, send_withdrawn
from pathcreators.domain.teams.roles import membership_roles, roles_of
from pathcreators.domain.teams.service import (
    TeamError,
    check_team_name,
    clean_team_name,
    new_invite_token,
    registration_open,
    token_hash,
)
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.email import EmailService, InMemoryTransport
from pathcreators.security.auth import roles as auth_roles


def _event(**kw: object) -> Event:
    starts = datetime(2030, 3, 10, 16, 0, tzinfo=UTC)
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "name": "Build Night Beirut",
        "timezone": "Asia/Beirut",
        "starts_at": starts,
        "ends_at": starts + timedelta(hours=6),
        "max_team_size": 6,
        **kw,
    }
    return Event(**values)


def test_team_names_are_cleaned_and_checked() -> None:
    assert clean_team_name("  Lamp\tlight\n team ") == "Lamp light team"
    assert check_team_name(" Lamplight ") == "Lamplight"
    with pytest.raises(TeamError) as blank:
        check_team_name(" \t\n")
    assert blank.value.code == "invalid_team_name"
    with pytest.raises(TeamError, match="80 characters"):
        check_team_name("x" * 81)


def test_tokens_are_random_and_hashed_with_a_purpose() -> None:
    a, b = new_invite_token(), new_invite_token()
    assert a != b
    assert len(a) >= 43  # 256 bits, URL-safe
    assert token_hash(a) == token_hash(a)
    assert token_hash(a) != token_hash(b)
    assert len(token_hash(a)) == 32
    import hashlib

    assert token_hash(a) != hashlib.sha256(a.encode()).digest(), "purpose-separated"


def test_registration_closes_when_the_event_starts() -> None:
    event = _event()
    assert registration_open(event, event.starts_at - timedelta(seconds=1))
    assert not registration_open(event, event.starts_at)


def test_join_links_keep_the_token_in_the_fragment() -> None:
    assert join_url("http://127.0.0.1:5173/", "abc") == "http://127.0.0.1:5173/join#token=abc"


@pytest.mark.parametrize(
    ("role", "builder", "status", "expected"),
    [
        (MemberRole.MEMBER, False, "pending", {Role.PARTICIPANT}),
        (MemberRole.MEMBER, True, "pending", {Role.PARTICIPANT}),
        (MemberRole.LEADER, True, "pending", {Role.PARTICIPANT, Role.LEADER}),
        (MemberRole.MEMBER, False, "approved", {Role.PARTICIPANT}),
        (MemberRole.MEMBER, True, "approved", {Role.PARTICIPANT, Role.BUILDER}),
        (MemberRole.LEADER, False, "approved", {Role.PARTICIPANT, Role.LEADER}),
        (MemberRole.LEADER, True, "approved", {Role.PARTICIPANT, Role.LEADER, Role.BUILDER}),
    ],
)
def test_roles_from_membership(
    role: MemberRole, builder: bool, status: str, expected: set[Role]
) -> None:
    """``builder`` (what the gateways check) only once the team is approved."""
    membership = Membership(role=role.value, is_builder=builder)
    assert roles_of(membership, status) == expected
    assert roles_of(None, "approved") == set()


def test_the_role_source_is_registered_once() -> None:
    import pathcreators.api.teams  # noqa: F401  (the app imports it at start-up)

    registered = [s for s in auth_roles._sources if s is membership_roles]
    assert len(registered) == 1


async def test_invite_email_names_only_the_event() -> None:
    transport = InMemoryTransport()
    event = _event(name="Build Night Beirut")
    await send_invite(
        EmailService(transport),
        to="maya@example.org",
        event=event,
        link="http://127.0.0.1:5173/join#token=secret-token",
        expires_at=event.starts_at,
    )
    (mail,) = transport.outbox
    assert mail.subject == "You're invited to join a team for Build Night Beirut"
    assert "http://127.0.0.1:5173/join#token=secret-token" in mail.text
    assert mail.html is not None
    assert "join#token=secret-token" in mail.html
    # Event time, in the event's own zone.
    assert "Sunday 10 March 2030, 18:00 (Asia/Beirut)" in mail.text
    assert "maya@example.org" not in mail.text


async def test_html_email_escapes_what_people_typed() -> None:
    rendered = TEMPLATES.render(
        "team_withdrawn",
        event_name="Night <b>",
        team_name="<script>alert(1)</script>",
        link="http://127.0.0.1:5173/teams",
    )
    assert rendered.html is not None
    assert "<script>" not in rendered.html
    assert "&lt;script&gt;" in rendered.html


async def test_withdrawal_emails_are_best_effort() -> None:
    class Flaky(InMemoryTransport):
        async def send(self, message: object) -> None:
            from pathcreators.integrations.email import EmailDeliveryError, EmailMessage

            assert isinstance(message, EmailMessage)
            if message.to.startswith("bad"):
                raise EmailDeliveryError("SMTP delivery failed: TimeoutError")
            self.outbox.append(message)

    transport = Flaky()
    sent = await send_withdrawn(
        EmailService(transport),
        to=["bad@example.org", "maya@example.org"],
        event=_event(),
        team_name="Lamplight",
        public_base_url="http://127.0.0.1:5173",
    )
    assert sent == 1
    assert [m.to for m in transport.outbox] == ["maya@example.org"]
    assert "Lamplight" in transport.outbox[0].text
    assert "http://127.0.0.1:5173/teams" in transport.outbox[0].text
