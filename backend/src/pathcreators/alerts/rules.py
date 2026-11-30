"""When an alert's condition holds (E12.S3, OPS-04, NFR-04). Pure functions over facts that
``evaluate.py`` reads; no I/O here, so every rule is unit-tested on its own.

=========================  ===================================================================
Kind                       Holds when
=========================  ===================================================================
``provisioning_failed``    the console overview gives the team ``provisioning_failed``
                           (``console_overview/attention.py``: the environment or a part of it
                           gave up after its retries)
``repo_failed``            the overview gives the team ``repo_problem``
``quota_80``               the overview gives the team ``budget_high`` (80 % of its closest AI
                           limit: budget, spend cap, tokens or requests), or its design usage
                           is at 80 % or more
``quota_100``              that usage's status is ``reached`` (AI paused for the team)
``upstream_near_limit``    an enabled upstream's traffic in the last minute is at
                           ``alerts_upstream_near_percent`` (80) of a per-minute limit it
                           declares (``limits.requests_per_minute``,
                           ``limits.tokens_per_minute``)
``upstream_unhealthy``     the gateway's circuit breaker counts ``alerts_upstream_failures``
                           (3) or more failures in a row for it; and once more, subject
                           ``*`` (``AI_OUTAGE_SUBJECT``), while that holds for **every**
                           enabled upstream: a total AI outage, the only one that also
                           reaches the open events' managers and chat (``delivery.py``)
``gateway_errors``         in the last ``alerts_error_window_seconds`` (5 min), at least
                           ``alerts_error_min_requests`` (20) of the event's AI requests came
                           back and ``alerts_error_percent`` (10 %) or more failed (5xx,
                           upstream error, dropped or cut stream; "capacity busy" too while
                           no upstream is healthy)
``token_many_networks``    one builder token was used from ``alerts_token_networks`` (4) or
                           more networks (IPv4 /24s, IPv6 /64s; an IPv4 and an IPv6 network
                           seen in the same minute count as one: ``count_networks``) within
                           ``alerts_token_network_window_minutes`` (10)
``token_burst``            one builder token sent ``alerts_token_burst_requests`` (900) or more
                           requests within ``alerts_token_burst_window_seconds`` (300): more
                           than the team's limits let one person's Claude Code get served
                           (``settings.BURST_RATIONALE``)
``database_near_limit``    a team's database is at ``alerts_database_percent`` (90) of its
                           size limit (it turns read-only at 100 %)
``teams_disk_high``        the team databases together are at ``alerts_teams_disk_percent``
                           (80) of ``teams_database_server_disk_mb`` (off while unset)
=========================  ===================================================================

The team rules **reuse** the overview's own rules rather than restating them, so the console's
"needs attention" and the alerts can never disagree.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pathcreators.alerts.models import AI_OUTAGE_SUBJECT, AlertKind, SuppressedReason
from pathcreators.alerts.settings import AlertSettings
from pathcreators.console_overview.attention import Attention
from pathcreators.console_overview.schemas import OverviewAIUsageOut, TeamOverviewOut

GATEWAY_SUBJECT = "gateway"
ERROR_OUTCOMES = frozenset(
    {"upstream_error", "upstream_dropped", "truncated", "no_upstream", "internal_error"}
)
"""Usage-record outcomes that mean the gateway (or its upstream) failed the builder. Access
refusals (``denied:*``, ``refused:*``) and a builder pressing Esc are not errors."""
OUTAGE_OUTCOMES = frozenset({"capacity_busy"})
"""Outcomes that are errors only while **no upstream is healthy**: "capacity busy" (a 429)
is normal back-pressure while some upstream serves, but with every one down it is a total
AI outage, and the event's failing-requests alert must fire (E15.S1 rehearsal)."""


def no_upstream_healthy(upstreams: list[UpstreamFacts], settings: AlertSettings) -> bool:
    """Every enabled upstream (if any) is over the circuit-breaker failure threshold."""
    return all(u.failures >= settings.alerts_upstream_failures for u in upstreams)


