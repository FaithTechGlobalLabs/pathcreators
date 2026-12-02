"""/api/admin/routing: upstreams, routing policies, capability tests and usage per upstream
(GW-12 … GW-15, C-12, E06.S7).

* Upstreams (FaithTech admins): list (with live health from Redis and the latest capability
  test), add, change, remove. Credentials are named, never sent: values stay in the
  write-only credential store (``/api/admin/credentials``).
* Routing policy per event: admins change it; admins and the event's managers read it, with
  the "effective" view of which upstream serves the event, in which tier, or why not.
* ``GET /events/{event_id}/usage``: requests per upstream and the latest requests with the
  upstream that served each (admins and the event's managers: the console).

Every change is audited and bumps the routing version, so gateways apply it within about a
second (``gateway/providers/routing.py``), and within a minute even without Redis. Errors:
422 ``invalid_upstream`` / ``invalid_policy`` with ``fields``, 409 ``upstream_name_taken``,
409 ``capability_test_required``, 409 ``upstream_in_use``, 404 ``not_found``.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.upstreams.models import CapabilityTestRow, Upstream
from pathcreators.domain.upstreams.routing import (
    CapabilityStatus,
    CapabilityTestRequiredError,
    PolicyError,
    capability_status,
    cleared_providers,
    delete_policy,
    get_policy_row,
    policy_of,
    put_policy,
)
from pathcreators.domain.upstreams.schemas import (
    CapabilityOut,
    CapabilityRunOut,
    EffectiveUpstreamOut,
    HealthOut,
    PolicyIn,
    PolicyOut,
    UpstreamIn,
    UpstreamOut,
    UpstreamPatch,
)
from pathcreators.domain.upstreams.service import (
    UpstreamNotFoundError,
    delete_upstream,
    get_upstream,
    register_upstream,
    update_upstream,
)
from pathcreators.domain.upstreams.spec import UpstreamType
from pathcreators.domain.users.roles import Role
from pathcreators.gateway.metering.views import EventRoutingUsageOut, event_routing_usage
from pathcreators.gateway.providers.health import HealthState, RedisHealthStore, status_label
from pathcreators.gateway.providers.routing import bump_routing_version
from pathcreators.gateway.providers.settings import GatewayProviderSettings
from pathcreators.security.auth.dependencies import Db, problem, require_event_role, require_role
from pathcreators.security.auth.roles import Principal
from pathcreators.security.credentials.models import OrgCredential
from pathcreators.settings import Environment, get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/admin/routing", tags=["routing"])

Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]
Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]

CREDENTIAL_KIND = {
    UpstreamType.ANTHROPIC_API: "anthropic_api_key",
    UpstreamType.CLOUD_CLAUDE: "cloud_credential",
    UpstreamType.OTHER_PROVIDER: "provider_api_key",
}


def _accept_mock() -> bool:
    return get_settings().environment not in (Environment.STAGING, Environment.PRODUCTION)


def _redis_url() -> str | None:
    url = get_settings().redis_url
    return url.get_secret_value() if url is not None else None


async def _changed() -> None:
    """Tell the gateways to reload routing data now."""
    await bump_routing_version(_redis_url())


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _invalid(code: str, message: str, field: str = "") -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    if field:
        detail["fields"] = {field: message}
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _error_field(error: Exception) -> str:
    """The field a refusal is about: named by the spec's own error, else read from it."""
    field = getattr(error, "field", None)
    return field if isinstance(field, str) else _field_of(str(error))


def _field_of(message: str) -> str:
    for name in ("settings", "base_url", "tier", "capabilit", "limit", "name", "type", "model"):
        if name in message:
            return {"capabilit": "capabilities", "limit": "limits", "model": "models"}.get(
                name, name
            )
    return ""


async def _credential_id(db: Db, name: str | None, upstream_type: UpstreamType) -> uuid.UUID | None:
    if not name:
        return None
    row = (
        await db.execute(select(OrgCredential).where(OrgCredential.name == name))
    ).scalar_one_or_none()
    if row is None:
        raise _invalid(
            "invalid_upstream",
            f"There's no stored credential named {name}. Add it under AI gateway settings, "
            "Keys, first.",
            "credential",
        )
    expected = CREDENTIAL_KIND[upstream_type]
    if row.kind != expected:
        raise _invalid(
            "invalid_upstream",
            f"{name} is stored as {row.kind}; a {upstream_type.value} upstream needs a "
            f"{expected} credential.",
            "credential",
        )
    if row.retired_at is not None:
        raise _invalid(
            "invalid_upstream",
            f"{name} is retired. Restore it under AI gateway settings, Keys, or pick another key.",
            "credential",
        )
    return row.id


async def _refuse_retired_key(db: Db, credential_id: uuid.UUID | None) -> None:
    """An enabled upstream may not use a retired credential (E12.S4)."""
    if credential_id is None:
        return
    row = await db.get(OrgCredential, credential_id)
    if row is not None and row.retired_at is not None:
        raise _invalid(
            "invalid_upstream",
            f"Its key {row.name} is retired. Restore the key or pick another one first.",
            "enabled",
        )


