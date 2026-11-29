"""SizeGauges: the team-quota series for databases, and only those (E07.S5 T2)."""

from __future__ import annotations

from prometheus_client import REGISTRY

from pathcreators.integrations.teams_database.metrics import MB, SizeGauges, SizeSample
from pathcreators.observability.catalog import quota_metrics

METRIC = "pathcreators_team_quota_used_ratio"


def value(team: str, quota: str = "database_size") -> float | None:
    return REGISTRY.get_sample_value(METRIC, {"event": "u-e07s5", "team": team, "quota": quota})


def test_publishes_the_ratio_and_drops_teams_that_are_gone() -> None:
    gauges = SizeGauges()
    quota_metrics().used.labels(event="u-e07s5", team="team-a", quota="ai_cost").set(0.5)
    gauges.publish(
        [
            SizeSample("u-e07s5", "team-a", 400 * MB, 500),
            SizeSample("u-e07s5", "team-b", 600 * MB, 500),
        ]
    )
    assert value("team-a") == 0.8
    assert value("team-b") == 1.2
    gauges.publish([SizeSample("u-e07s5", "team-a", 100 * MB, 500)])
    assert value("team-a") == 0.2
    assert value("team-b") is None
    assert value("team-a", "ai_cost") == 0.5  # another quota's series is never touched
    gauges.publish([])
    assert value("team-a") is None
    quota_metrics().used.remove("u-e07s5", "team-a", "ai_cost")