def outage_condition(upstreams: list[UpstreamFacts], settings: AlertSettings) -> Condition | None:
    """A total AI outage: there are upstreams, and none of them is healthy. One upstream down
    while another serves is the platform team's business (its own ``upstream_unhealthy``);
    with none left, every builder at every open event is failing, so this one alert also
    goes to those events' managers and chat channels."""
    if not upstreams or not no_upstream_healthy(upstreams, settings):
        return None
    return Condition(
        AlertKind.UPSTREAM_UNHEALTHY, AI_OUTAGE_SUBJECT, None, {"upstreams": len(upstreams)}
    )


def is_total_outage(kind: str, subject: str) -> bool:
    return kind == AlertKind.UPSTREAM_UNHEALTHY.value and subject == AI_OUTAGE_SUBJECT


PER_MINUTE_LIMITS = ("requests_per_minute", "tokens_per_minute")
SUPERSEDES = {AlertKind.QUOTA_100: AlertKind.QUOTA_80}
"""Firing together about the same subject, the key is sent and the value is not."""
URGENCY: tuple[AlertKind, ...] = (
    AlertKind.PROVISIONING_FAILED,
    AlertKind.REPO_FAILED,
    AlertKind.QUOTA_100,
    AlertKind.GATEWAY_ERRORS,
    AlertKind.UPSTREAM_UNHEALTHY,
    AlertKind.TEAMS_DISK_HIGH,
    AlertKind.TOKEN_MANY_NETWORKS,
    AlertKind.TOKEN_BURST,
    AlertKind.DATABASE_NEAR_LIMIT,
    AlertKind.QUOTA_80,
    AlertKind.UPSTREAM_NEAR_LIMIT,
)
"""The order crossings are decided in, most urgent first: when the hourly limit is close, the
more urgent alerts get the remaining sends (and 100 % always comes before 80 %)."""
RANK = {k: i for i, k in enumerate(URGENCY)}
PLATFORM_KINDS = frozenset(
    {AlertKind.UPSTREAM_NEAR_LIMIT, AlertKind.UPSTREAM_UNHEALTHY, AlertKind.TEAMS_DISK_HIGH}
)
"""Alerts about the shared platform, not one event: sent once, to the platform's managers."""


@dataclass(frozen=True)
class Condition:
    """An alert condition that holds now."""

    kind: AlertKind
    subject: str
    team_id: uuid.UUID | None = None
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        return (self.kind.value, self.subject)


# --- teams ---------------------------------------------------------------------------------


def _quota(
    team: TeamOverviewOut, service: str, usage: OverviewAIUsageOut, high: bool
) -> list[Condition]:
    details = {
        "service": service,
        "percent": usage.percent_used,
        "limiting": usage.limiting,
        "used_usd": usage.used_usd,
        "budget_usd": usage.budget_usd,
    }
    subject = f"{team.team_id}:{service}"
    found = []
    if high:
        found.append(Condition(AlertKind.QUOTA_80, subject, team.team_id, details))
    if usage.status == "reached":
        found.append(Condition(AlertKind.QUOTA_100, subject, team.team_id, details))
    return found


def team_conditions(
    team: TeamOverviewOut, settings: AlertSettings | None = None
) -> list[Condition]:
    found: list[Condition] = []
    database = database_condition(team, settings or AlertSettings())
    if database is not None:
        found.append(database)
    subject = str(team.team_id)
    if Attention.PROVISIONING_FAILED in team.attention:
        failed = [p.part for p in team.provisioning.parts if p.state.value == "failed"]
        state = team.provisioning.state
        found.append(
            Condition(
                AlertKind.PROVISIONING_FAILED,
                subject,
                team.team_id,
                {"parts": failed, "state": state.value if state is not None else None},
            )
        )
    if Attention.REPO_PROBLEM in team.attention:
        found.append(Condition(AlertKind.REPO_FAILED, subject, team.team_id, {}))
    found += _quota(team, "ai", team.ai, Attention.BUDGET_HIGH in team.attention)
    if team.design is not None and team.design.status != "not_set_up":
        found += _quota(
            team, "design", team.design, team.design.status in ("near_limit", "reached")
        )
    return found


