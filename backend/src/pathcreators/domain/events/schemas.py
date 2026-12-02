"""Request and response bodies for /api/events."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from pathcreators.domain.events.capacity import (
    CapacityCheck,
    CapacityEstimate,
    CheckStatus,
    EstimateStatus,
    Measure,
    Service,
)
from pathcreators.domain.events.counts import EventCounts
from pathcreators.domain.events.models import NAME_MAX_LENGTH, TIMEZONE_MAX_LENGTH, Event
from pathcreators.domain.events.service import EventStatus, locked_fields, status_of
from pathcreators.domain.events.settings import EventSettings
from pathcreators.domain.events.validation import EventDraft, api_field
from pathcreators.domain.events.window import REASON_MAX_LENGTH, latest_close
from pathcreators.integrations.miro.settings import MiroSettings
from pathcreators.settings import get_settings
from pathcreators.spend.schemas import EventSpendSummaryOut

MiroMode = Literal["board_per_team", "frame_per_team"]
MIRO_MODE_HELP = (
    "How teams brainstorm in Miro (ADR-007): `board_per_team` (each team gets its own board, "
    "the default) or `frame_per_team` (one shared board with a frame per team: weaker "
    "isolation, every team can see and edit every other team's frame). `frame_per_team` needs "
    "the server to allow it (PATHCREATORS_MIRO_MODE_ALLOWED=board_or_frame) and an admin, "
    "and can't change once AI access opens. Applies to boards made after a change"
)
FRAME_ALLOWED_HELP = (
    "This server allows the one-shared-board fallback (admins only). Every team can see and "
    "edit every other team's frame"
)


def frame_mode_allowed() -> bool:
    return get_settings(MiroSettings).frame_mode_allowed


class QuotasIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_tokens: int = Field(description="AI tokens per team for the whole event")
    ai_requests: int = Field(description="AI requests per team for the whole event")
    design_requests: int = Field(description="Design gateway (Mobbin) calls per team")


class QuotasPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_tokens: int | None = None
    ai_requests: int | None = None
    design_requests: int | None = None


class EventIn(BaseModel):
    """A new event. Times need a time zone (ISO 8601 with an offset, e.g. ``…T18:00:00Z``)."""

    model_config = ConfigDict(extra="forbid")

    # Lengths are checked again, with friendlier words, by the validation rules.
    name: str = Field(max_length=NAME_MAX_LENGTH * 2)
    timezone: str | None = Field(
        default=None,
        max_length=TIMEZONE_MAX_LENGTH,
        description="IANA zone the event happens in; defaults to the platform's default zone",
        examples=["Asia/Beirut"],
    )
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    build_starts_at: AwareDatetime
    window_opens_at: AwareDatetime = Field(description="When AI and design access opens")
    window_closes_at: AwareDatetime = Field(description="When AI and design access closes")
    max_teams: int
    max_team_size: int
    default_quotas: QuotasIn
    spend_cap_usd: int = Field(description="Hard spend cap per team, whole US dollars")
    auto_approve_teams: bool = Field(
        default=False,
        description="Approve teams as they register, up to max_teams (D-11). Off: an event "
        "manager approves each team",
    )
    miro_mode: MiroMode = Field(default="board_per_team", description=MIRO_MODE_HELP)

    def draft(self) -> EventDraft:
        return EventDraft(
            name=self.name,
            timezone=self.timezone or get_settings(EventSettings).events_default_timezone,
            starts_at=self.starts_at,
            ends_at=self.ends_at,
            build_starts_at=self.build_starts_at,
            window_opens_at=self.window_opens_at,
            window_closes_at=self.window_closes_at,
            max_teams=self.max_teams,
            max_team_size=self.max_team_size,
            quota_ai_tokens=self.default_quotas.ai_tokens,
            quota_ai_requests=self.default_quotas.ai_requests,
            quota_design_requests=self.default_quotas.design_requests,
            spend_cap_usd=self.spend_cap_usd,
            auto_approve_teams=self.auto_approve_teams,
            miro_mode=self.miro_mode,
        )


class EventPatch(BaseModel):
    """Only the fields to change. Once AI access opens, only the name, team limits, spend cap,
    auto-approval and the Miro mode can change (409 ``event_locked`` otherwise)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=NAME_MAX_LENGTH * 2)
    timezone: str | None = Field(default=None, max_length=TIMEZONE_MAX_LENGTH)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    build_starts_at: AwareDatetime | None = None
    window_opens_at: AwareDatetime | None = None
    window_closes_at: AwareDatetime | None = None
    max_teams: int | None = None
    max_team_size: int | None = None
    default_quotas: QuotasPatch | None = None
    spend_cap_usd: int | None = None
    auto_approve_teams: bool | None = None
    miro_mode: MiroMode | None = None

    def changes(self) -> dict[str, Any]:
        """Draft field names to new values, for fields that were sent (null means unchanged)."""
        out: dict[str, Any] = {
            name: getattr(self, name)
            for name in self.model_fields_set
            if name != "default_quotas" and getattr(self, name) is not None
        }
        if self.default_quotas is not None:
            for key, value in self.default_quotas.model_dump(exclude_none=True).items():
                out[f"quota_{key}"] = value
        return out


