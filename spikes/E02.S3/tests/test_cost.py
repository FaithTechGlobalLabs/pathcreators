"""The cost estimate's arithmetic (prices themselves are list prices to confirm at go-live)."""

from cost import estimate as e


def test_typical_50_teams_fits_three_medium_nodes() -> None:
    s = e.SCENARIOS[0]
    assert s.teams == 50
    c = e.team_costs(s)
    assert c["nodes"] == 3
    assert (
        c["month"]
        == 3 * e.DROPLET["s-4vcpu-8gb"] + e.MANAGED_PG["db-s-4vcpu-8gb"] + e.DOCR_PROFESSIONAL
    )
    assert round(c["per_team_month"], 2) == round(c["month"] / 50, 2)


def test_quota_ceiling_needs_more_nodes_than_typical() -> None:
    typical, ceiling = (e.team_costs(s)["nodes"] for s in e.SCENARIOS[:2])
    assert ceiling > typical


def test_db_connections_cover_the_per_team_limit_at_50_teams() -> None:
    c = e.team_costs(e.SCENARIOS[0])
    assert c["db_conn_demand"] <= c["db_connections"]
