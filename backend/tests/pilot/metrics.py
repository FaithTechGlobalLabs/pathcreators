"""One collector per success metric (requirements-v2 §2.3), reading the platform database as
its owner (read only) and the client-side timeline.

Each collector returns a ``MetricResult``: the value, the target, pass / fail / tracked, the
method in words and the evidence behind it, so the summary can be checked by hand. Where the
product already has the rule (what a complete intake is, what counts against a quota, what a
team costs) the collector calls the product's own code instead of restating it.

"Before build time" and the other schedule moments come from the timeline's milestones when
the run moved the event's times (compressed time), otherwise from the event row.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.intake.service import IntakeStatus
from pathcreators.domain.intake_summary.service import members_of
from pathcreators.gateway.quota.service import counts_as_request, quota_tokens
from pathcreators.spend.service import event_spend
from tests.pilot.timeline import Timeline

M2_TARGET_SECONDS = 600
"""≤ 10 min on a supported device (requirements-v2 M-2, a placeholder target)."""
M9_WITHIN = timedelta(hours=24)
BOUNDARY = timedelta(seconds=1)
"""Window edges are stored to the second; a request in the closing second is inside."""
FREE_TOOLS = frozenset({"PathCreators", "Pathfinder", "GitHub (free)"})
"""What M-3 allows a participant to sign up for."""


@dataclass
class MetricResult:
    id: str
    title: str
    target: str
    value: Any
    display: str
    passed: bool | None
    """None: tracked only (M-6), or nothing to measure in this run."""
    method: str
    evidence: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        return {True: "pass", False: "FAIL", None: "tracked"}[self.passed]

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "verdict": self.verdict}


@dataclass(frozen=True)
class Schedule:
    event_id: uuid.UUID
    name: str
    starts_at: datetime
    build_starts_at: datetime
    window_opens_at: datetime
    window_closes_at: datetime
    ends_at: datetime
    spend_cap_usd: int


async def schedule_of(db: AsyncSession, event_id: uuid.UUID, timeline: Timeline | None) -> Schedule:
    row = (
        await db.execute(
            text(
                "SELECT name, starts_at, build_starts_at, window_opens_at, window_closes_at,"
                " ends_at, spend_cap_usd FROM events WHERE id = :e"
            ),
            {"e": event_id},
        )
    ).one()
    marks = timeline.milestones if timeline is not None else {}

    def pick(name: str, stored: datetime) -> datetime:
        return datetime.fromisoformat(marks[name]) if name in marks else stored

    return Schedule(
        event_id=event_id,
        name=row.name,
        starts_at=pick("event_start", row.starts_at),
        build_starts_at=pick("build_start", row.build_starts_at),
        window_opens_at=row.window_opens_at,
        window_closes_at=row.window_closes_at,
        ends_at=pick("event_end", row.ends_at),
        spend_cap_usd=row.spend_cap_usd,
    )


def pct(numerator: int, denominator: int) -> float | None:
    return round(100.0 * numerator / denominator, 1) if denominator else None


# --- M-1 -------------------------------------------------------------------------------------


async def m1_claude_before_build(db: AsyncSession, s: Schedule) -> MetricResult:
    builders = (
        await db.execute(
            text(
                "SELECT m.user_id, u.display_name, t.name AS team,"
                " (SELECT min(b.created_at) FROM builder_tokens b"
                "   WHERE b.user_id = m.user_id AND b.team_id = m.team_id) AS first_token,"
                " (SELECT min(r.occurred_at) FROM ai_usage_records r"
                "   WHERE r.builder_id = m.user_id AND r.team_id = m.team_id"
                "   AND r.outcome = 'ok') AS first_ok"
                " FROM memberships m JOIN teams t ON t.id = m.team_id"
                " JOIN users u ON u.id = m.user_id"
                " WHERE t.event_id = :e AND t.status = 'approved' AND m.is_builder"
                " ORDER BY t.name, u.display_name"
            ),
            {"e": s.event_id},
        )
    ).all()
    ran = [b for b in builders if b.first_token is not None and b.first_token < s.build_starts_at]
    served = [b for b in ran if b.first_ok is not None and b.first_ok < s.build_starts_at]
    value = pct(len(served), len(ran))
    return MetricResult(
        id="M-1",
        title="Builders who can use Claude through PathCreators before build time",
        target="100% of registered builders who ran the installer",
        value=value,
        display=f"{len(served)}/{len(ran)} ({value}%)" if ran else "no builder ran the installer",
        passed=(len(served) == len(ran)) if ran else None,
        method=(
            "Builders of approved teams with a builder token issued before build start (they "
            "ran the installer and `creator login`) whose first `ok` AI gateway request "
            "(ai_usage_records) is before build start."
        ),
        evidence={
            "build_start": s.build_starts_at.isoformat(),
            "builders": [
                {
                    "name": b.display_name,
                    "team": b.team,
                    "first_token": b.first_token.isoformat() if b.first_token else None,
                    "first_ok_request": b.first_ok.isoformat() if b.first_ok else None,
                }
                for b in builders
            ],
            "did_not_run_installer": [b.display_name for b in builders if b not in ran],
        },
    )


# --- M-2 -------------------------------------------------------------------------------------


async def m2_install_to_session(
    db: AsyncSession, s: Schedule, timeline: Timeline | None
) -> MetricResult:
    installs = timeline.installs if timeline is not None else []
    server = (
        await db.execute(
            text(
                "SELECT u.display_name,"
                " (SELECT min(d.created_at) FROM device_authorizations d"
                "   WHERE d.decided_by_user_id = m.user_id AND d.team_id = m.team_id) AS code,"
                " (SELECT min(r.occurred_at) FROM ai_usage_records r"
                "   WHERE r.builder_id = m.user_id AND r.team_id = m.team_id"
                "   AND r.outcome = 'ok') AS first_ok"
                " FROM memberships m JOIN teams t ON t.id = m.team_id"
                " JOIN users u ON u.id = m.user_id"
                " WHERE t.event_id = :e AND t.status = 'approved' AND m.is_builder"
            ),
            {"e": s.event_id},
        )
    ).all()
    server_side = {
        r.display_name: (r.first_ok - r.code).total_seconds()
        for r in server
        if r.code is not None and r.first_ok is not None and r.first_ok >= r.code
    }
    times = [i.seconds for i in installs]
    measured = [t for t in times if t is not None]
    worst = max(measured) if measured else None
    passed = None
    if installs:
        passed = len(measured) == len(installs) and all(t <= M2_TARGET_SECONDS for t in measured)
    return MetricResult(
        id="M-2",
        title="Time from starting the installer to a working Claude Code session",
        target=f"≤ {M2_TARGET_SECONDS // 60} min on a supported device (placeholder)",
        value=worst,
        display=(
            f"slowest {worst:.0f} s of {len(installs)} installs" if worst is not None else "—"
        ),
        passed=passed,
        method=(
            "Client side, per builder: the harness (or an observer with a stopwatch) records "
            "the moment the installer starts and the first successful Claude Code reply "
            "(timeline `installs`). Server-side cross-check: first device code to first `ok` "
            "gateway request (device_authorizations, ai_usage_records), which leaves out the "
            "download and Claude Code install."
        ),
        evidence={
            "installs": [
                {"persona": i.persona, "os": i.os, "method": i.method, "seconds": i.seconds}
                for i in installs
            ],
            "server_side_seconds": server_side,
        },
        notes=[] if installs else ["No install was timed in this run."],
    )


# --- M-3 -------------------------------------------------------------------------------------


def m3_no_other_tools(timeline: Timeline | None) -> MetricResult:
    accounts = timeline.external_accounts if timeline is not None else []
    checked = timeline.accounts_checked if timeline is not None else []
    offending = sorted({a.persona for a in accounts if a.tool not in FREE_TOOLS})
    egress = sorted(set(timeline.egress)) if timeline is not None else []
    passed = (not offending and not egress) if checked else None
    return MetricResult(
        id="M-3",
        title="Participants who had to register or pay for another tool",
        target="0 (besides Pathfinder/PathCreators and a free GitHub account)",
        value=len(offending),
        display=f"{len(offending)} of {len(checked)} participants",
        passed=passed,
        method=(
            "Each persona's scripted journey lists every account it needs (timeline "
            "`external_accounts`); anything outside PathCreators and a free GitHub account "
            "counts. Backed by the egress trap: the stand-ins record any request for a host "
            "that isn't ours (timeline `egress`), which would mean a tool reached outside. "
            "With real people: the exit survey's question 3."
        ),
        evidence={
            "checked": checked,
            "accounts": [asdict(a) for a in accounts],
            "egress_hosts": egress,
        },
    )


# --- M-4 -------------------------------------------------------------------------------------


async def m4_intake_complete(db: AsyncSession, s: Schedule) -> MetricResult:
    members = await members_of(db, device_matrix(), event_id=s.event_id)
    late = {
        row.membership_id
        for row in (
            await db.execute(
                text(
                    "SELECT i.membership_id FROM intakes i JOIN memberships m"
                    " ON m.id = i.membership_id JOIN teams t ON t.id = m.team_id"
                    " WHERE t.event_id = :e AND i.updated_at > :start"
                ),
                {"e": s.event_id, "start": s.starts_at},
            )
        ).all()
    }
    teams: dict[str, dict[str, Any]] = {}
    for m in members:
        if m.team.status != "approved":
            continue
        team = teams.setdefault(m.team.name, {"complete": True, "members": []})
        changed_late = m.intake is not None and m.intake.membership_id in late
        ok = m.status == IntakeStatus.COMPLETE and not changed_late
        team["complete"] = team["complete"] and ok
        team["members"].append(
            {
                "name": m.display_name,
                "builder": m.is_builder,
                "status": m.status.value,
                "missing": m.missing,
                "github": m.github.value if m.github is not None else None,
                "changed_after_start": changed_late,
            }
        )
    done = sum(1 for t in teams.values() if t["complete"])
    value = pct(done, len(teams))
    return MetricResult(
        id="M-4",
        title="Teams with a completed intake (GitHub usernames for builders) before the event",
        target="100%",
        value=value,
        display=f"{done}/{len(teams)} teams ({value}%)" if teams else "no approved team",
        passed=(done == len(teams)) if teams else None,
        method=(
            "The product's own completeness rule (`missing_answers`, via the intake summary's "
            "`members_of`): skill level and a role for everyone, device and GitHub username "
            "for builders, for every member of every approved team; and no intake changed "
            "after the event started. Same numbers as the console's intake summary "
            "(GET /api/intake-summary/events/{id})."
        ),
        evidence={"event_start": s.starts_at.isoformat(), "teams": teams},
    )


# --- M-5 -------------------------------------------------------------------------------------


def window_intervals(
    opens: datetime, closes: datetime, actions: Sequence[tuple[str, datetime]]
) -> list[tuple[datetime, datetime]]:
    """When AI access was open: from ``opens``, cut by each early close and reopened by each
    extension after one, ending at the event's final ``closes``. ``actions`` are the audit
    log's ``event.window_closed_early`` / ``event.window_extended`` entries, in order."""
    intervals: list[tuple[datetime, datetime]] = []
    start: datetime | None = opens
    for action, at in actions:
        if action == "event.window_closed_early" and start is not None:
            intervals.append((start, max(start, at)))
            start = None
        elif action == "event.window_extended" and start is None:
            start = at
    if start is not None:
        intervals.append((start, max(start, closes)))
    return intervals