class QuotasOut(BaseModel):
    ai_tokens: int
    ai_requests: int
    design_requests: int


CHECK_LABELS: dict[tuple[Service, Measure], str] = {
    (Service.AI, Measure.TOKENS_PER_HOUR): "AI tokens per hour",
    (Service.AI, Measure.REQUESTS_PER_HOUR): "AI requests per hour",
    (Service.AI, Measure.CONCURRENT_BUILDERS): "Builders using AI at the same time",
    (Service.DESIGN, Measure.REQUESTS_PER_HOUR): "Design searches per hour (Mobbin)",
}


class CapacityCheckOut(BaseModel):
    service: Service
    measure: Measure
    label: str = Field(description="What is compared, in plain words")
    expected: int = Field(
        description="Expected load if every team is full and uses its quota, at peak, "
        "including overlapping events"
    )
    available: int | None = Field(description="Upstream capacity; null when it isn't set")
    percent: int | None = Field(
        description="Expected load as a % of capacity; null when capacity is unset or 0"
    )
    status: CheckStatus

    @classmethod
    def of(cls, check: CapacityCheck) -> CapacityCheckOut:
        return cls(
            service=check.service,
            measure=check.measure,
            label=CHECK_LABELS[(check.service, check.measure)],
            expected=check.expected,
            available=check.available,
            percent=check.percent,
            status=check.status,
        )


class CapacityOut(BaseModel):
    """EVT-02: expected load against upstream capacity. A warning never blocks saving."""

    status: EstimateStatus = Field(
        description="`warning`: some load is over capacity (or capacity is 0); "
        "`unknown`: some capacity isn't set"
    )
    source: str = Field(description="Where the capacity numbers come from")
    peak_factor: float = Field(description="How much busier the busiest hour is assumed to be")
    overlapping_events: int = Field(
        description="Other events whose AI access overlaps; their load is included"
    )
    checks: list[CapacityCheckOut]

    @classmethod
    def of(cls, estimate: CapacityEstimate) -> CapacityOut:
        return cls(
            status=estimate.status,
            source=estimate.source,
            peak_factor=estimate.peak_factor,
            overlapping_events=estimate.overlapping_events,
            checks=[CapacityCheckOut.of(c) for c in estimate.checks],
        )


class TeamCountsOut(BaseModel):
    """Teams registered for the event, per status."""

    pending: int
    approved: int
    rejected: int
    withdrawn: int


class AttentionCountsOut(BaseModel):
    """What needs a manager now: the "Needs you" chips on the events list and event page."""

    pending_approvals: int = Field(description="Teams waiting for a manager's decision")
    open_help_requests: int = Field(
        description="Help requests not resolved yet (open plus in progress)"
    )
    unassigned_help_requests: int = Field(description="Of those, the ones nobody picked up yet")
    total: int = Field(description="pending_approvals + open_help_requests")