def database_condition(team: TeamOverviewOut, settings: AlertSettings) -> Condition | None:
    """The team's database at ``alerts_database_percent`` (90) of its size limit or more: the
    managers hear before it turns read-only at 100 % (R-04)."""
    db = getattr(team, "database", None)
    if db is None or db.bytes is None or db.limit_mb <= 0:
        return None
    percent = db.bytes * 100 / (db.limit_mb * 1024 * 1024)
    if percent < settings.alerts_database_percent:
        return None
    return Condition(
        AlertKind.DATABASE_NEAR_LIMIT,
        f"{team.team_id}:database",
        team.team_id,
        {
            "percent": min(999, int(percent)),
            "used_mb": round(db.bytes / (1024 * 1024)),
            "limit_mb": db.limit_mb,
        },
    )


TEAMS_DISK_SUBJECT = "teams-db"


def teams_disk_condition(
    used_bytes: int, disk_mb: int | None, settings: AlertSettings
) -> Condition | None:
    """The team databases together at ``alerts_teams_disk_percent`` (80) of the teams
    server's disk (R-04). Off while the disk size isn't configured."""
    if not disk_mb:
        return None
    percent = used_bytes * 100 / (disk_mb * 1024 * 1024)
    if percent < settings.alerts_teams_disk_percent:
        return None
    return Condition(
        AlertKind.TEAMS_DISK_HIGH,
        TEAMS_DISK_SUBJECT,
        None,
        {
            "percent": min(999, int(percent)),
            "used_mb": round(used_bytes / (1024 * 1024)),
            "disk_mb": disk_mb,
        },
    )


# --- upstreams and the gateway -------------------------------------------------------------


@dataclass(frozen=True)
class UpstreamFacts:
    name: str
    limits: dict[str, int]
    requests_last_minute: int = 0
    tokens_last_minute: int = 0
    failures: int = 0
    """Failures in a row, from the gateway's circuit breaker (0 = closed, or unknown)."""
    last_error: str = ""


def upstream_conditions(u: UpstreamFacts, settings: AlertSettings) -> list[Condition]:
    found: list[Condition] = []
    used = {
        "requests_per_minute": u.requests_last_minute,
        "tokens_per_minute": u.tokens_last_minute,
    }
    worst: tuple[float, str] | None = None
    for name in PER_MINUTE_LIMITS:
        limit = int(u.limits.get(name) or 0)
        if limit <= 0:
            continue
        share = used[name] * 100 / limit
        if worst is None or share > worst[0]:
            worst = (share, name)
    if worst is not None and worst[0] >= settings.alerts_upstream_near_percent:
        share, name = worst
        found.append(
            Condition(
                AlertKind.UPSTREAM_NEAR_LIMIT,
                u.name,
                None,
                {
                    "percent": min(999, int(share)),
                    "limit": name,
                    "used": used[name],
                    "limit_value": int(u.limits[name]),
                },
            )
        )
    if u.failures >= settings.alerts_upstream_failures:
        found.append(
            Condition(
                AlertKind.UPSTREAM_UNHEALTHY,
                u.name,
                None,
                {"failures": u.failures, "last_error": u.last_error[:120]},
            )
        )
    return found


@dataclass(frozen=True)
class EventTraffic:
    requests: int = 0
    errors: int = 0


