"""What only the client side can see, recorded as the pilot runs and saved as JSON.

The platform database answers most metrics. It can't say how long an install took on the
builder's computer (M-2), whether anyone had to sign up for another tool (M-3), what a probe
outside the rules got back (M-5), or when an incident was injected and noticed. The journey
(or, with real people, the observers) writes those here. ``milestones`` are the real
wall-clock moments of the schedule; in compressed time they override the event's own
timestamps, which the harness moves (``docs/pilot/harness.md`` §3).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MILESTONES = (
    "registration_opens",
    "approved",
    "event_start",
    "build_start",
    "window_close",
    "event_end",
    "close",
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass
class Step:
    persona: str
    phase: str
    name: str
    started_at: str
    ended_at: str | None = None
    ok: bool | None = None
    note: str = ""


@dataclass
class Install:
    """One builder from starting the installer to a working Claude Code session (M-2)."""

    persona: str
    os: str
    method: str
    started_at: str
    session_ready_at: str | None = None
    steps: dict[str, str] = field(default_factory=dict)
    """Named checkpoints (``device_code``, ``approved``, ``token``, ``setup_done``, …)."""

    @property
    def seconds(self) -> float | None:
        start, end = parse(self.started_at), parse(self.session_ready_at)
        return (end - start).total_seconds() if start and end else None


@dataclass
class ExternalAccount:
    """A tool a participant had to register for or pay for (M-3)."""

    persona: str
    tool: str
    reason: str
    paid: bool = False


@dataclass
class Probe:
    """A request made on purpose against a rule (M-5): it must be refused."""

    kind: str
    """``outside_window`` or ``over_quota`` (AI or design)."""
    persona: str
    at: str
    status: int
    accepted: bool
    detail: str = ""


@dataclass
class Incident:
    kind: str
    """``upstream_outage``, ``quota_exhaustion``, ``broken_build``, ``token_sharing``,
    ``help_request``."""
    injected_at: str
    detected_at: str | None = None
    detected_by: str = ""
    resolved_at: str | None = None
    resolution: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    skipped: str = ""
    """Why it wasn't injected in this run (left empty when it was)."""


@dataclass
class Observation:
    observer: str
    at: str
    text: str


@dataclass
class Timeline:
    run_id: str
    mode: str
    """``compressed-in-process`` (smoke), ``compressed-stack`` (T2) or ``real`` (go-live)."""
    started_at: str = field(default_factory=lambda: utcnow().isoformat())
    ended_at: str | None = None
    event_id: str | None = None
    milestones: dict[str, str] = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)
    installs: list[Install] = field(default_factory=list)
    external_accounts: list[ExternalAccount] = field(default_factory=list)
    accounts_checked: list[str] = field(default_factory=list)
    """Personas whose journey was checked for outside sign-ups (the M-3 denominator)."""
    egress: list[str] = field(default_factory=list)
    """Hosts the stand-ins saw a request for that isn't ours (the egress trap's log)."""
    probes: list[Probe] = field(default_factory=list)
    incidents: list[Incident] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    notes: dict[str, Any] = field(default_factory=dict)

    # --- recording ----------------------------------------------------------------------

    def milestone(self, name: str, at: datetime | None = None) -> datetime:
        if name not in MILESTONES:
            raise ValueError(f"unknown milestone {name!r}")
        moment = at or utcnow()
        self.milestones[name] = moment.isoformat()
        return moment

    def at(self, name: str) -> datetime | None:
        return parse(self.milestones.get(name))

    def step(self, persona: str, phase: str, name: str) -> Step:
        recorded = Step(persona=persona, phase=phase, name=name, started_at=utcnow().isoformat())
        self.steps.append(recorded)
        return recorded

    @staticmethod
    def done(step: Step, ok: bool = True, note: str = "") -> None:
        step.ended_at, step.ok, step.note = utcnow().isoformat(), ok, note

    def observe(self, observer: str, text: str) -> None:
        self.observations.append(Observation(observer, utcnow().isoformat(), text))

    def incident(self, kind: str) -> Incident:
        made = Incident(kind=kind, injected_at=utcnow().isoformat())
        self.incidents.append(made)
        return made

    def probe(self, kind: str, persona: str, status: int, accepted: bool, detail: str = "") -> None:
        self.probes.append(Probe(kind, persona, utcnow().isoformat(), status, accepted, detail))

    # --- files --------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["installs"] = [{**asdict(i), "seconds": i.seconds} for i in self.installs]
        return data

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=False) + "\n")

    @classmethod
    def load(cls, path: Path) -> Timeline:
        raw = json.loads(path.read_text())
        raw["installs"] = [
            Install(**{k: v for k, v in i.items() if k != "seconds"}) for i in raw["installs"]
        ]
        raw["steps"] = [Step(**s) for s in raw["steps"]]
        raw["external_accounts"] = [ExternalAccount(**a) for a in raw["external_accounts"]]
        raw["probes"] = [Probe(**p) for p in raw["probes"]]
        raw["incidents"] = [Incident(**i) for i in raw["incidents"]]
        raw["observations"] = [Observation(**o) for o in raw["observations"]]
        return cls(**raw)