async def _health(names: list[str]) -> dict[str, HealthState]:
    url = _redis_url()
    if not url or not names:
        return {}
    client = Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)
    try:
        return await RedisHealthStore(client, redis_retry_seconds=0).states(names)
    except Exception as error:  # health is informative only
        log.warning("routing.health_unavailable", error=type(error).__name__)
        return {}
    finally:
        await client.aclose()


def _health_out(state: HealthState | None, now: float) -> HealthOut | None:
    label = status_label(state, now)
    if state is None or label is None:
        return None
    return HealthOut(
        state=label, failures=state.failures, last_error=state.last_error, served=state.served
    )


def _capability_out(found: CapabilityStatus | None) -> CapabilityOut | None:
    if found is None:
        return None
    return CapabilityOut(
        passed=found.passed,
        current=found.current,
        counts=found.clears and (_accept_mock() or found.task == "real"),
        task=found.task,
        ran_at=found.ran_at,
        served_model=found.served_model,
        claude_code_version=found.claude_code_version,
        results=dict(found.results),
    )


async def _out(db: Db, rows: list[Upstream]) -> list[UpstreamOut]:
    import time

    credentials = {
        c.id: c.name for c in (await db.execute(select(OrgCredential.id, OrgCredential.name))).all()
    }
    tests = await capability_status(db)
    health = await _health([r.name for r in rows])
    now = time.time()
    out = []
    for row in rows:
        spec = row.spec()
        out.append(
            UpstreamOut(
                id=row.id,
                name=spec.name,
                type=spec.type.value,
                provider=spec.provider,
                base_url=spec.base_url,
                credential=credentials.get(spec.credential_id) if spec.credential_id else None,
                enabled=spec.enabled,
                tier=spec.tier,
                models=list(spec.models),
                model_map=dict(spec.model_map),
                capabilities=spec.capabilities.to_dict(),
                level=spec.capabilities.level(),
                limits=dict(spec.limits),
                settings=dict(spec.settings),
                health=_health_out(health.get(spec.name), now),
                capability=_capability_out(tests.get(spec.name)),
            )
        )
    return out


@router.get("/upstreams", summary="Upstreams of the AI gateway", response_model=list[UpstreamOut])
async def read_upstreams(user: Admin, db: Db, response: Response) -> list[UpstreamOut]:
    _no_store(response)
    rows = list(
        (await db.execute(select(Upstream).order_by(Upstream.tier, Upstream.name))).scalars()
    )
    return await _out(db, rows)