def gateway_condition(traffic: EventTraffic, settings: AlertSettings) -> Condition | None:
    if traffic.requests < settings.alerts_error_min_requests or traffic.requests == 0:
        return None
    percent = traffic.errors * 100 / traffic.requests
    if percent < settings.alerts_error_percent:
        return None
    return Condition(
        AlertKind.GATEWAY_ERRORS,
        GATEWAY_SUBJECT,
        None,
        {
            "requests": traffic.requests,
            "errors": traffic.errors,
            "percent": int(percent),
            "window_minutes": max(1, settings.alerts_error_window_seconds // 60),
        },
    )


# --- builder tokens ------------------------------------------------------------------------


@dataclass(frozen=True)
class TokenFacts:
    token_id: uuid.UUID
    team_id: uuid.UUID
    user_id: uuid.UUID
    networks: int = 0
    """Distinct networks in the network window."""
    network_requests: int = 0
    """Requests seen across those networks."""
    burst_requests: int = 0
    """Requests in the burst window."""


def token_conditions(t: TokenFacts, settings: AlertSettings) -> list[Condition]:
    found: list[Condition] = []
    base = {"builder_user_id": str(t.user_id)}
    if t.networks >= settings.alerts_token_networks:
        found.append(
            Condition(
                AlertKind.TOKEN_MANY_NETWORKS,
                str(t.token_id),
                t.team_id,
                base
                | {
                    "networks": t.networks,
                    "requests": t.network_requests,
                    "window_minutes": settings.alerts_token_network_window_minutes,
                },
            )
        )
    if t.burst_requests >= settings.alerts_token_burst_requests:
        found.append(
            Condition(
                AlertKind.TOKEN_BURST,
                str(t.token_id),
                t.team_id,
                base
                | {
                    "requests": t.burst_requests,
                    "window_seconds": settings.alerts_token_burst_window_seconds,
                },
            )
        )
    return found


def count_networks(seen: list[tuple[str, int, datetime]]) -> int:
    """Distinct networks among ``(network_ref, family, minute)`` sightings, counting an IPv4
    and an IPv6 network seen in the same minute as one (a dual-stack computer switches
    between them). Each network pairs with at most one of the other family (a maximum
    bipartite matching), so three dual-stack computers at once still count as three."""
    v4 = sorted({ref for ref, family, _ in seen if family == 4})
    v6 = sorted({ref for ref, family, _ in seen if family == 6})
    minutes: dict[str, set[datetime]] = {}
    for ref, _, minute in seen:
        minutes.setdefault(ref, set()).add(minute)
    pairs = {a: [b for b in v6 if minutes[a] & minutes[b]] for a in v4}
    matched: dict[str, str] = {}  # v6 -> v4

    def augment(a: str, visited: set[str]) -> bool:
        for b in pairs[a]:
            if b in visited:
                continue
            visited.add(b)
            if b not in matched or augment(matched[b], visited):
                matched[b] = a
                return True
        return False

    matching = sum(1 for a in v4 if augment(a, set()))
    return len(v4) + len(v6) - matching


# --- sending, rate-limited -----------------------------------------------------------------


def suppression(
    *,
    kind: AlertKind,
    subject: str,
    last_notified_at: datetime | None,
    now: datetime,
    settings: AlertSettings,
    sent_this_hour: int,
    firing_now: set[tuple[str, str]],
) -> SuppressedReason | None:
    """Why a crossing should *not* be sent, or None to send it.

    * ``superseded``: a more urgent alert about the same subject fires too (100 % and 80 %
      together: only 100 % is sent);
    * ``cooldown``: this alert was sent less than ``alerts_refire_cooldown_minutes`` ago
      (it recovered and crossed again: flapping);
    * ``event_limit``: the event already had ``alerts_event_hourly_limit`` sends in the last
      hour.

    A held-back alert is asked again on every run while it fires, and sent once this says so.
    """
    for winner, loser in SUPERSEDES.items():
        if kind == loser and (winner.value, subject) in firing_now:
            return SuppressedReason.SUPERSEDED
    cooldown = timedelta(minutes=settings.alerts_refire_cooldown_minutes)
    if last_notified_at is not None and now - last_notified_at < cooldown:
        return SuppressedReason.COOLDOWN
    if sent_this_hour >= settings.alerts_event_hourly_limit:
        return SuppressedReason.EVENT_LIMIT
    return None
