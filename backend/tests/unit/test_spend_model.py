"""The per-team cost model (E13.S3, COST-01) and the guarantees it rests on (COST-02).

The model counts a team's fixed costs from what PathCreators provisions for it. That is only a
ceiling if a team can't provision more by itself, so the second half of this file pins those
guarantees on the objects the orchestrator really creates: the namespace ResourceQuota and
LimitRange, the deploy identity's rights, and the database size stop.
"""

from __future__ import annotations

import json
import math
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from pathcreators.close_policy.settings import ClosePolicySettings
from pathcreators.integrations.kubernetes.team_namespace import (
    DEPLOY_RULES,
    TeamNamespaceSettings,
    render_team_namespace,
)
from pathcreators.integrations.teams_database.admin import SizeState, decide_size_state
from pathcreators.settings import get_settings
from pathcreators.spend.costs import (
    NamespaceQuotaError,
    check_namespace_quota,
    database_gib,
    lifetime,
    provisioned_footprint,
)
from pathcreators.spend.model import (
    CATALOGUE,
    DEFAULT_PRICES,
    GIB,
    FixedCosts,
    Lifetime,
    TeamFootprint,
    ai_budget_micros,
    check_cap,
    check_precision,
    ci_days,
    fixed_costs,
    minimum_cap_usd,
    quantity,
    shortfall_micros,
    usd,
)
from pathcreators.spend.settings import SpendSettings

ADR_005_FOOTPRINT = TeamFootprint(
    cpu=Decimal("0.5"), memory_gib=Decimal("0.5"), database_gib=Decimal("1.2")
)


WEEK = Lifetime(hosting_hours=168, database_hours=168, ai_window_hours=168)


def week(design_requests: int = 0, **prices: Decimal) -> FixedCosts:
    """Everything for one event week, AI access all week, no set-up allowance."""
    return fixed_costs(
        {**DEFAULT_PRICES, **prices}, ADR_005_FOOTPRINT, WEEK, design_requests=design_requests
    )


# --- the model ----------------------------------------------------------------------------


def test_every_default_is_an_estimate_with_its_source() -> None:
    assert len({p.key for p in CATALOGUE}) == len(CATALOGUE)
    for spec in CATALOGUE:
        assert spec.source
        assert spec.unit
        assert spec.label
        assert spec.default >= 0
    assert "ADR-005" in " ".join(p.source for p in CATALOGUE)
    assert "ADR-004" in " ".join(p.source for p in CATALOGUE)


def test_an_event_week_matches_adr_005_at_the_quota_ceiling() -> None:
    """ADR-005's ceiling (every team using its whole quota) is about $2.60 per team per event
    week for the pool, DB and registry; ADR-004 adds CI minutes."""
    fixed = week()
    assert fixed.hosting == pytest.approx(Decimal("1.87"), abs=Decimal("0.01"))
    assert fixed.database == pytest.approx(Decimal("0.72"), abs=Decimal("0.01"))
    assert fixed.hosting + fixed.database == pytest.approx(Decimal("2.6"), abs=Decimal("0.05"))
    assert fixed.ci == Decimal("7") * 90 * Decimal("0.008")  # 7 days x 90 min
    assert fixed.design == 0


def test_hosting_is_the_larger_share_of_a_node_cpu_or_memory() -> None:
    prices = dict(DEFAULT_PRICES)
    cpu_heavy = TeamFootprint(cpu=Decimal(2), memory_gib=Decimal("0.5"), database_gib=Decimal(0))
    mem_heavy = TeamFootprint(cpu=Decimal("0.1"), memory_gib=Decimal(4), database_gib=Decimal(0))
    month = Lifetime(hosting_hours=672, database_hours=672, ai_window_hours=0)
    a = fixed_costs(prices, cpu_heavy, month, design_requests=0)
    b = fixed_costs(prices, mem_heavy, month, design_requests=0)
    registry = prices["registry_usd_per_team_month"]
    assert a.hosting == 2 * prices["hosting_usd_per_vcpu_month"] + registry
    assert b.hosting == 4 * prices["hosting_usd_per_gib_month"] + registry