class EventCountsOut(BaseModel):
    """Team and people counts for the event's managers (X-10). Participants never see these."""

    teams: TeamCountsOut
    members: int = Field(description="People on a pending or approved team")
    builders: int = Field(description="Of those, the ones who build with Claude Code")
    attention: AttentionCountsOut

    @classmethod
    def of(cls, counts: EventCounts) -> EventCountsOut:
        pending = counts.teams.get("pending", 0)
        return cls(
            teams=TeamCountsOut(
                pending=pending,
                approved=counts.teams.get("approved", 0),
                rejected=counts.teams.get("rejected", 0),
                withdrawn=counts.teams.get("withdrawn", 0),
            ),
            members=counts.members,
            builders=counts.builders,
            attention=AttentionCountsOut(
                pending_approvals=pending,
                open_help_requests=counts.help_open + counts.help_in_progress,
                unassigned_help_requests=counts.help_open,
                total=pending + counts.help_open + counts.help_in_progress,
            ),
        )


class EventOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str = Field(
        description="The event in team web addresses (<team>.<slug>.apps.<zone>); read-only"
    )
    timezone: str
    starts_at: datetime
    ends_at: datetime
    build_starts_at: datetime
    window_opens_at: datetime
    window_closes_at: datetime
    window_closed_early_at: datetime | None = Field(
        description="When a manager closed AI access early; null if it wasn't, or was "
        "extended since (EVT-03)"
    )
    window_latest_close: datetime = Field(
        description="The latest AI access can be extended to (the event's end plus how long "
        "builders' sign-ins last after it)"
    )
    max_teams: int
    max_team_size: int
    default_quotas: QuotasOut
    spend_cap_usd: int
    auto_approve_teams: bool = Field(
        description="Teams are approved as they register, up to max_teams (D-11)"
    )
    miro_mode: MiroMode = Field(description=MIRO_MODE_HELP)
    miro_frame_mode_allowed: bool = Field(description=FRAME_ALLOWED_HELP)
    status: EventStatus
    locked_fields: list[str] = Field(
        description="Fields that can't change any more because AI access has opened"
    )
    capacity: CapacityOut
    spend: EventSpendSummaryOut = Field(
        description="COST-01: a team's fixed costs for the AI access window (estimates) and "
        "the AI budget the spend cap leaves"
    )
    counts: EventCountsOut = Field(
        description="Teams per status, people taking part and what needs a manager now (X-10)"
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(
        cls,
        event: Event,
        *,
        now: datetime,
        capacity: CapacityEstimate,
        spend: EventSpendSummaryOut,
        counts: EventCounts,
    ) -> EventOut:
        return cls(
            id=event.id,
            name=event.name,
            slug=event.slug,
            timezone=event.timezone,
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            build_starts_at=event.build_starts_at,
            window_opens_at=event.window_opens_at,
            window_closes_at=event.window_closes_at,
            window_closed_early_at=event.window_closed_early_at,
            window_latest_close=latest_close(event),
            max_teams=event.max_teams,
            max_team_size=event.max_team_size,
            default_quotas=QuotasOut(
                ai_tokens=event.quota_ai_tokens,
                ai_requests=event.quota_ai_requests,
                design_requests=event.quota_design_requests,
            ),
            spend_cap_usd=event.spend_cap_usd,
            auto_approve_teams=event.auto_approve_teams,
            miro_mode="frame_per_team" if event.miro_mode == "frame_per_team" else "board_per_team",
            miro_frame_mode_allowed=frame_mode_allowed(),
            status=status_of(event, now),
            locked_fields=[api_field(f) for f in locked_fields(event, now)],
            capacity=CapacityOut.of(capacity),
            spend=spend,
            counts=EventCountsOut.of(counts),
            created_at=event.created_at,
            updated_at=event.updated_at,
        )


class EventDefaultsOut(BaseModel):
    """What a new event starts with."""

    timezone: str = Field(description="IANA zone new events start with")
    miro_frame_mode_allowed: bool = Field(default=False, description=FRAME_ALLOWED_HELP)


class WindowCloseIn(BaseModel):
    """Close AI access now (EVT-03)."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(
        default=None,
        max_length=REASON_MAX_LENGTH * 2,
        description="Optional; kept in the event's audit log",
    )


class WindowExtendIn(BaseModel):
    """Move the close later (EVT-03); also reopens AI access after an early close."""

    model_config = ConfigDict(extra="forbid")

    closes_at: AwareDatetime = Field(
        description="The new closing time, later than now and than the current close, and no "
        "later than window_latest_close"
    )
    reason: str | None = Field(
        default=None,
        max_length=REASON_MAX_LENGTH * 2,
        description="Optional; kept in the event's audit log",
    )
