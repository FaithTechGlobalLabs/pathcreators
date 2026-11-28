"""Write to and read from the audit log.

Other features only call ``record`` (and, for read screens, ``list_entries``)::

    from pathcreators.domain import audit

    await audit.record(
        db,
        actor=audit.Actor.user(principal.user_id),
        action="team.approved",
        target_type="team",
        target_id=team.id,
        event_id=team.event_id,
        team_id=team.id,
        details={"previous_status": "pending"},
    )
    await db.commit()  # the entry commits (or rolls back) with the change it describes

``record`` never commits and never flushes on its own, so an entry is written exactly when the
change it describes is. Details hold IDs and values only: keys that name a secret (``password``,
``token``, ``api_key``, ``email``...) are replaced with ``[removed]`` and email addresses inside
any text become ``[email removed]``. That is a safety net, not a licence: pass IDs, not people.
"""

from __future__ import annotations

import itertools
import json
import re
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.audit.models import (
    ACTION_MAX_LENGTH,
    ACTOR_NAME_MAX_LENGTH,
    TARGET_ID_MAX_LENGTH,
    TARGET_TYPE_MAX_LENGTH,
    AuditEvent,
)

log = structlog.get_logger(__name__)

REMOVED = "[removed]"
EMAIL_REMOVED = "[email removed]"
MAX_TEXT_LENGTH = 500
MAX_DETAILS_BYTES = 16_000
MAX_DEPTH = 6

_ACTION = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_NAME = re.compile(r"^[a-z][a-z0-9_\-:]*$")
# A key names something secret if any of its words is one of these (``ai_tokens`` is fine,
# ``access_token`` and ``token_hash`` are not).
_SECRET_WORDS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "credential",
        "credentials",
        "cookie",
        "authorization",
        "email",
        "apikey",
        "dsn",
    }
)
_SECRET_PAIRS = frozenset({("api", "key"), ("private", "key"), ("access", "key")})
_EMAIL = re.compile(r"[^\s@<>()\[\]\"',;:]+@[^\s@<>()\[\]\"',;:]+\.[A-Za-z]{2,}")


@dataclass(frozen=True)
class Actor:
    """Who did it: a signed-in user, or a named part of the system."""

    type: Literal["user", "system"]
    user_id: uuid.UUID | None = None
    name: str | None = None

    @classmethod
    def user(cls, user_id: uuid.UUID) -> Actor:
        return cls(type="user", user_id=user_id)

    @classmethod
    def system(cls, name: str) -> Actor:
        """``name`` says which part acted, e.g. ``cli`` or ``reconciler``."""
        if not _NAME.match(name) or len(name) > ACTOR_NAME_MAX_LENGTH:
            raise ValueError(f"audit system actor name {name!r} must be short and lower-case")
        return cls(type="system", name=name)


def _is_secret_key(key: str) -> bool:
    words = [w for w in re.split(r"[^a-z0-9]+", key.lower()) if w]
    if any(w in _SECRET_WORDS for w in words):
        return True
    return any(pair in _SECRET_PAIRS for pair in itertools.pairwise(words))


def _clean_text(value: str) -> str:
    cleaned = _EMAIL.sub(EMAIL_REMOVED, value)
    if len(cleaned) > MAX_TEXT_LENGTH:
        cleaned = cleaned[:MAX_TEXT_LENGTH] + "…"
    return cleaned


def _clean(value: Any, removed: list[str], path: str, depth: int) -> Any:
    if depth > MAX_DEPTH:
        removed.append(f"{path} (too deep)")
        return REMOVED
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else str(value)
    if isinstance(value, str):
        cleaned = _clean_text(value)
        if cleaned != value and EMAIL_REMOVED in cleaned:
            removed.append(f"{path} (email)")
        return cleaned
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return _clean(value.value, removed, path, depth + 1)
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = str(raw_key)
            child = f"{path}.{key}" if path else key
            if _is_secret_key(key):
                removed.append(child)
                out[key] = REMOVED
            else:
                out[key] = _clean(item, removed, child, depth + 1)
        return out
    if isinstance(value, list | tuple | set | frozenset):
        return [_clean(item, removed, f"{path}[]", depth + 1) for item in value]
    # Anything else becomes text, so the log never holds an object we can't read back.
    return _clean_text(str(value))


def clean_details(details: Mapping[str, Any] | None) -> dict[str, Any]:
    """JSON-safe details with secrets and email addresses removed (see module docstring)."""
    removed: list[str] = []
    cleaned: dict[str, Any] = _clean(dict(details or {}), removed, "", 0)
    if removed:
        # Key paths only, never the values.
        log.warning("audit.details_removed", fields=sorted(set(removed)))
    if len(json.dumps(cleaned, ensure_ascii=False).encode()) > MAX_DETAILS_BYTES:
        log.warning("audit.details_truncated", keys=sorted(cleaned)[:20])
        return {"truncated": True, "keys": sorted(cleaned)[:50]}
    return cleaned


def _check(name: str, value: str, pattern: re.Pattern[str], max_length: int) -> None:
    if not pattern.match(value) or len(value) > max_length:
        raise ValueError(f"audit {name} {value!r} is not valid")


async def record(
    db: AsyncSession,
    *,
    actor: Actor,
    action: str,
    target_type: str,
    target_id: uuid.UUID | str | None = None,
    event_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    details: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """Add an audit entry to ``db``'s transaction. Does not commit (see module docstring).

    ``action`` is dotted and past tense (``event.created``); ``target_type`` is a short
    lower-case noun (``event``, ``user``, ``team``). Raises ``ValueError`` for a malformed
    action, target type or actor: those are programming errors, caught by tests.
    """
    _check("action", action, _ACTION, ACTION_MAX_LENGTH)
    _check("target type", target_type, _NAME, TARGET_TYPE_MAX_LENGTH)
    target = None if target_id is None else str(target_id)
    if target is not None and len(target) > TARGET_ID_MAX_LENGTH:
        raise ValueError("audit target id is too long; pass an id, not a description")
    if actor.type == "user" and actor.user_id is None:
        raise ValueError("a user actor needs a user id")
    entry = AuditEvent(
        actor_type=actor.type,
        actor_user_id=actor.user_id,
        actor_name=actor.name,
        action=action,
        target_type=target_type,
        target_id=target,
        event_id=event_id,
        team_id=team_id,
        details=clean_details(details),
    )
    db.add(entry)
    return entry


async def list_entries(
    db: AsyncSession,
    *,
    within_events: Collection[uuid.UUID] | None = None,
    event_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    before: int | None = None,
    limit: int = 50,
) -> list[AuditEvent]:
    """Entries newest first.

    ``within_events`` limits the result to those events (an event manager's scope); ``None``
    means no limit (admins). The other arguments are filters. Pass the smallest ``seq`` of a
    page as ``before`` to get the next page.
    """
    query = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(limit)
    if within_events is not None:
        query = query.where(AuditEvent.event_id.in_(list(within_events)))
    if event_id is not None:
        query = query.where(AuditEvent.event_id == event_id)
    if team_id is not None:
        query = query.where(AuditEvent.team_id == team_id)
    if action is not None:
        query = query.where(AuditEvent.action == action)
    if target_type is not None:
        query = query.where(AuditEvent.target_type == target_type)
    if target_id is not None:
        query = query.where(AuditEvent.target_id == target_id)
    if before is not None:
        query = query.where(AuditEvent.seq < before)
    return list((await db.execute(query)).scalars().all())