def test_design_searches_have_a_slot_priced_at_zero_until_e10() -> None:
    assert week(design_requests=500).design == 0
    priced = week(design_requests=500, design_usd_per_request=Decimal("0.01"))
    assert priced.design == Decimal("5.00")


@pytest.mark.parametrize(
    ("hours", "days"), [(0, 0), (1, 1), (5.5, 1), (24, 1), (24.5, 2), (168, 7)]
)
def test_ci_counts_part_days_as_whole_days(hours: float, days: int) -> None:
    assert ci_days(hours) == days


def test_the_ai_budget_is_the_cap_minus_the_fixed_costs_rounded_in_the_caps_favour() -> None:
    fixed = FixedCosts(
        hosting=Decimal("0.0000001"), database=Decimal(0), ci=Decimal(0), design=Decimal(0)
    )
    assert fixed.total_micros == 1  # rounded up
    assert ai_budget_micros(50, fixed) == 50_000_000 - 1
    big = FixedCosts(hosting=Decimal(60), database=Decimal(0), ci=Decimal(0), design=Decimal(0))
    assert ai_budget_micros(50, big) == 0  # never negative
    assert ai_budget_micros(50, week()) + week().total_micros == 50_000_000


def test_a_cap_below_the_fixed_costs_is_refused_with_what_to_do() -> None:
    fixed = week()  # about $7.63
    assert check_cap(8, fixed) is None
    message = check_cap(7, fixed)
    assert message is not None
    assert "about $7.63 from set-up to teardown" in message  # $7.62875, rounded up
    assert "hosting $1.87" in message
    assert "database $0.72" in message
    assert "CI $5.04" in message
    assert "more than the $7 spend cap" in message
    assert "at least $8" in message
    assert "make AI access shorter" in message
    assert "design" not in message  # only named when it costs something
    assert minimum_cap_usd(fixed) == 8


def test_a_cap_exactly_covering_the_fixed_costs_is_allowed() -> None:
    exact = FixedCosts(hosting=Decimal(3), database=Decimal(1), ci=Decimal(1), design=Decimal(0))
    assert check_cap(5, exact) is None
    assert ai_budget_micros(5, exact) == 0


def test_ci_counts_a_set_up_allowance_on_top_of_the_days() -> None:
    one_day = Lifetime(hosting_hours=0, database_hours=0, ai_window_hours=5)
    fixed = fixed_costs(DEFAULT_PRICES, ADR_005_FOOTPRINT, one_day, design_requests=0)
    with_setup = fixed_costs(
        DEFAULT_PRICES, ADR_005_FOOTPRINT, one_day, design_requests=0, ci_setup_minutes=30
    )
    assert fixed.ci == 90 * Decimal("0.008")
    assert with_setup.ci == 120 * Decimal("0.008")


def test_the_cap_must_also_leave_the_minimum_ai_budget() -> None:
    fixed = week()  # about $7.63
    assert shortfall_micros(8, fixed) < 0
    assert shortfall_micros(8, fixed, min_ai_budget_usd=1) == 7_628_750 + 1_000_000 - 8_000_000
    message = check_cap(8, fixed, min_ai_budget_usd=1)
    assert message is not None
    assert "leaves less than the $1 minimum AI budget in the $8 spend cap" in message
    assert "at least $9" in message
    assert minimum_cap_usd(fixed, 1) == 9
    assert check_cap(9, fixed, min_ai_budget_usd=1) is None
    over = check_cap(7, fixed, min_ai_budget_usd=1)
    assert over is not None
    assert "more than the $7 spend cap" in over


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ("0.008", None),
        ("0.000001", None),
        ("14.150000", None),
        ("0.0000001", "Use at most 6 decimal places."),
        ("1.0000005", "Use at most 6 decimal places."),
        ("NaN", "Use a number."),
        ("Infinity", "Use a number."),
    ],
)
def test_prices_keep_their_precision_or_are_refused(raw: str, problem: str | None) -> None:
    assert check_precision(Decimal(raw)) == problem


