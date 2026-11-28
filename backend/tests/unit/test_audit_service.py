"""The audit service: what ``record`` accepts and what it strips (E04.S2.T2)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from pathcreators.domain import audit
from pathcreators.domain.audit.models import AuditEvent
from pathcreators.domain.audit.service import EMAIL_REMOVED, REMOVED, clean_details


class FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, obj: Any) -> None:
        self.added.append(obj)


async def _record(**kwargs: Any) -> AuditEvent:
    db = FakeSession()
    entry = await audit.record(db, **kwargs)  # type: ignore[arg-type]
    assert db.added == [entry]
    return entry


async def test_record_adds_one_entry_without_committing() -> None:
    user, event = uuid.uuid4(), uuid.uuid4()
    entry = await _record(
        actor=audit.Actor.user(user),
        action="event.updated",
        target_type="event",
        target_id=event,
        event_id=event,
        details={"changed": {"max_teams": {"from": 10, "to": 200}}},
    )
    assert entry.actor_type == "user"
    assert entry.actor_user_id == user
    assert entry.target_id == str(event)
    assert entry.details == {"changed": {"max_teams": {"from": 10, "to": 200}}}


async def test_system_actors_are_named() -> None:
    entry = await _record(
        actor=audit.Actor.system("reconciler"), action="team.provisioned", target_type="team"
    )
    assert (entry.actor_type, entry.actor_name, entry.actor_user_id) == (
        "system",
        "reconciler",
        None,
    )
    with pytest.raises(ValueError, match="lower-case"):
        audit.Actor.system("Bad Name")


@pytest.mark.parametrize("action", ["created", "Event.Created", "event.", "event created", ""])
async def test_malformed_actions_are_refused(action: str) -> None:
    with pytest.raises(ValueError, match="action"):
        await _record(actor=audit.Actor.system("cli"), action=action, target_type="event")


async def test_long_target_ids_are_refused() -> None:
    with pytest.raises(ValueError, match="target id"):
        await _record(
            actor=audit.Actor.system("cli"),
            action="event.created",
            target_type="event",
            target_id="x" * 65,
        )


def test_secret_keys_and_emails_are_removed() -> None:
    cleaned = clean_details(
        {
            "password": "hunter2",
            "access_token": "abc",
            "token_hash": "def",
            "github-api-key": "ghp",
            "Email": "maya@example.org",
            "note": "invited maya.cohen+build@example.org and dan@x.io",
            "nested": [{"session_cookie": "c", "ok": 1}],
            "ai_tokens_per_team": 2_000_000,
            "default_quotas.ai_tokens": 5,
        }
    )
    assert cleaned["password"] == REMOVED
    assert cleaned["access_token"] == REMOVED
    assert cleaned["token_hash"] == REMOVED
    assert cleaned["github-api-key"] == REMOVED
    assert cleaned["Email"] == REMOVED
    assert cleaned["note"] == f"invited {EMAIL_REMOVED} and {EMAIL_REMOVED}"
    assert cleaned["nested"] == [{"session_cookie": REMOVED, "ok": 1}]
    # Quota names that merely contain "token" are kept.
    assert cleaned["ai_tokens_per_team"] == 2_000_000
    assert cleaned["default_quotas.ai_tokens"] == 5


def test_values_become_json() -> None:
    event = uuid.uuid4()
    at = datetime(2030, 1, 1, tzinfo=UTC)
    cleaned = clean_details({"event": event, "at": at, "cap": Decimal("1.50"), "x": (1, 2)})
    assert cleaned == {"event": str(event), "at": at.isoformat(), "cap": "1.50", "x": [1, 2]}


def test_long_text_and_huge_details_are_cut() -> None:
    assert len(clean_details({"note": "a" * 2_000})["note"]) == 501
    huge = clean_details({f"k{i}": "v" * 400 for i in range(100)})
    assert huge["truncated"] is True
