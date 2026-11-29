"""The rules an event's dates, window and limits must follow (EVT-01).

``validate`` returns every problem at once, keyed by the API field it is about, in words an
event manager can act on (voice guide §4: what is wrong, and how to fix it). The web app shows
each message next to its field.

The times must be in this order::

    starts_at  <=  build_starts_at  <  ends_at          (building happens during the event)
    window_opens_at  <=  build_starts_at                (AI is ready when building starts)
    build_starts_at  <  window_closes_at  <=  ends_at   (AI stays on while building, then stops)
    window_closes_at - window_opens_at  >=  1 hour

AI access may open up to 7 days before the event starts, so builders can set up and test
Creator ahead of the night. A *new or moved* opening time must be in the future; a time that
is not being changed is not re-checked against the clock, so the window-extend path (E06.S4)
can reuse ``validate`` for an event whose window is already open.

The database repeats the ordering rules as check constraints (``models.py``), except
``window_closes_at <= ends_at``, which only this code enforces.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from pathcreators.domain.events.models import NAME_MAX_LENGTH
from pathcreators.domain.events.settings import is_timezone

MAX_TEAMS = 1_000
MAX_TEAM_SIZE = 20
MAX_AI_TOKENS_PER_TEAM = 10_000_000_000
MAX_AI_REQUESTS_PER_TEAM = 10_000_000
MAX_DESIGN_REQUESTS_PER_TEAM = 1_000_000
MAX_SPEND_CAP_USD = 100_000
MAX_EVENT_LENGTH = timedelta(days=31)
MAX_EARLY_ACCESS = timedelta(days=7)
MIN_WINDOW = timedelta(hours=1)
MIRO_MODES = ("board_per_team", "frame_per_team")


@dataclass(frozen=True)
class EventDraft:
    """Every field of an event, before it is saved."""

    name: str
    timezone: str
    starts_at: datetime
    ends_at: datetime
    build_starts_at: datetime
    window_opens_at: datetime
    window_closes_at: datetime
    max_teams: int
    max_team_size: int
    quota_ai_tokens: int
    quota_ai_requests: int
    quota_design_requests: int
    spend_cap_usd: int
    auto_approve_teams: bool = False
    """Approve teams as they register, up to ``max_teams`` (D-11, E05.S4). No rules to check."""
    miro_mode: str = "board_per_team"
    """``board_per_team`` or ``frame_per_team`` (ADR-007, E08.S1)."""


# API field names (``default_quotas.ai_tokens``) for the draft's flat attributes.
API_FIELD = {
    "quota_ai_tokens": "default_quotas.ai_tokens",
    "quota_ai_requests": "default_quotas.ai_requests",
    "quota_design_requests": "default_quotas.design_requests",
}


def api_field(name: str) -> str:
    return API_FIELD.get(name, name)


def clean_name(raw: str) -> str:
    """Turn tabs, newlines and other control characters into spaces, then collapse spaces."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in raw).split())


def _whole_number(
    problems: dict[str, str], field: str, value: int, low: int, high: int, what: str
) -> None:
    if value < low or value > high:
        problems[api_field(field)] = f"{what} has to be between {low:,} and {high:,}."


def validate(
    draft: EventDraft, now: datetime, *, previous: EventDraft | None = None
) -> dict[str, str]:
    """Problems with ``draft`` as ``{api_field: message}``; empty when it is fine.

    ``previous`` is the saved event when this is a change (``None`` for a new event). Only a
    ``window_opens_at`` that is new or different must be in the future.
    """
    problems: dict[str, str] = {}

    name = clean_name(draft.name)
    if not name:
        problems["name"] = "Add a name for the event, like “Build Night Beirut”."
    elif len(name) > NAME_MAX_LENGTH:
        problems["name"] = f"Use {NAME_MAX_LENGTH} characters or fewer for the name."

    if not is_timezone(draft.timezone):
        problems["timezone"] = "Pick the event's time zone from the list, like Asia/Beirut."

    if draft.ends_at <= draft.starts_at:
        problems["ends_at"] = "The event has to end after it starts."
    elif draft.ends_at - draft.starts_at > MAX_EVENT_LENGTH:
        problems["ends_at"] = "An event can last up to 31 days. Check the end date."

    if not draft.starts_at <= draft.build_starts_at < draft.ends_at:
        problems["build_starts_at"] = (
            "Building has to start during the event: at or after its start, and before its end."
        )

    opening_moved = previous is None or previous.window_opens_at != draft.window_opens_at
    if opening_moved and draft.window_opens_at <= now:
        problems["window_opens_at"] = "AI access has to open in the future."
    elif draft.window_opens_at > draft.build_starts_at:
        problems["window_opens_at"] = (
            "AI access has to open by the time building starts, so teams can use Claude."
        )
    elif draft.window_opens_at < draft.starts_at - MAX_EARLY_ACCESS:
        problems["window_opens_at"] = "AI access can open at most 7 days before the event starts."

    if draft.window_closes_at <= draft.window_opens_at:
        problems["window_closes_at"] = "AI access has to close after it opens."
    elif draft.window_closes_at - draft.window_opens_at < MIN_WINDOW:
        problems["window_closes_at"] = "AI access has to stay open for at least 1 hour."
    elif draft.window_closes_at <= draft.build_starts_at:
        problems["window_closes_at"] = "AI access has to stay open after building starts."
    elif draft.window_closes_at > draft.ends_at:
        # TODO(E06.S4): extending AI access past the event's end is allowed only through the
        # window extend/close path. Give that path its own flag here; never loosen this rule
        # for ordinary edits (PATCH /api/events/{id}).
        problems["window_closes_at"] = "AI access has to close by the time the event ends."

    _whole_number(problems, "max_teams", draft.max_teams, 1, MAX_TEAMS, "The number of teams")
    _whole_number(problems, "max_team_size", draft.max_team_size, 1, MAX_TEAM_SIZE, "The team size")
    _whole_number(
        problems,
        "quota_ai_tokens",
        draft.quota_ai_tokens,
        0,
        MAX_AI_TOKENS_PER_TEAM,
        "AI tokens per team",
    )
    _whole_number(
        problems,
        "quota_ai_requests",
        draft.quota_ai_requests,
        0,
        MAX_AI_REQUESTS_PER_TEAM,
        "AI requests per team",
    )
    _whole_number(
        problems,
        "quota_design_requests",
        draft.quota_design_requests,
        0,
        MAX_DESIGN_REQUESTS_PER_TEAM,
        "Design searches per team",
    )
    _whole_number(
        problems,
        "spend_cap_usd",
        draft.spend_cap_usd,
        1,
        MAX_SPEND_CAP_USD,
        "The spend cap per team, in US dollars,",
    )
    if draft.miro_mode not in MIRO_MODES:
        problems["miro_mode"] = "Pick how teams brainstorm: a board per team, or one shared board."

    return problems
