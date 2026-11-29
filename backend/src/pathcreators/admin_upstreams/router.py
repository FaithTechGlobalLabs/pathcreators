"""``/api/admin/ai-gateway``: prices, capacity and the change log of the AI gateway's settings
(E12.S4). FaithTech admins only (event managers get 403).

* ``GET /prices``: every price row with its status (in effect, scheduled, replaced).
* ``POST /prices``: add a price from now or a later date (validated; audited). The gateways
  pick it up within a minute (``DbPriceSource``), from its ``effective_from`` on.
* ``DELETE /prices/{id}``: withdraw a price that hasn't started (marked, never deleted; 409
  ``price_in_effect`` once it has started or is within twice the gateways' price cache of
  starting).
* ``GET /capacity``: each upstream's declared limits and the pool totals event estimates use.
  Limits are changed on the upstream (``PATCH /api/admin/routing/upstreams/{name}``).
* ``GET /changes``: the audit trail of upstreams, routing policies, credentials and prices.

Errors: 422 ``invalid_price`` with ``fields``, 409 ``price_exists`` / ``price_in_effect``,
404 ``not_found``.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from redis.asyncio import Redis

from pathcreators.admin_upstreams.schemas import (
    CapacityFiguresOut,
    ChangesOut,
    PoolCapacityOut,
    PriceIn,
    PriceOut,
    UpstreamLimitsOut,
)
from pathcreators.domain import audit
from pathcreators.domain.audit.schemas import page_out
from pathcreators.domain.audit.service import list_entries
from pathcreators.domain.events.capacity import (
    SettingsCapacityProvider,
    UpstreamCapacity,
    peak_factor,
)
from pathcreators.domain.pricing.admin import (
    PriceError,
    PriceExistsError,
    PriceInEffectError,
    PriceNotFoundError,
    add_validated_price,
    status_of,
    withdraw_scheduled_price,
    withdrawal_cutoff,
)
from pathcreators.domain.pricing.models import ModelPriceRow
from pathcreators.domain.pricing.service import list_prices
from pathcreators.domain.upstreams.service import list_upstreams
from pathcreators.domain.users.roles import Role
from pathcreators.gateway.providers.health import HealthState, RedisHealthStore
from pathcreators.gateway.quota.capacity import pool_capacity
from pathcreators.security.auth.dependencies import Db, problem, require_role
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/admin/ai-gateway", tags=["ai-gateway-admin"])

Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]

CHANGE_TARGETS = ("upstream", "routing_policy", "credential", "model_price")
"""What the AI gateway settings screens change (the audit ``target_type`` of each)."""


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _refused(error: PriceError) -> HTTPException:
    if isinstance(error, PriceNotFoundError):
        return problem(status.HTTP_404_NOT_FOUND, error.code, error.message)
    detail: dict[str, Any] = {"code": error.code, "message": error.message}
    if error.field:
        detail["fields"] = {error.field: error.message}
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(error, PriceExistsError | PriceInEffectError)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(status_code=code, detail=detail)


def _price_out(row: ModelPriceRow, state: str) -> PriceOut:
    closes = row.effective_from - withdrawal_cutoff() if state == "scheduled" else None
    return PriceOut(
        id=row.id,
        model=row.model,
        upstream=row.upstream,
        effective_from=row.effective_from,
        input_usd_per_mtok=row.input_usd_per_mtok,
        output_usd_per_mtok=row.output_usd_per_mtok,
        cache_write_usd_per_mtok=row.cache_write_usd_per_mtok,
        cache_read_usd_per_mtok=row.cache_read_usd_per_mtok,
        note=row.note,
        status=state,  # status_of only returns the four values
        withdrawal_closes_at=closes,
        created_at=row.created_at,
    )


@router.get("/prices", summary="The model price table, with history", response_model=list[PriceOut])
async def read_prices(user: Admin, db: Db, response: Response) -> list[PriceOut]:
    _no_store(response)
    rows = await list_prices(db, withdrawn=True)
    states = status_of(rows)
    return [_price_out(row, states[row.id]) for row in rows]


@router.post(
    "/prices",
    summary="Add a price (from now or a later date)",
    response_model=PriceOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_price(body: PriceIn, user: Admin, db: Db, response: Response) -> PriceOut:
    _no_store(response)
    try:
        row = await add_validated_price(
            db,
            model=body.model,
            upstream=body.upstream,
            input_usd=body.input_usd_per_mtok,
            output_usd=body.output_usd_per_mtok,
            cache_write_usd=body.cache_write_usd_per_mtok,
            cache_read_usd=body.cache_read_usd_per_mtok,
            effective_from=body.effective_from,
            note=body.note,
            actor=audit.Actor.user(user.user_id),
        )
    except PriceError as error:
        raise _refused(error) from None
    await db.commit()
    await db.refresh(row)
    states = status_of(await list_prices(db))
    return _price_out(row, states.get(row.id, "scheduled"))


@router.delete(
    "/prices/{price_id}",
    summary="Withdraw a price that hasn't started yet",
    response_model=PriceOut,
)
async def delete_price(price_id: uuid.UUID, user: Admin, db: Db) -> PriceOut:
    try:
        row = await withdraw_scheduled_price(db, price_id, actor=audit.Actor.user(user.user_id))
    except PriceError as error:
        raise _refused(error) from None
    out = _price_out(row, "withdrawn")
    await db.commit()
    return out


async def _health(names: list[str]) -> dict[str, HealthState]:
    url = get_settings().redis_url
    if url is None or not names:
        return {}
    client = Redis.from_url(url.get_secret_value(), socket_timeout=1, socket_connect_timeout=1)
    try:
        return await RedisHealthStore(client, redis_retry_seconds=0).states(names)
    except Exception as error:  # informative only
        log.warning("ai_gateway_admin.health_unavailable", error=type(error).__name__)
        return {}
    finally:
        await client.aclose()


def _figures(capacity: UpstreamCapacity) -> CapacityFiguresOut:
    return CapacityFiguresOut(
        ai_tokens_per_hour=capacity.ai_tokens_per_hour,
        ai_requests_per_hour=capacity.ai_requests_per_hour,
        ai_concurrent_builders=capacity.ai_concurrent_builders,
        design_requests_per_hour=capacity.design_requests_per_hour,
        source=capacity.source,
    )


def _limit(limits: Mapping[str, int], key: str) -> int | None:
    value = limits.get(key)
    return int(value) if value is not None else None


@router.get(
    "/capacity",
    summary="Upstream limits and the capacity event estimates use",
    response_model=PoolCapacityOut,
)
async def read_capacity(user: Admin, db: Db, response: Response) -> PoolCapacityOut:
    _no_store(response)
    specs = await list_upstreams(db)
    configured = await SettingsCapacityProvider().upstream_capacity(db)
    pool = pool_capacity(specs, configured)
    health = await _health([s.name for s in specs])
    now = time.time()

    def label(name: str) -> str | None:
        state = health.get(name)
        if state is None:
            return None
        return "closed" if state.closed() else ("open" if state.is_open(now) else "half-open")

    enabled = [s for s in specs if s.enabled]
    declared = {
        "ai_tokens_per_hour": "tokens_per_minute",
        "ai_requests_per_hour": "requests_per_minute",
        "ai_concurrent_builders": "concurrency",
    }
    return PoolCapacityOut(
        upstreams=[
            UpstreamLimitsOut(
                name=s.name,
                type=s.type.value,
                enabled=s.enabled,
                tier=s.tier,
                requests_per_minute=_limit(s.limits, "requests_per_minute"),
                tokens_per_minute=_limit(s.limits, "tokens_per_minute"),
                concurrency=_limit(s.limits, "concurrency"),
                weight=_limit(s.limits, "weight"),
                health=label(s.name),
            )
            for s in specs
        ],
        pool=_figures(pool),
        configured=_figures(configured),
        from_upstreams=[
            measure for measure, key in declared.items() if any(key in s.limits for s in enabled)
        ],
        peak_factor=peak_factor(),
    )


@router.get(
    "/changes",
    summary="Who changed upstreams, routing, credentials or prices, newest first",
    response_model=ChangesOut,
)
async def read_changes(
    user: Admin,
    db: Db,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> ChangesOut:
    _no_store(response)
    entries = []
    for target in CHANGE_TARGETS:
        entries += await list_entries(db, target_type=target, limit=limit)
    entries = sorted(entries, key=lambda e: e.seq, reverse=True)[:limit]
    page = await page_out(db, entries, limit)
    return ChangesOut(entries=page.entries)
