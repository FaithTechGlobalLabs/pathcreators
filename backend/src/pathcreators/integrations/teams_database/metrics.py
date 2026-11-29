"""Each team database's size against its limit, as metrics (DATA-03, OPS-04; E07.S5).

The size job (``DatabaseReconciler.check_sizes``, every
``teams_database_size_check_interval_seconds``) already measures every team database and
records the size on its ``TeamEnvironment`` row. After each sweep it hands the recorded sizes
here, and they are exported under the catalog's team-quota name::

    pathcreators_team_quota_used_ratio{event="<event id>", team="<team id>",
                                       quota="database_size"}

0.8 is "near the limit" and 1.0 "at the limit", the same thresholds as the size policy, so the
existing ``PathCreatorsTeamQuotaHigh`` / ``…Exhausted`` alerts cover databases too (audience:
event managers). ``event`` and ``team`` are the platform ids, as the AI-cost quota
(``gateway.quota``, E06.S3) labels them, so a team's quotas line up.

Series exist only in the worker (the process running the size job). A team whose database is
gone (withdrawn, removed) loses its series on the next sweep; other quotas' series are never
touched.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from dataclasses import dataclass

from pathcreators.observability.catalog import quota_metrics

QUOTA = "database_size"
MB = 1024 * 1024


@dataclass(frozen=True)
class SizeSample:
    event: str
    """The event's id."""
    team: str
    """The team's id."""
    size_bytes: int
    limit_mb: int

    @property
    def ratio(self) -> float:
        return self.size_bytes / (self.limit_mb * MB)


class SizeGauges:
    """Publishes a full sweep of samples, dropping the series of teams no longer in it."""

    def __init__(self) -> None:
        self._published: set[tuple[str, str]] = set()

    def publish(self, samples: Iterable[SizeSample]) -> None:
        gauge = quota_metrics().used
        seen: set[tuple[str, str]] = set()
        for sample in samples:
            gauge.labels(event=sample.event, team=sample.team, quota=QUOTA).set(sample.ratio)
            seen.add((sample.event, sample.team))
        for event, team in self._published - seen:
            with contextlib.suppress(KeyError):
                gauge.remove(event, team, QUOTA)
        self._published = seen