@router.post(
    "/upstreams",
    summary="Add an upstream",
    response_model=UpstreamOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_upstream(body: UpstreamIn, user: Admin, db: Db, response: Response) -> UpstreamOut:
    _no_store(response)
    from pathcreators.domain.upstreams.spec import parse_upstream_type

    try:
        upstream_type = parse_upstream_type(body.type)
    except ValueError as error:  # subscription and unknown types (ADR-010)
        raise _invalid("invalid_upstream", str(error), "type") from None
    credential_id = await _credential_id(db, body.credential, upstream_type)
    exists = (await db.execute(select(Upstream.id).where(Upstream.name == body.name))).first()
    if exists:
        raise problem(
            status.HTTP_409_CONFLICT,
            "upstream_name_taken",
            f"An upstream named {body.name} already exists.",
        )
    try:
        row = await register_upstream(
            db,
            name=body.name,
            type=upstream_type.value,
            base_url=body.base_url,
            credential_id=credential_id,
            tier=body.tier,
            models=body.models,
            model_map=body.model_map,
            capabilities=body.capabilities,
            limits=body.limits,
            settings=body.settings,
            enabled=body.enabled,
            actor=audit.Actor.user(user.user_id),
        )
    except (ValueError, TypeError) as error:
        raise _invalid("invalid_upstream", str(error), _error_field(error)) from None
    await db.commit()
    await _changed()
    return (await _out(db, [row]))[0]


@router.patch("/upstreams/{name}", summary="Change an upstream", response_model=UpstreamOut)
async def change_upstream(
    name: str, body: UpstreamPatch, user: Admin, db: Db, response: Response
) -> UpstreamOut:
    _no_store(response)
    try:
        row = await get_upstream(db, name)
    except UpstreamNotFoundError:
        raise problem(404, "not_found", f"There's no upstream named {name}.") from None
    changes: dict[str, Any] = body.model_dump(exclude_unset=True)
    if "credential" in changes:
        changes["credential_id"] = await _credential_id(
            db, changes.pop("credential"), row.spec().type
        )
    if changes.get("enabled", row.enabled) and "credential_id" not in changes:
        await _refuse_retired_key(db, row.credential_id)
    try:
        row = await update_upstream(db, name, changes, actor=audit.Actor.user(user.user_id))
    except (ValueError, TypeError) as error:
        raise _invalid("invalid_upstream", str(error), _error_field(error)) from None
    await db.commit()
    await _changed()
    return (await _out(db, [row]))[0]


@router.delete(
    "/upstreams/{name}", summary="Remove an upstream", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_upstream(name: str, user: Admin, db: Db) -> Response:
    try:
        await delete_upstream(db, name, actor=audit.Actor.user(user.user_id))
        await db.commit()
    except UpstreamNotFoundError:
        raise problem(404, "not_found", f"There's no upstream named {name}.") from None
    except IntegrityError:
        await db.rollback()
        raise problem(
            409, "upstream_in_use", f"{name} is still referenced. Disable it instead."
        ) from None
    await _changed()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/upstreams/{name}/capability-tests",
    summary="Capability test runs of an upstream (GW-15), newest first",
    response_model=list[CapabilityRunOut],
)
async def read_capability_tests(name: str, user: Admin, db: Db) -> list[CapabilityRunOut]:
    try:
        row = await get_upstream(db, name)
    except UpstreamNotFoundError:
        raise problem(404, "not_found", f"There's no upstream named {name}.") from None
    fingerprint = row.spec().fingerprint()
    runs = (
        await db.execute(
            select(CapabilityTestRow)
            .where(CapabilityTestRow.upstream_id == row.id)
            .order_by(CapabilityTestRow.ran_at.desc())
            .limit(50)
        )
    ).scalars()
    return [
        CapabilityRunOut(
            ran_at=r.ran_at,
            passed=r.passed,
            current=r.fingerprint == fingerprint,
            task=r.task,
            served_model=r.served_model,
            claude_code_version=r.claude_code_version,
            results=r.results,
        )
        for r in runs
    ]


async def _event_or_404(db: Db, event_id: uuid.UUID) -> Event:
    event = await db.get(Event, event_id)
    if event is None:
        raise problem(404, "not_found", "We can't find that event.")
    return event


async def _policy_out(db: Db, event_id: uuid.UUID) -> PolicyOut:
    row = await get_policy_row(db, event_id)
    defaults = get_settings(GatewayProviderSettings).policy()
    policy = policy_of(row, defaults, await cleared_providers(db, accept_mock=_accept_mock()))
    specs = [
        u.spec()
        for u in (
            await db.execute(select(Upstream).order_by(Upstream.tier, Upstream.name))
        ).scalars()
    ]
    groups = policy.tier_groups([s for s in specs if s.enabled])
    position = {s.name: i + 1 for i, group in enumerate(groups) for s in group}
    effective = []
    for spec in specs:
        reason = "disabled" if not spec.enabled else (policy.refusal(spec) or "")
        effective.append(
            EffectiveUpstreamOut(
                upstream=spec.name,
                type=spec.type.value,
                tier=position.get(spec.name),
                serves=not reason,
                reason=reason,
            )
        )
    return PolicyOut(
        event_id=event_id,
        custom=row is not None,
        tiers=[list(t) for t in policy.tiers],
        allowed_models=list(policy.allowed_models),
        default_model=policy.default_model,
        allowed_types=sorted(t.value for t in policy.allowed_types),
        effective=effective,
    )


@router.get(
    "/events/{event_id}/policy",
    summary="An event's routing policy and which upstreams serve it",
    response_model=PolicyOut,
)
async def read_policy(event_id: uuid.UUID, user: Manager, db: Db) -> PolicyOut:
    await _event_or_404(db, event_id)
    return await _policy_out(db, event_id)


@router.put(
    "/events/{event_id}/policy", summary="Set an event's routing policy", response_model=PolicyOut
)
async def write_policy(event_id: uuid.UUID, body: PolicyIn, user: Admin, db: Db) -> PolicyOut:
    await _event_or_404(db, event_id)
    try:
        await put_policy(
            db,
            event_id,
            tiers=body.tiers,
            allowed_models=body.allowed_models,
            default_model=body.default_model,
            allowed_types=body.allowed_types,
            accept_mock=_accept_mock(),
            actor=audit.Actor.user(user.user_id),
        )
    except CapabilityTestRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "capability_test_required",
                "message": str(error),
                "upstreams": error.names,
            },
        ) from None
    except PolicyError as error:
        raise _invalid("invalid_policy", str(error), error.field) from None
    except ValueError as error:  # an unsupported upstream type (ADR-010)
        raise _invalid("invalid_policy", str(error), "allowed_types") from None
    await db.commit()
    await _changed()
    return await _policy_out(db, event_id)


@router.delete(
    "/events/{event_id}/policy",
    summary="Go back to the default routing policy",
    response_model=PolicyOut,
)
async def reset_policy(event_id: uuid.UUID, user: Admin, db: Db) -> PolicyOut:
    await _event_or_404(db, event_id)
    if await delete_policy(db, event_id, actor=audit.Actor.user(user.user_id)):
        await db.commit()
        await _changed()
    return await _policy_out(db, event_id)


@router.get(
    "/events/{event_id}/usage",
    summary="Usage per upstream and the latest requests with the upstream that served each",
    response_model=EventRoutingUsageOut,
)
async def read_event_usage(
    event_id: uuid.UUID,
    user: Manager,
    db: Db,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EventRoutingUsageOut:
    _no_store(response)
    await _event_or_404(db, event_id)
    return await event_routing_usage(db, event_id, limit=limit)