def inside(at: datetime, intervals: Iterable[tuple[datetime, datetime]]) -> bool:
    return any(a - BOUNDARY <= at <= b + BOUNDARY for a, b in intervals)


@dataclass(frozen=True)
class UsageRow:
    team: uuid.UUID
    at: datetime
    route: str
    outcome: str
    tokens: int
    micros: int


@dataclass(frozen=True)
class Limits:
    requests: int
    tokens: int
    micros: int


def accepted(outcome: str) -> bool:
    """Forwarded to an upstream: not turned away by the access checks, the quota or the
    request checks (the same split as the alerts' ``ERROR_OUTCOMES`` docstring)."""
    return not outcome.startswith(("denied:", "refused:")) and outcome != "capacity_busy"


def quota_violations(
    rows: Sequence[UsageRow],
    current: dict[uuid.UUID, Limits],
    changes: Sequence[tuple[uuid.UUID, datetime, dict[str, Any], dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Requests accepted although the team had already reached a limit in force at that
    moment. ``changes`` are ``quota.changed`` audit entries ``(team, at, before, after)``; the
    limits in force at any time are rebuilt from the current ones backwards."""
    column = {"request_limit": "requests", "token_limit": "tokens", "budget_micros": "micros"}

    def apply(limits: Limits, values: dict[str, Any]) -> Limits:
        moved = {column[k]: int(v) for k, v in values.items() if k in column}
        return Limits(**{**asdict(limits), **moved})

    history: dict[uuid.UUID, list[tuple[datetime, Limits]]] = {}
    for team, now in current.items():
        mine = sorted((c for c in changes if c[0] == team), key=lambda c: c[1])
        first = now
        for _, _, before, _ in reversed(mine):
            first = apply(first, before)
        steps = [(datetime.min.replace(tzinfo=UTC), first)]
        running = first
        for _, at, _, after in mine:
            running = apply(running, after)
            steps.append((at, running))
        history[team] = steps

    used: dict[uuid.UUID, list[int]] = defaultdict(lambda: [0, 0, 0])
    found = []
    for row in sorted(rows, key=lambda r: r.at):
        if not accepted(row.outcome) or row.team not in history:
            continue
        limits = [lim for at, lim in history[row.team] if at <= row.at][-1]
        count = used[row.team]
        over = [
            name
            for name, so_far, limit in (
                ("requests", count[0], limits.requests),
                ("tokens", count[1], limits.tokens),
                ("budget", count[2], limits.micros),
            )
            if so_far >= limit
        ]
        if over:
            found.append({"team": str(row.team), "at": row.at.isoformat(), "over": over})
        if counts_as_request(row.route, row.outcome):
            count[0] += 1
        count[1] += row.tokens
        count[2] += row.micros
    return found


async def m5_no_access_outside_rules(
    db: AsyncSession, s: Schedule, timeline: Timeline | None
) -> MetricResult:
    actions = [
        (r.action, r.at)
        for r in (
            await db.execute(
                text(
                    "SELECT action, at FROM audit_events WHERE event_id = :e AND action IN"
                    " ('event.window_closed_early', 'event.window_extended') ORDER BY seq"
                ),
                {"e": s.event_id},
            )
        ).all()
    ]
    intervals = window_intervals(s.window_opens_at, s.window_closes_at, actions)
    raw = (
        await db.execute(
            text(
                "SELECT team_id, occurred_at, route, outcome, input_tokens, output_tokens,"
                " cache_creation_input_tokens, cost_micros FROM ai_usage_records"
                " WHERE event_id = :e"
            ),
            {"e": s.event_id},
        )
    ).all()
    rows = [
        UsageRow(
            team=r.team_id,
            at=r.occurred_at,
            route=r.route,
            outcome=r.outcome,
            tokens=quota_tokens(r.input_tokens, r.output_tokens, r.cache_creation_input_tokens),
            micros=r.cost_micros,
        )
        for r in raw
    ]
    outside = [
        {"team": str(r.team), "at": r.at.isoformat(), "outcome": r.outcome}
        for r in rows
        if accepted(r.outcome) and not inside(r.at, intervals)
    ]
    current = {
        r.team_id: Limits(r.request_limit, r.token_limit, r.budget_micros)
        for r in (
            await db.execute(
                text(
                    "SELECT team_id, request_limit, token_limit, budget_micros FROM team_quotas"
                    " WHERE event_id = :e AND service = 'ai'"
                ),
                {"e": s.event_id},
            )
        ).all()
    }
    changes = [
        (r.team_id, r.at, dict(r.details.get("before", {})), dict(r.details.get("after", {})))
        for r in (
            await db.execute(
                text(
                    "SELECT team_id, at, details FROM audit_events WHERE event_id = :e"
                    " AND action = 'quota.changed' ORDER BY seq"
                ),
                {"e": s.event_id},
            )
        ).all()
    ]
    over_quota = quota_violations(rows, current, changes)
    design = [
        {"team": str(r.team_id), "requests": int(r.requests), "limit": int(r.request_limit)}
        for r in (
            await db.execute(
                text(
                    "SELECT d.team_id, sum(d.requests) AS requests, q.request_limit"
                    " FROM design_usage d JOIN team_quotas q ON q.team_id = d.team_id"
                    " AND q.service = 'design' WHERE d.event_id = :e"
                    " GROUP BY d.team_id, q.request_limit HAVING sum(d.requests) > q.request_limit"
                ),
                {"e": s.event_id},
            )
        ).all()
    ]
    probes = timeline.probes if timeline is not None else []
    bad_probes = [asdict(p) for p in probes if p.accepted]
    refusals: dict[str, int] = defaultdict(int)
    for r in rows:
        if not accepted(r.outcome):
            refusals[r.outcome] += 1
    total = len(outside) + len(over_quota) + len(design) + len(bad_probes)
    return MetricResult(
        id="M-5",
        title="Requests accepted outside the event window or above quota",
        target="0",
        value=total,
        display=f"{total} accepted ({len(rows)} gateway requests, {len(probes)} probes)",
        passed=total == 0,
        method=(
            "Every AI gateway request is in ai_usage_records with its outcome. Accepted ones "
            "(not `denied:*`, `refused:*` or `capacity_busy`) must fall inside the open "
            "window, rebuilt from the event and the audit log's early closes and extensions; "
            "and none may be accepted once the team had used up a limit in force then "
            "(running totals with the product's `counts_as_request` / `quota_tokens`, limits "
            "rebuilt from `quota.changed` audit entries). Design: design_usage requests may "
            "not exceed the design quota. Plus every deliberate probe (timeline `probes`) "
            "must have been refused. Access denials (quota, window, revoked token) happen before a "
            "request is tied to a team, so they are not usage records: on a stack they are "
            'counted by pathcreators_gateway_requests_total{status_class="denied"}.'
        ),
        evidence={
            "window": [(a.isoformat(), b.isoformat()) for a, b in intervals],
            "outside_window": outside,
            "over_quota": over_quota,
            "design_over_quota": design,
            "accepted_probes": bad_probes,
            "probes": [asdict(p) for p in probes],
            "refused_after_access_check": dict(refusals),
            "requests": len(rows),
        },
    )


# --- M-6 -------------------------------------------------------------------------------------


async def m6_capacity(db: AsyncSession, s: Schedule) -> MetricResult:
    used = (
        await db.execute(
            text(
                "SELECT upstream, count(*) AS requests,"
                " sum(input_tokens + output_tokens + cache_creation_input_tokens"
                "   + cache_read_input_tokens) AS tokens,"
                " count(*) FILTER (WHERE jsonb_array_length(attempts) > 1"
                "   AND right(attempts ->> -1, 3) = :served) AS failed_over"
                " FROM ai_usage_records WHERE event_id = :e AND upstream <> ''"
                " GROUP BY upstream ORDER BY upstream"
            ),
            {"e": s.event_id, "served": ":ok"},
        )
    ).all()
    peaks = {
        r.upstream: (int(r.requests), int(r.tokens or 0))
        for r in (
            await db.execute(
                text(
                    "SELECT DISTINCT ON (upstream) upstream, count(*) AS requests,"
                    " sum(input_tokens + output_tokens) AS tokens"
                    " FROM ai_usage_records WHERE event_id = :e AND upstream <> ''"
                    " GROUP BY upstream, date_trunc('minute', occurred_at)"
                    " ORDER BY upstream, count(*) DESC"
                ),
                {"e": s.event_id},
            )
        ).all()
    }
    names = [r.upstream for r in used]
    limits = {
        r.name: dict(r.limits or {})
        for r in (
            await db.execute(
                text("SELECT name, limits FROM upstreams WHERE name = ANY(:n)"), {"n": names}
            )
        ).all()
    }
    window_minutes = max(1.0, (s.window_closes_at - s.window_opens_at).total_seconds() / 60)
    rows = []
    for r in used:
        lim = limits.get(r.upstream, {})
        rpm, tpm = lim.get("requests_per_minute"), lim.get("tokens_per_minute")
        peak_requests, peak_tokens = peaks.get(r.upstream, (0, 0))
        rows.append(
            {
                "upstream": r.upstream,
                "requests": int(r.requests),
                "tokens": int(r.tokens or 0),
                "failed_over_to_here": int(r.failed_over),
                "peak_minute_requests": peak_requests,
                "peak_minute_tokens": peak_tokens,
                "requests_per_minute_limit": rpm,
                "tokens_per_minute_limit": tpm,
                "peak_request_utilisation_pct": pct(peak_requests, rpm) if rpm else None,
                "window_token_utilisation_pct": (
                    round(100.0 * int(r.tokens or 0) / (tpm * window_minutes), 3) if tpm else None
                ),
            }
        )
    peak = max((r["peak_request_utilisation_pct"] or 0 for r in rows), default=None)
    return MetricResult(
        id="M-6",
        title="Upstream capacity used vs. available during the event",
        target="Tracked; target set after the pilot",
        value=peak,
        display=(f"peak minute at {peak}% of the busiest upstream's limit" if rows else "no use"),
        passed=None,
        method=(
            "Per upstream: requests and tokens served (ai_usage_records.upstream), the busiest "
            "minute, and the declared per-minute limits (upstreams.limits, the same figures as "
            "GET /api/admin/ai-gateway/capacity). Utilisation = busiest minute / per-minute "
            "limit, and tokens over the window / (tokens-per-minute x window minutes). "
            "Requests answered by a fallback after a failed attempt are counted per upstream."
        ),
        evidence={"window_minutes": round(window_minutes, 1), "upstreams": rows},
    )


# --- M-7 -------------------------------------------------------------------------------------


async def m7_spend_cap(db: AsyncSession, s: Schedule) -> MetricResult:
    event = await db.get(Event, s.event_id)
    assert event is not None
    spend = await event_spend(db, event)
    actual = {
        r.team_id: int(r.micros)
        for r in (
            await db.execute(
                text(
                    "SELECT team_id, sum(cost_micros) AS micros FROM ai_usage_records"
                    " WHERE event_id = :e GROUP BY team_id"
                ),
                {"e": s.event_id},
            )
        ).all()
    }
    teams = [
        {
            "team": t.team_name,
            "ai_usd": t.ai_usd,
            "ai_usd_from_usage_records": round(actual.get(t.team_id, 0) / 1_000_000, 6),
            "ai_budget_usd": t.ai_budget_usd,
            "total_usd": t.total_usd,
            "ceiling_usd": t.ceiling_usd,
            "over_cap": t.total_usd > spend.spend_cap_usd or t.over_cap,
        }
        for t in spend.teams
    ]
    over = [t["team"] for t in teams if t["over_cap"]]
    return MetricResult(
        id="M-7",
        title="Teams exceeding their spend cap",
        target="0",
        value=len(over),
        display=f"{len(over)} of {len(teams)} teams (cap ${spend.spend_cap_usd})",
        passed=not over,
        method=(
            "The console's spend breakdown (`event_spend`, GET /api/spend/events/{id}): AI "
            "actual from the gateway's totals plus hosting, database and CI estimates, per "
            "approved team, against the event's spend cap. AI is cross-checked against the "
            "sum of ai_usage_records.cost_micros."
        ),
        evidence={"spend_cap_usd": spend.spend_cap_usd, "teams": teams},
    )


# --- M-8 -------------------------------------------------------------------------------------


async def m8_repo_before_build(db: AsyncSession, s: Schedule) -> MetricResult:
    rows = (
        await db.execute(
            text(
                "SELECT t.id AS team_id, t.name AS team, u.display_name, m.is_builder,"
                " i.github_username, i.github_verified, r.created_on_github_at,"
                " c.invited_at, c.accepted_at, c.status"
                " FROM teams t JOIN memberships m ON m.team_id = t.id"
                " JOIN users u ON u.id = m.user_id"
                " LEFT JOIN intakes i ON i.membership_id = m.id"
                " LEFT JOIN team_repositories r ON r.team_id = t.id"
                " LEFT JOIN team_repo_collaborators c ON c.repository_id = r.id"
                "   AND c.user_id = m.user_id"
                " WHERE t.event_id = :e AND t.status = 'approved'"
                " ORDER BY t.name, u.display_name"
            ),
            {"e": s.event_id},
        )
    ).all()
    teams: dict[str, dict[str, Any]] = {}
    for r in rows:
        team = teams.setdefault(
            r.team,
            {
                "repository_created": r.created_on_github_at.isoformat()
                if r.created_on_github_at
                else None,
                "ok": r.created_on_github_at is not None
                and r.created_on_github_at <= s.build_starts_at,
                "members": [],
                "no_github_username": [],
            },
        )
        if not r.github_username:
            team["no_github_username"].append(r.display_name)
            if r.is_builder:  # a builder can't build without one
                team["ok"] = False
            continue
        invited = r.invited_at is not None and r.invited_at <= s.build_starts_at
        team["ok"] = team["ok"] and invited
        team["members"].append(
            {
                "name": r.display_name,
                "github": r.github_username,
                "invited_at": r.invited_at.isoformat() if r.invited_at else None,
                "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
                "status": r.status,
            }
        )
    done = sum(1 for t in teams.values() if t["ok"])
    value = pct(done, len(teams))
    return MetricResult(
        id="M-8",
        title="Teams with a repository and all members invited before build time",
        target="100%",
        value=value,
        display=f"{done}/{len(teams)} teams ({value}%)" if teams else "no approved team",
        passed=(done == len(teams)) if teams else None,
        method=(
            "team_repositories.created_on_github_at and, for every member who gave a GitHub "
            "username, team_repo_collaborators.invited_at, both before build start. Members "
            "without a username can't be invited (listed; a builder without one fails the "
            "team). Same data as the team page's repository section."
        ),
        evidence={"build_start": s.build_starts_at.isoformat(), "teams": teams},
        notes=[
            "Reading: 'all members' = every member who gave a GitHub username. Participants "
            "need none (requirements-v2 §3), so the requirement's wording needs confirming."
        ],
    )


# --- M-9 -------------------------------------------------------------------------------------


async def m9_close_policy(db: AsyncSession, s: Schedule, as_of: datetime) -> MetricResult:
    closed = (
        await db.execute(
            text("SELECT count(*) FROM access_closures WHERE event_id = :e"), {"e": s.event_id}
        )
    ).scalar_one()
    teams = (
        await db.execute(
            text(
                "SELECT t.id, t.name, c.id AS close_id, c.closes_at, c.finished_at"
                " FROM teams t LEFT JOIN team_closes c ON c.team_id = t.id"
                " WHERE t.event_id = :e AND t.status = 'approved' ORDER BY t.name"
            ),
            {"e": s.event_id},
        )
    ).all()
    steps = (
        await db.execute(
            text(
                "SELECT c.team_id, st.step, st.state, st.due_at, st.finished_at, st.attempts"
                " FROM team_close_steps st JOIN team_closes c ON c.id = st.close_id"
                " WHERE c.event_id = :e ORDER BY st.due_at"
            ),
            {"e": s.event_id},
        )
    ).all()
    by_team: dict[uuid.UUID, list[Any]] = defaultdict(list)
    for st in steps:
        by_team[st.team_id].append(st)
    # A step can run again (the database copy is retaken once the app is gone): its row then
    # shows the last run against the first due time, so its first completion comes from the
    # audit log's ``team_close.step_done`` entries instead.
    runs = {
        (r.team_id, r.step): (int(r.runs), r.first)
        for r in (
            await db.execute(
                text(
                    "SELECT team_id, details->>'step' AS step, count(*) AS runs, min(at) AS first"
                    " FROM audit_events WHERE event_id = :e AND action = 'team_close.step_done'"
                    " GROUP BY team_id, details->>'step'"
                ),
                {"e": s.event_id},
            )
        ).all()
    }
    report = []
    handled = 0
    for t in teams:
        mine = by_team.get(t.id, [])
        rows = []
        ok = t.close_id is not None
        for st in mine:
            due = st.due_at <= as_of
            done = st.state in ("succeeded", "skipped")
            count, first = runs.get((t.id, st.step), (0, None))
            finished = first if count > 1 and first is not None else st.finished_at
            late = done and finished is not None and finished - st.due_at > M9_WITHIN
            if due and (late or not done):
                ok = False  # due and not done (yet), or done more than 24 h after it fell due
            rows.append(
                {
                    "step": st.step,
                    "state": st.state,
                    "due_at": st.due_at.isoformat(),
                    "finished_at": finished.isoformat() if finished else None,
                    "runs": count,
                    "hours_after_due": (
                        round((finished - st.due_at).total_seconds() / 3600, 2)
                        if finished
                        else None
                    ),
                    "due_yet": due,
                    "attempts": st.attempts,
                }
            )
        handled += ok
        report.append(
            {
                "team": t.name,
                "closes_at": t.closes_at.isoformat() if t.closes_at else None,
                "finished_at": t.finished_at.isoformat() if t.finished_at else None,
                "handled": ok,
                "steps": rows,
            }
        )
    value = pct(handled, len(teams))
    not_yet = sum(1 for t in report for r in t["steps"] if not r["due_yet"])
    return MetricResult(
        id="M-9",
        title="Team hosting resources handled per the close policy (D-10)",
        target="100%, within 24 h of each step falling due",
        value=value,
        display=(
            f"{handled}/{len(teams)} teams ({value}%)"
            + (f"; {not_yet} later steps not due yet" if not_yet else "")
            if closed
            else "event not closed yet"
        ),
        passed=(handled == len(teams)) if closed and teams else None,
        method=(
            "Every approved team has a team_closes row once the event closed, and each "
            "close-policy step (archive, transfer offer, database copy, app removal, database "
            "drop) that is due by the measuring time finished (`succeeded` or `skipped`) "
            "within 24 h of its due_at (team_close_steps). The close report "
            "(GET /api/team-close/events/{id}/report) shows the same rows."
        ),
        evidence={"as_of": as_of.isoformat(), "closures": int(closed), "teams": report},
    )


# --- all --------------------------------------------------------------------------------------


async def collect(
    db: AsyncSession,
    event_id: uuid.UUID,
    timeline: Timeline | None = None,
    *,
    as_of: datetime | None = None,
) -> list[MetricResult]:
    """Every metric for one event. ``as_of`` is the moment M-9 judges "due" against (the
    orchestrator's clock in compressed time); now by default."""
    s = await schedule_of(db, event_id, timeline)
    moment = as_of or datetime.now(UTC)
    return [
        await m1_claude_before_build(db, s),
        await m2_install_to_session(db, s, timeline),
        m3_no_other_tools(timeline),
        await m4_intake_complete(db, s),
        await m5_no_access_outside_rules(db, s, timeline),
        await m6_capacity(db, s),
        await m7_spend_cap(db, s),
        await m8_repo_before_build(db, s),
        await m9_close_policy(db, s, moment),
    ]