def test_usd_rounds_estimates_up_to_the_cent() -> None:
    assert usd(Decimal("1.231")) == "$1.24"
    assert usd(Decimal("1234.5")) == "$1,234.50"


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("500m", Decimal("0.5")),
        ("2", Decimal(2)),
        ("1.5", Decimal("1.5")),
        ("512Mi", 512 * Decimal(2) ** 20),
        ("1Gi", GIB),
        ("1G", Decimal(10) ** 9),
    ],
)
def test_kubernetes_quantities(raw: str, value: Decimal) -> None:
    assert quantity(raw) == value


@pytest.mark.parametrize("raw", ["", "abc", "1Xi", "-1", "1 2"])
def test_bad_quantities_are_refused(raw: str) -> None:
    with pytest.raises(ValueError, match="Kubernetes quantity"):
        quantity(raw)


# --- the footprint is what the orchestrator provisions --------------------------------------


def _rendered_quota(settings: TeamNamespaceSettings) -> dict[str, str]:
    objects = render_team_namespace(
        settings,
        namespace="team-e-t-x",
        team_id=uuid.uuid4(),
        event_id=uuid.uuid4(),
        database_name="t_e_t_x",
    )
    (quota,) = [o for o in objects if o["kind"] == "ResourceQuota"]
    hard: dict[str, str] = quota["spec"]["hard"]
    return hard


def test_the_footprint_is_the_rendered_resource_quota() -> None:
    hard = _rendered_quota(TeamNamespaceSettings())
    footprint = provisioned_footprint()
    assert footprint.cpu == quantity(hard["requests.cpu"]) == Decimal("0.5")
    assert footprint.memory_gib == quantity(hard["requests.memory"]) / GIB == Decimal("0.5")


@contextmanager
def quota_override(**changes: str | None) -> Iterator[dict[str, str]]:
    """An operator's ``PATHCREATORS_TEAM_NAMESPACE_QUOTA`` (``None`` drops a key)."""
    quota: dict[str, str] = dict(TeamNamespaceSettings().team_namespace_quota)
    for key, value in changes.items():
        key = key.replace("__", "/").replace("_", ".")
        if value is None:
            quota.pop(key, None)
        else:
            quota[key] = value
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PATHCREATORS_TEAM_NAMESPACE_QUOTA", json.dumps(quota))
        get_settings.cache_clear()
        try:
            yield quota
        finally:
            get_settings.cache_clear()


def test_the_footprint_follows_a_changed_quota_setting() -> None:
    with quota_override(requests_cpu="1"):
        assert provisioned_footprint().cpu == 1
        assert quantity(_rendered_quota(get_settings(TeamNamespaceSettings))["requests.cpu"]) == 1


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ({"services_loadbalancers": "1"}, "services.loadbalancers"),
        ({"services_nodeports": None}, "services.nodeports"),
        ({"persistentvolumeclaims": "2"}, "persistentvolumeclaims"),
        ({"requests_cpu": None}, "requests.cpu"),
        ({"requests_memory": "0"}, "requests.memory"),
        ({"services_loadbalancers": "lots"}, "services.loadbalancers"),
    ],
)
def test_an_override_that_lets_teams_bill_more_is_refused(
    changes: dict[str, str | None], named: str
) -> None:
    """COST-02: the cost model refuses to cost (so events can't be saved and budgets aren't
    derived) under a namespace quota that would let a team create billable resources."""
    with quota_override(**changes) as quota:
        problems = check_namespace_quota(quota)
        assert len(problems) == 1
        assert problems[0].startswith(named)
        with pytest.raises(NamespaceQuotaError, match=named.replace(".", r"\.")):
            provisioned_footprint()


