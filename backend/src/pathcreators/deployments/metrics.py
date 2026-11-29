"""Deploy metrics: ``pathcreators_team_deploys_total{outcome}`` (succeeded, failed)."""

from __future__ import annotations

from functools import cache

from prometheus_client import Counter

from pathcreators.observability.metrics import counter, declare

OUTCOMES = ("succeeded", "failed")


@cache
def deploys() -> Counter:
    metric = counter(
        "pathcreators_team_deploys_total",
        "Team app deploys that finished, by outcome (reported by the team's workflow).",
        ("outcome",),
    )
    declare(metric, *({"outcome": o} for o in OUTCOMES))
    return metric
