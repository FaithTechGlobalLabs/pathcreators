"""Cost per team on DigitalOcean for the D-04 "medium" event (50 teams x 6 builders). ESTIMATE.

Prices are DigitalOcean public list prices in USD per month as known to the author (2025),
not quotes. Confirm every number on https://www.digitalocean.com/pricing before go-live.
DigitalOcean bills hourly up to the monthly cap (672 h), so an "event week" is 168/672 of a month.

Run: python cost/estimate.py   (prints the Markdown tables used in ADR-005)
"""

from __future__ import annotations

import math
from dataclasses import dataclass

HOURS_PER_MONTH = 672  # DO's monthly cap
EVENT_HOURS = 168  # one week: set-up, the build night(s), close

# --- price list (USD / month), confirm at go-live -------------------------------------------
DROPLET = {"s-2vcpu-4gb": 24, "s-4vcpu-8gb": 48, "s-8vcpu-16gb": 96}
# Allocatable memory per DOKS node after system reservations (GiB), approximate.
ALLOCATABLE_GIB = {"s-2vcpu-4gb": 2.6, "s-4vcpu-8gb": 6.0, "s-8vcpu-16gb": 13.0}
ALLOCATABLE_CPU = {"s-2vcpu-4gb": 1.9, "s-4vcpu-8gb": 3.9, "s-8vcpu-16gb": 7.9}
DAEMONSET_GIB_PER_NODE = 0.5  # CNI, CSI, DO agent, kube-proxy replacement: rough
MANAGED_PG = {"db-s-1vcpu-2gb": 30, "db-s-2vcpu-4gb": 60, "db-s-4vcpu-8gb": 120}
# Usable connections per Managed Postgres size (DO: about 25 per GiB of RAM, minus 3 reserved).
PG_CONNECTIONS = {"db-s-1vcpu-2gb": 47, "db-s-2vcpu-4gb": 97, "db-s-4vcpu-8gb": 197}
MANAGED_VALKEY_1GB = 15
LOAD_BALANCER = 12
DOCR_PROFESSIONAL = 20  # unlimited repositories (one per team), 100 GiB
DOKS_CONTROL_PLANE = 0  # free; the HA control plane (production) is 40

# --- per-team footprint, from the spike's namespace template ----------------------------------
LIMITRANGE_REQUEST = (0.050, 128 / 1024)  # CPU cores, GiB per container (default request)
QUOTA_REQUESTS = (0.5, 0.5)  # ResourceQuota requests.cpu / requests.memory per namespace
# Production connection limit per team role at 50 teams (the spike runs with 5; it is configuration).
TEAM_DB_CONN_LIMIT = 3


@dataclass
class Scenario:
    name: str
    teams: int
    cpu_per_team: float
    gib_per_team: float
    node: str
    teams_db: str


def nodes_needed(s: Scenario) -> int:
    usable_gib = ALLOCATABLE_GIB[s.node] - DAEMONSET_GIB_PER_NODE
    by_mem = s.teams * s.gib_per_team / usable_gib
    by_cpu = s.teams * s.cpu_per_team / ALLOCATABLE_CPU[s.node]
    return max(2, math.ceil(max(by_mem, by_cpu) * 1.15))  # 15 % headroom, never fewer than 2


def team_costs(s: Scenario) -> dict[str, float]:
    n = nodes_needed(s)
    pool = n * DROPLET[s.node]
    db = MANAGED_PG[s.teams_db]
    registry = DOCR_PROFESSIONAL
    total = pool + db + registry
    week = (pool * EVENT_HOURS / HOURS_PER_MONTH) + (db + registry) * EVENT_HOURS / HOURS_PER_MONTH
    return {
        "nodes": n,
        "pool": pool,
        "db": db,
        "registry": registry,
        "month": total,
        "per_team_month": total / s.teams,
        "week": week,
        "per_team_week": week / s.teams,
        "db_connections": PG_CONNECTIONS[s.teams_db],
        "db_conn_demand": s.teams * TEAM_DB_CONN_LIMIT,
    }


def platform_month() -> float:
    system_pool = 2 * DROPLET["s-2vcpu-4gb"]
    return (
        system_pool
        + MANAGED_PG["db-s-1vcpu-2gb"]
        + MANAGED_VALKEY_1GB
        + LOAD_BALANCER
        + DOKS_CONTROL_PLANE
    )


SCENARIOS = [
    # One pod per team at the LimitRange default, plus one surge pod during a rollout.
    Scenario(
        "typical (1 pod + rollout surge)",
        50,
        2 * LIMITRANGE_REQUEST[0],
        2 * LIMITRANGE_REQUEST[1],
        "s-4vcpu-8gb",
        "db-s-4vcpu-8gb",
    ),
    # Every team uses its whole quota at once: the ceiling the cluster must be able to absorb.
    Scenario("ceiling (every quota full)", 50, *QUOTA_REQUESTS, "s-4vcpu-8gb", "db-s-4vcpu-8gb"),
    Scenario("ceiling on bigger nodes", 50, *QUOTA_REQUESTS, "s-8vcpu-16gb", "db-s-4vcpu-8gb"),
    # D-04 allows two overlapping events.
    Scenario(
        "two overlapping events, typical",
        100,
        2 * LIMITRANGE_REQUEST[0],
        2 * LIMITRANGE_REQUEST[1],
        "s-4vcpu-8gb",
        "db-s-4vcpu-8gb",
    ),
]


def main() -> None:
    print(
        "ESTIMATE from DigitalOcean public list prices as known (2025); confirm before go-live.\n"
    )
    print(
        "| Scenario | Teams | Teams pool | Teams DB | Registry | Per month (always on) | Per team / month | Event week only* | Per team / event week* |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for s in SCENARIOS:
        c = team_costs(s)
        print(
            f"| {s.name} | {s.teams} | {c['nodes']} x {s.node} = ${c['pool']:.0f} | {s.teams_db} ${c['db']:.0f} "
            f"({c['db_connections']} conns for {c['db_conn_demand']} max) | ${c['registry']:.0f} | ${c['month']:.0f} | "
            f"**${c['per_team_month']:.2f}** | ${c['week']:.0f} | **${c['per_team_week']:.2f}** |"
        )
    print(
        "\n*If the teams pool and the teams DB exist only for the event week (created before, removed after a backup)."
    )
    print(
        f"\nShared platform (not per team): system pool 2 x s-2vcpu-4gb, platform DB db-s-1vcpu-2gb, Valkey 1 GB, "
        f"load balancer: ${platform_month():.0f} / month, about ${platform_month() / 50:.2f} per team at 50 teams."
    )


if __name__ == "__main__":
    main()