def test_the_database_counts_up_to_its_hard_stop() -> None:
    """A team can write past its limit only until 120 %, where its role is locked out."""
    assert provisioned_footprint().database_gib == database_gib(1024) == Decimal("1.2")
    assert provisioned_footprint(2048).database_gib == Decimal("2.4")
    limit_mb = 1024
    at = math.ceil(limit_mb * 1024 * 1024 * 1.2)
    assert decide_size_state(at, limit_mb, SizeState.READ_ONLY, cleanup_open=False) is (
        SizeState.STOPPED
    )


# --- the lifetime: set-up to teardown -------------------------------------------------------


@dataclass
class _Event:
    window_opens_at: datetime
    window_closes_at: datetime
    quota_design_requests: int = 0
    spend_cap_usd: int = 50


OPENS = datetime(2030, 3, 10, 16, tzinfo=UTC)


def test_hosting_and_the_database_live_from_set_up_until_they_are_removed() -> None:
    """Set-up 72 h before AI access opens; the app is kept 14 days after it closes, the database
    30 days (D-10); builds happen while AI access is open."""
    event = _Event(OPENS, OPENS + timedelta(hours=5))
    life = lifetime(event)
    assert get_settings(SpendSettings).spend_provisioning_lead_hours == 72
    keep = get_settings(ClosePolicySettings)
    assert (keep.close_policy_app_keep_days, keep.close_policy_database_keep_days) == (14, 30)
    assert life.ai_window_hours == 5
    assert life.hosting_hours == 72 + 5 + 14 * 24
    assert life.database_hours == 72 + 5 + 30 * 24


def test_retention_follows_the_close_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The periods are read from ``ClosePolicySettings`` (D-10), so they can't drift."""
    # The database is never kept shorter than the app (ClosePolicySettings checks it, E13.S2).
    monkeypatch.setenv("PATHCREATORS_CLOSE_POLICY_APP_KEEP_DAYS", "0")
    monkeypatch.setenv("PATHCREATORS_CLOSE_POLICY_DATABASE_KEEP_DAYS", "7")
    get_settings.cache_clear()
    try:
        life = lifetime(_Event(OPENS, OPENS + timedelta(hours=5)))
        assert life.hosting_hours == 72 + 5
        assert life.database_hours == 72 + 5 + 7 * 24
    finally:
        monkeypatch.delenv("PATHCREATORS_CLOSE_POLICY_APP_KEEP_DAYS")
        monkeypatch.delenv("PATHCREATORS_CLOSE_POLICY_DATABASE_KEEP_DAYS")
        get_settings.cache_clear()


@dataclass
class _EventWithEnd(_Event):
    ends_at: datetime | None = None


def test_hosting_is_kept_from_the_event_end_like_the_close_timers() -> None:
    """E13.S2 counts the keep periods from ``ends_at`` (or the AI window's close if later), so
    hosting is costed until then, not from the window's close."""
    closes = OPENS + timedelta(hours=5)
    later_end = lifetime(_EventWithEnd(OPENS, closes, ends_at=closes + timedelta(hours=10)))
    assert later_end.hosting_hours == 72 + 5 + 10 + 14 * 24
    assert later_end.database_hours == 72 + 5 + 10 + 30 * 24
    assert later_end.ai_window_hours == 5
    # An extension past the planned end: the window's close is the later one.
    extended = lifetime(_EventWithEnd(OPENS, closes, ends_at=closes - timedelta(hours=2)))
    assert extended == lifetime(_Event(OPENS, closes))


def test_a_team_approved_earlier_is_counted_from_its_approval() -> None:
    event = _Event(OPENS, OPENS + timedelta(hours=5))
    early = lifetime(event, provisioned_at=OPENS - timedelta(days=10))
    assert early.hosting_hours == 240 + 5 + 14 * 24
    late = lifetime(event, provisioned_at=OPENS - timedelta(hours=1))
    assert late == lifetime(event)  # never later than the lead


# --- COST-02: teams can't create billable resources beyond what's provisioned ------------


