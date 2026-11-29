"""E12.S2 rules that need no database: quota inputs (the gateway's shared quota change), the
actor filter, the audit scope."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from pathcreators.console_actions.audit_view import parse_actor, scope_of
from pathcreators.console_actions.errors import ConsoleActionError
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import Grant
from pathcreators.gateway.quota.service import QuotaChange, QuotaChangeError, quota_changes
from pathcreators.security.auth.roles import Principal


def principal(*grants: Grant) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        email="sam@example.org",
        display_name="Sam",
        session_id=uuid.uuid4(),
        issuer="pathcreators:email",
        grants=grants,
    )


def test_quota_budget_is_stored_in_micro_dollars_rounded() -> None:
    changes = quota_changes(QuotaChange(budget_usd=Decimal("12.3456785"), burst=5))
    assert changes == {"budget_micros": 12_345_679, "burst": 5}


def test_quota_problems_are_reported_per_field() -> None:
    with pytest.raises(QuotaChangeError) as caught:
        quota_changes(QuotaChange(budget_usd=Decimal("1e9"), max_concurrent=0, request_limit=-1))
    assert caught.value.status == 422
    assert caught.value.fields == {
        "budget_usd": "Keep the budget under $100,000.",
        "max_concurrent": "Requests at once must be at least 1.",
        "request_limit": "The request limit can't be negative.",
    }
    with pytest.raises(QuotaChangeError) as nothing:
        quota_changes(QuotaChange(reason="nothing else"))
    assert nothing.value.code == "nothing_to_change"


def test_actor_filter_is_a_user_id_or_a_system_name() -> None:
    user = uuid.uuid4()
    assert parse_actor(f"user:{user}").user_id == user
    assert parse_actor("system:admin-command").name == "admin-command"
    for bad in ("user:nope", "system:Not Valid", "robot:x", ""):
        with pytest.raises(ConsoleActionError):
            parse_actor(bad)


def test_audit_scope_follows_the_grants() -> None:
    event, other = uuid.uuid4(), uuid.uuid4()
    admin = scope_of(principal(Grant(Role.ADMIN, None)))
    assert admin.admin
    assert admin.allows_event(other)
    every = scope_of(principal(Grant(Role.EVENT_MANAGER, None)))
    assert not every.admin
    assert every.events is None
    some = scope_of(principal(Grant(Role.EVENT_MANAGER, event)))
    assert some.events == frozenset({event})
    assert some.allows_event(event)
    assert not some.allows_event(other)
    with pytest.raises(ConsoleActionError) as refused:
        scope_of(principal())
    assert refused.value.status == 403
