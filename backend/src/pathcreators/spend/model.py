"""The per-team cost model (COST-01, COST-03, D-06): what one team costs us besides AI.

Pure arithmetic, no database. ``costs.py`` feeds it the prices (``spend_prices``, editable
data), what each team is provisioned with (the namespace ResourceQuota, the database size
limit) and how long each thing exists (``Lifetime``: from set-up to teardown, not just the AI
access window).

A team's **fixed costs** are what it can cost whatever it does, because they follow from what
PathCreators provisions for it, not from what it uses:

==========  =================================================================================
hosting     its share of a teams-pool node from set-up until the app is removed: whichever of
            its reserved CPU or memory (ResourceQuota ``requests.*``) fills more of a node,
            plus its share of the image registry
database    its database size limit, up to the hard stop (120 %: the role is locked out
            there, ``integrations/teams_database/admin.py``), from set-up until the database
            is deleted
ci          build minutes per day of AI access (a part day counts as a day), plus a set-up
            allowance
design      its design-search quota x the price of one search (0 until the design gateway,
            E10, has a per-search cost: Mobbin is licensed per seat, ADR-003)
==========  =================================================================================

The **AI budget** is what is left: the spend cap minus the fixed costs (rounded up to the
micro-dollar, so the sum never exceeds the cap). An event whose cap leaves less than a minimum
AI budget can't be saved (``shortfall_micros``, ``check_cap``).

Every default price is an **estimate** from ADR-005 (``spikes/E02.S3/cost/estimate.py``) and
ADR-004, from DigitalOcean's and GitHub's last known list prices. Confirm them before go-live.
Monthly prices are spread over 672 hours, DigitalOcean's monthly billing cap.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from pathcreators.domain.pricing.prices import MICROS_PER_USD

PRICE_DECIMALS = 6
"""``spend_prices.value`` is ``Numeric(14, 6)``: more decimals than this are refused, not
rounded away."""
HOURS_PER_MONTH = Decimal(672)
HOURS_PER_DAY = 24


@dataclass(frozen=True)
class PriceSpec:
    """One editable value of the cost model, with its estimated default."""

    key: str
    default: Decimal
    unit: str
    label: str
    source: str
    """Where the default comes from (shown next to it, so people know it is an estimate)."""
    maximum: Decimal = Decimal(1_000_000)


CATALOGUE: tuple[PriceSpec, ...] = (
    PriceSpec(
        "hosting_usd_per_vcpu_month",
        Decimal("14.15"),
        "USD per reserved vCPU per month",
        "Hosting: CPU",
        "ADR-005: a teams-pool node (DigitalOcean s-4vcpu-8gb, $48 a month) over its 3.9 "
        "allocatable vCPU, plus 15 % headroom. Last known list price (2025).",
    ),
    PriceSpec(
        "hosting_usd_per_gib_month",
        Decimal("10.04"),
        "USD per reserved GiB of memory per month",
        "Hosting: memory",
        "ADR-005: the same node over its 5.5 GiB usable memory, plus 15 % headroom.",
    ),
    PriceSpec(
        "registry_usd_per_team_month",
        Decimal("0.40"),
        "USD per team per month",
        "Image registry",
        "ADR-005: DOCR Professional, $20 a month shared by 50 teams.",
    ),
    PriceSpec(
        "database_usd_per_gib_month",
        Decimal("2.40"),
        "USD per GiB of database size limit per month",
        "Team database",
        "ADR-005: the teams Postgres (db-s-4vcpu-8gb, $120 a month) shared by 50 teams at "
        "the default 1 GiB limit.",
    ),
    PriceSpec(
        "ci_usd_per_minute",
        Decimal("0.008"),
        "USD per build minute",
        "CI minutes",
        "ADR-004: a GitHub Actions Linux minute beyond the free quota. Last known list price.",
    ),
    PriceSpec(
        "ci_minutes_per_team_day",
        Decimal("90"),
        "build minutes per team per day of AI access",
        "CI usage",
        "ADR-004: about 30 pushes of about 3 minutes each. Every minute is counted as paid.",
        maximum=Decimal(100_000),
    ),
    PriceSpec(
        "design_usd_per_request",
        Decimal("0"),
        "USD per design search",
        "Design searches",
        "A slot for the design gateway (E10). Mobbin is licensed per seat (ADR-003), so a "
        "search costs nothing extra yet.",
    ),
)
SPECS: dict[str, PriceSpec] = {spec.key: spec for spec in CATALOGUE}
DEFAULT_PRICES: dict[str, Decimal] = {spec.key: spec.default for spec in CATALOGUE}


@dataclass(frozen=True)
class TeamFootprint:
    """What PathCreators provisions for one team, the quantities the prices apply to."""

    cpu: Decimal
    """Reserved vCPU (the namespace ResourceQuota's ``requests.cpu``)."""
    memory_gib: Decimal
    """Reserved memory in GiB (``requests.memory``)."""
    database_gib: Decimal
    """The most the team's database can hold before it is locked out, in GiB."""


@dataclass(frozen=True)
class Lifetime:
    """How long a team's things exist, in hours."""

    hosting_hours: float
    """From set-up (provisioning) until its app is removed after the event (D-10)."""
    database_hours: float
    """From set-up until its database is deleted after the event (D-10)."""
    ai_window_hours: float
    """While AI access is open: builds (CI) happen then."""


@dataclass(frozen=True)
class FixedCosts:
    """One team's fixed costs for one window, in US dollars."""

    hosting: Decimal
    database: Decimal
    ci: Decimal
    design: Decimal

    @property
    def total(self) -> Decimal:
        return self.hosting + self.database + self.ci + self.design

    @property
    def total_micros(self) -> int:
        """Rounded up, so the AI budget (the rest of the cap) never makes the sum exceed it."""
        return int((self.total * MICROS_PER_USD).to_integral_value(rounding=ROUND_CEILING))


def price(prices: Mapping[str, Decimal], key: str) -> Decimal:
    return prices.get(key, DEFAULT_PRICES[key])


def ci_days(window_hours: float) -> int:
    """Days of AI access, a part day counting as a whole one."""
    return max(0, math.ceil(window_hours / HOURS_PER_DAY - 1e-9))


def fixed_costs(
    prices: Mapping[str, Decimal],
    footprint: TeamFootprint,
    lifetime: Lifetime,
    *,
    design_requests: int,
    ci_setup_minutes: int = 0,
) -> FixedCosts:
    def months(hours: float) -> Decimal:
        return Decimal(str(max(0.0, hours))) / HOURS_PER_MONTH

    node_share = max(
        footprint.cpu * price(prices, "hosting_usd_per_vcpu_month"),
        footprint.memory_gib * price(prices, "hosting_usd_per_gib_month"),
    )
    hosting = (node_share + price(prices, "registry_usd_per_team_month")) * months(
        lifetime.hosting_hours
    )
    database = (
        footprint.database_gib
        * price(prices, "database_usd_per_gib_month")
        * months(lifetime.database_hours)
    )
    minutes = Decimal(ci_days(lifetime.ai_window_hours)) * price(
        prices, "ci_minutes_per_team_day"
    ) + Decimal(max(0, ci_setup_minutes))
    ci = minutes * price(prices, "ci_usd_per_minute")
    design = Decimal(max(0, design_requests)) * price(prices, "design_usd_per_request")
    return FixedCosts(hosting=hosting, database=database, ci=ci, design=design)


def ai_budget_micros(spend_cap_usd: int, fixed: FixedCosts) -> int:
    """The spend cap minus the fixed costs, never below 0 (D-06: the AI quota is cost)."""
    return max(0, spend_cap_usd * MICROS_PER_USD - fixed.total_micros)


def shortfall_micros(spend_cap_usd: int, fixed: FixedCosts, min_ai_budget_usd: int = 0) -> int:
    """How far the cap falls short of the fixed costs plus the minimum AI budget (micro-dollars;
    0 or less: it covers them)."""
    return fixed.total_micros + min_ai_budget_usd * MICROS_PER_USD - spend_cap_usd * MICROS_PER_USD


def minimum_cap_usd(fixed: FixedCosts, min_ai_budget_usd: int = 0) -> int:
    """The smallest whole-dollar cap that covers the fixed costs and the minimum AI budget."""
    return max(
        1, math.ceil((fixed.total_micros + min_ai_budget_usd * MICROS_PER_USD) / MICROS_PER_USD)
    )


def usd(value: Decimal) -> str:
    """``$1.23`` (cents, rounded up so an estimate is never shown lower than it is)."""
    cents = (value * 100).to_integral_value(rounding=ROUND_CEILING) / 100
    return f"${cents:,.2f}"


def check_cap(spend_cap_usd: int, fixed: FixedCosts, min_ai_budget_usd: int = 0) -> str | None:
    """The problem with the cap, in words an event manager can act on, or ``None``."""
    if shortfall_micros(spend_cap_usd, fixed, min_ai_budget_usd) <= 0:
        return None
    costs = f"hosting {usd(fixed.hosting)}, database {usd(fixed.database)}, CI {usd(fixed.ci)}" + (
        f", design {usd(fixed.design)}" if fixed.design else ""
    )
    minimum = f"${minimum_cap_usd(fixed, min_ai_budget_usd):,}"
    if min_ai_budget_usd and fixed.total_micros <= spend_cap_usd * MICROS_PER_USD:
        problem = (
            f"which leaves less than the ${min_ai_budget_usd:,} minimum AI budget in the "
            f"${spend_cap_usd:,} spend cap"
        )
    else:
        problem = f"which is more than the ${spend_cap_usd:,} spend cap"
    return (
        f"Each team's fixed costs come to about {usd(fixed.total)} from set-up to teardown "
        f"({costs}), {problem}. Raise the cap to at least {minimum}, or make AI access shorter."
    )


def check_precision(value: Decimal) -> str | None:
    """Why ``value`` can't be stored as it is (``Numeric(14, 6)``), or ``None``."""
    if not value.is_finite():
        return "Use a number."
    exponent = value.normalize().as_tuple().exponent
    if isinstance(exponent, int) and -exponent > PRICE_DECIMALS:
        return f"Use at most {PRICE_DECIMALS} decimal places."
    return None


# --- Kubernetes quantities ------------------------------------------------------------------

_QUANTITY = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z]*)\s*$")
_SUFFIX = {
    "": Decimal(1),
    "m": Decimal("0.001"),
    "k": Decimal(10) ** 3,
    "M": Decimal(10) ** 6,
    "G": Decimal(10) ** 9,
    "T": Decimal(10) ** 12,
    "Ki": Decimal(2) ** 10,
    "Mi": Decimal(2) ** 20,
    "Gi": Decimal(2) ** 30,
    "Ti": Decimal(2) ** 40,
}
GIB = Decimal(2) ** 30


def quantity(raw: str) -> Decimal:
    """A Kubernetes quantity (``500m``, ``2``, ``512Mi``, ``1Gi``) as a plain number."""
    match = _QUANTITY.match(str(raw))
    if not match or match.group(2) not in _SUFFIX:
        raise ValueError(f"{raw!r} is not a Kubernetes quantity")
    return Decimal(match.group(1)) * _SUFFIX[match.group(2)]