OVERRIDES = [
    pytest.param({}, id="default"),
    pytest.param(
        {"requests_cpu": "1", "requests_memory": "1Gi", "pods": "6"}, id="operator-override"
    ),
]


@pytest.mark.parametrize("changes", OVERRIDES)
def test_the_namespace_quota_allows_no_load_balancers_node_ports_or_volumes(
    changes: dict[str, str],
) -> None:
    """Each would be billed by the cloud outside the node pool (a DO load balancer, a public
    port, a block-storage volume). Holds for an operator's override the model accepts."""
    with quota_override(**changes) as quota:
        assert check_namespace_quota(quota) == []
        hard = _rendered_quota(get_settings(TeamNamespaceSettings))
        assert hard["services.loadbalancers"] == "0"
        assert hard["services.nodeports"] == "0"
        assert hard["persistentvolumeclaims"] == "0"


@pytest.mark.parametrize("changes", OVERRIDES)
def test_the_namespace_quota_bounds_compute(changes: dict[str, str]) -> None:
    """The hosting estimate counts exactly the requests the rendered quota reserves."""
    with quota_override(**changes):
        hard = _rendered_quota(get_settings(TeamNamespaceSettings))
        for key in ("requests.cpu", "requests.memory", "limits.cpu", "limits.memory", "pods"):
            assert key in hard, key
        footprint = provisioned_footprint()
        assert footprint.cpu == quantity(hard["requests.cpu"])
        assert footprint.memory_gib == quantity(hard["requests.memory"]) / GIB
        assert int(hard["count/deployments.apps"]) <= 2
        assert int(hard["services"]) <= 2


def test_every_container_gets_a_request_so_the_quota_always_applies() -> None:
    """A ResourceQuota on requests refuses pods without them; the LimitRange's defaults mean
    no pod slips past by leaving them out, and its max caps one container."""
    objects = render_team_namespace(
        TeamNamespaceSettings(),
        namespace="team-e-t-x",
        team_id=uuid.uuid4(),
        event_id=uuid.uuid4(),
        database_name="t_e_t_x",
    )
    (limits,) = [o for o in objects if o["kind"] == "LimitRange"]
    (container,) = limits["spec"]["limits"]
    assert container["type"] == "Container"
    assert {"cpu", "memory"} <= set(container["defaultRequest"])
    assert {"cpu", "memory"} <= set(container["max"])


def _deploy_can(resource: str, verb: str, group: str = "") -> bool:
    return any(
        group in rule["apiGroups"] and resource in rule["resources"] and verb in rule["verbs"]
        for rule in DEPLOY_RULES
    )


BILLABLE: list[tuple[str, str]] = [
    ("", "persistentvolumeclaims"),
    ("", "persistentvolumes"),
    ("", "namespaces"),
    ("", "resourcequotas"),
    ("", "limitranges"),
    ("", "pods"),  # only through its Deployments, inside the quota
    ("apps", "statefulsets"),
    ("apps", "daemonsets"),
    ("batch", "jobs"),
    ("batch", "cronjobs"),
    ("networking.k8s.io", "ingresses"),
    ("gateway.networking.k8s.io", "gateways"),
    ("gateway.networking.k8s.io", "httproutes"),
    ("gateway.networking.k8s.io", "listenersets"),
    ("cert-manager.io", "certificates"),
    ("storage.k8s.io", "storageclasses"),
    ("autoscaling", "horizontalpodautoscalers"),
]


@pytest.mark.parametrize(("group", "resource"), BILLABLE)
def test_the_deploy_identity_cannot_create_anything_else(group: str, resource: str) -> None:
    for verb in ("create", "update", "patch"):
        assert not _deploy_can(resource, verb, group), (group, resource, verb)


def test_the_deploy_identity_has_no_wildcards() -> None:
    def flat(rule: dict[str, Any]) -> list[str]:
        return [*rule["apiGroups"], *rule["resources"], *rule["verbs"]]

    assert all("*" not in flat(rule) for rule in DEPLOY_RULES)
