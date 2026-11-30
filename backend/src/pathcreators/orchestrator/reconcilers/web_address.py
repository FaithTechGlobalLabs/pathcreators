"""Reconciler for the ``web_address`` part (HOST-02, ADR-005 "URL and TLS", E07.S4).

Gives the team its public address ``https://<team>.<event slug>.apps.<zone>`` with a valid
certificate, before anything is deployed:

1. **Claim the hostname.** The event part is the event's unique slug (``events.slug``). The
   team part is the team name as a DNS label; if another team of the event already has it, the
   next free ``-2``, ``-3``… The claim is the environment's ``app_host``, unique per event in
   the database, so two teams claiming at once can't both get one. It is kept across retries,
   and it is the repository's ``PC_APP_HOST``.
2. **The event's TLS entry point**, shared by its teams (idempotent, so whichever team comes
   first makes it): a wildcard ``Certificate`` for ``*.<event slug>.apps.<zone>`` and a
   ``Gateway`` of the shared GatewayClass, in the shared Gateway's namespace
   (``deployments.routes.render_event_listener``). Envoy Gateway merges it onto the shared
   Envoy fleet and load balancer. The listeners admission policy admits exactly this shape and
   nothing else there.
3. **The team's route**: HTTPRoute ``web`` in the team namespace, for its hostname, to Service
   ``web:80``. The namespace already carries ``pathcreators.io/team-routes=allowed`` and its
   event label, which the listener requires.
4. **Wait for the event's Gateway** to accept and program its listener (which needs the
   certificate) and to accept the route. Only then is the URL recorded
   (``team_environments.app_url``) and the part succeeded. Still pending after
   ``deployments_listener_wait_seconds``: the attempt fails and is retried. Refused (an unknown
   GatewayClass, a hostname conflict, the route not allowed): the part fails with the reason,
   without retrying, because a person has to fix it.

``teardown`` deletes the route and gives the hostname back. The event's listener stays: other
teams use it, and the event's close (E13) removes it.

Runs as the orchestrator's least-privilege ServiceAccount: HTTPRoutes through its
``team-admin`` binding in team namespaces; the per-event Gateways and Certificates through the
``orchestrator-listeners`` Role (get, create, patch) in the shared Gateway's namespace.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import structlog
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from pathcreators.db.session import Database
from pathcreators.deployments.routes import (
    GATEWAY_GROUP,
    ROUTE_NAME,
    SECTION,
    listener_name,
    public_url,
    render_event_listener,
    render_team_route,
    team_host,
)
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.domain.events.models import Event
from pathcreators.integrations.kubernetes import (
    KubernetesApi,
    KubernetesError,
    ObjectRef,
    get_kubernetes_api,
)
from pathcreators.integrations.kubernetes.team_namespace import TeamNamespaceSettings
from pathcreators.orchestrator.framework import (
    PartResult,
    ReconcileContext,
    ReconcileError,
    register,
)
from pathcreators.orchestrator.reconcilers.namespace import k8s_failure
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.orchestrator.state.names import slug
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

API = f"{GATEWAY_GROUP}/v1"
MAX_LABEL_TRIES = 50
TEAM_LABEL_LENGTH = 30


# --- what the Gateway says --------------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    state: str
    """``ready``, ``pending`` (look again later) or ``refused`` (a person has to act)."""
    reason: str = ""


def _current(conditions: list[dict[str, Any]], generation: Any) -> dict[str, dict[str, Any]]:
    """Conditions by type, only those about this version of the object."""
    return {
        c.get("type", ""): c
        for c in conditions or []
        if generation is None or c.get("observedGeneration") in (None, generation)
    }


def listener_verdict(gateway: dict[str, Any] | None) -> Verdict:
    """The Gateway controller's view of the event's Gateway and its ``https`` listener."""
    if not gateway:
        return Verdict("pending", "the listener isn't there yet")
    generation = (gateway.get("metadata") or {}).get("generation")
    status = gateway.get("status") or {}
    top = _current(status.get("conditions") or [], generation)
    accepted = top.get("Accepted")
    if accepted is not None and accepted.get("status") == "False":
        return Verdict("refused", str(accepted.get("reason") or "NotAccepted"))
    entry = next((e for e in status.get("listeners") or [] if e.get("name") == SECTION), None)
    if entry is None:
        return Verdict("pending", "the Gateway hasn't looked at the listener yet")
    conds = _current(entry.get("conditions") or [], generation)
    conflicted = conds.get("Conflicted")
    if conflicted is not None and conflicted.get("status") == "True":
        return Verdict("refused", f"Conflicted: {conflicted.get('reason') or 'hostname'}")
    accepted = conds.get("Accepted")
    if accepted is not None and accepted.get("status") == "False":
        return Verdict("refused", str(accepted.get("reason") or "NotAccepted"))
    refs = conds.get("ResolvedRefs")
    if refs is not None and refs.get("status") == "False":
        # Usually the certificate is still being issued.
        return Verdict("pending", f"waiting for the certificate ({refs.get('reason')})")
    programmed = conds.get("Programmed")
    if (
        accepted is not None
        and accepted.get("status") == "True"
        and (programmed is not None and programmed.get("status") == "True")
    ):
        return Verdict("ready")
    return Verdict("pending", "the Gateway is still programming the listener")


def route_verdict(route: dict[str, Any] | None, listener: str, namespace: str) -> Verdict:
    """Whether the Gateway accepted the team's route on the event's listener. A missing Service
    (nothing deployed yet) doesn't matter: the route is accepted, its backend comes later."""
    if not route:
        return Verdict("pending", "the route isn't there yet")
    generation = (route.get("metadata") or {}).get("generation")
    for parent in (route.get("status") or {}).get("parents") or []:
        ref = parent.get("parentRef") or {}
        if ref.get("name") != listener or ref.get("namespace", namespace) != namespace:
            continue
        accepted = _current(parent.get("conditions") or [], generation).get("Accepted")
        if accepted is None:
            break
        if accepted.get("status") == "True":
            return Verdict("ready")
        return Verdict("refused", f"route {accepted.get('reason') or 'NotAccepted'}")
    return Verdict("pending", "the Gateway hasn't looked at the route yet")


# --- where the claim is kept ------------------------------------------------------------------


class AddressBook(Protocol):
    async def event_slug(self, event_id: uuid.UUID) -> str: ...

    async def claim(
        self, environment_id: uuid.UUID, event_id: uuid.UUID, candidates: list[str]
    ) -> str:
        """The environment's hostname: the one it has if it is still a candidate, else the
        first candidate no other environment of the event has."""

    async def set_url(self, environment_id: uuid.UUID, url: str | None) -> None: ...

    async def release(self, environment_id: uuid.UUID) -> None: ...


class DatabaseAddressBook:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def event_slug(self, event_id: uuid.UUID) -> str:
        async with self.database.session() as db:
            found = await db.scalar(select(Event.slug).where(Event.id == event_id))
        if not found:
            raise ReconcileError("The team's event is gone.", retryable=False)
        return str(found)

    async def claim(
        self, environment_id: uuid.UUID, event_id: uuid.UUID, candidates: list[str]
    ) -> str:
        async with self.database.session() as db:
            current = await db.scalar(
                select(TeamEnvironment.app_host).where(TeamEnvironment.id == environment_id)
            )
            if current in candidates:
                return str(current)
            for host in candidates:
                try:
                    # The unique (event_id, app_host) index decides between two claims at once.
                    await db.execute(
                        update(TeamEnvironment)
                        .where(TeamEnvironment.id == environment_id)
                        .values(app_host=host, app_url=None)
                    )
                    await db.commit()
                    return host
                except IntegrityError:
                    await db.rollback()
        raise ReconcileError(
            "Too many teams at this event have a name like this one. Rename the team, then "
            "retry this part.",
            retryable=False,
        )

    async def set_url(self, environment_id: uuid.UUID, url: str | None) -> None:
        async with self.database.session() as db:
            await db.execute(
                update(TeamEnvironment)
                .where(TeamEnvironment.id == environment_id)
                .values(app_url=url)
            )
            await db.commit()

    async def release(self, environment_id: uuid.UUID) -> None:
        async with self.database.session() as db:
            await db.execute(
                update(TeamEnvironment)
                .where(TeamEnvironment.id == environment_id)
                .values(app_host=None, app_url=None)
            )
            await db.commit()


def candidates(team_name: str, event_slug: str, apps_domain: str) -> list[str]:
    base = slug(team_name, TEAM_LABEL_LENGTH) or "team"
    labels = [base] + [f"{base}-{n}" for n in range(2, MAX_LABEL_TRIES + 1)]
    return [team_host(label, event_slug, apps_domain) for label in labels]


# --- the part ---------------------------------------------------------------------------------


class WebAddressReconciler:
    part = "web_address"
    title = "Web address"
    depends_on: tuple[str, ...] = ("namespace",)

    def __init__(
        self,
        api: KubernetesApi | None = None,
        settings: DeploymentSettings | None = None,
        namespace_settings: TeamNamespaceSettings | None = None,
        *,
        book: AddressBook | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        poll_seconds: float = 1.0,
    ) -> None:
        self._api = api
        self.settings = settings or get_settings(DeploymentSettings)
        self.namespace_settings = namespace_settings or get_settings(TeamNamespaceSettings)
        self._book = book
        self._sleep = sleep
        self._clock = clock
        self._poll = poll_seconds

    @property
    def api(self) -> KubernetesApi:
        if self._api is None:
            self._api = get_kubernetes_api()
        return self._api

    def book(self, ctx: ReconcileContext) -> AddressBook:
        if self._book is not None:
            return self._book
        if ctx.database is None:  # pragma: no cover - the engine always passes it
            raise ReconcileError("The web address part needs the platform database.")
        return DatabaseAddressBook(ctx.database)

    async def reconcile(self, ctx: ReconcileContext) -> PartResult:
        spec = ctx.spec
        ns = self.namespace_settings
        gateway_ns = ns.team_namespace_listener_namespace
        book = self.book(ctx)
        event_slug = await book.event_slug(spec.event_id)
        host = await book.claim(
            spec.environment_id,
            spec.event_id,
            candidates(spec.team_name, event_slug, ns.team_namespace_apps_domain),
        )
        listener = listener_name(ns.team_namespace_listener_prefix, spec.event_id)

        for obj in render_event_listener(
            namespace=gateway_ns,
            gateway_class=ns.team_namespace_gateway_class,
            issuer=self.settings.deployments_cluster_issuer,
            prefix=ns.team_namespace_listener_prefix,
            event_id=spec.event_id,
            event_slug=event_slug,
            apps_domain=ns.team_namespace_apps_domain,
        ):
            try:
                await self.api.apply(obj)
            except KubernetesError as exc:
                raise k8s_failure(
                    f"set up the event's address ({ObjectRef.of(obj)})", exc
                ) from None
        route = render_team_route(
            namespace=spec.namespace, host=host, listener_namespace=gateway_ns, listener=listener
        )
        try:
            await self.api.apply(route)
        except KubernetesError as exc:
            raise k8s_failure(f"create the team's route in {spec.namespace}", exc) from None

        verdict = await self._wait(gateway_ns, listener, spec.namespace)
        if verdict.state == "refused":
            raise ReconcileError(self._refusal(verdict.reason, gateway_ns), retryable=False)
        if verdict.state != "ready":
            raise ReconcileError(
                f"The team's address {host} isn't served yet: {verdict.reason}. Trying again "
                "shortly.",
                retryable=True,
            )
        url = public_url(host, self.settings.deployments_apps_public_port)
        await book.set_url(spec.environment_id, url)
        log.info("web_address.ready", team_id=str(spec.team_id), host=host)
        return PartResult(
            details={"host": host, "url": url, "listener": f"{gateway_ns}/{listener}"}
        )

    async def _wait(self, gateway_ns: str, listener: str, team_ns: str) -> Verdict:
        deadline = self._clock() + self.settings.deployments_listener_wait_seconds
        while True:
            try:
                found = await self.api.get(ObjectRef(API, "Gateway", listener, gateway_ns))
                verdict = listener_verdict(found)
                if verdict.state == "ready":
                    route = await self.api.get(ObjectRef(API, "HTTPRoute", ROUTE_NAME, team_ns))
                    verdict = route_verdict(route, listener, gateway_ns)
            except KubernetesError as exc:
                raise k8s_failure("read the address's status", exc) from None
            if verdict.state != "pending" or self._clock() >= deadline:
                return verdict
            await self._sleep(self._poll)

    def _refusal(self, reason: str, gateway_ns: str) -> str:
        if reason.startswith("route "):
            return f"The Gateway refused the team's address ({reason}). Retry once it's fixed."
        if reason.startswith("Conflicted"):
            return (
                f"Another Gateway listener in {gateway_ns} already serves this event's "
                f"hostnames ({reason}). An operator needs to remove the duplicate; then retry "
                "this part."
            )
        gateway_class = self.namespace_settings.team_namespace_gateway_class
        return (
            f"The event's Gateway in {gateway_ns} wasn't accepted ({reason}). Its GatewayClass "
            f"{gateway_class} must exist and merge Gateways onto the shared Envoy fleet "
            "(mergeGateways, platform-gateway chart); then retry this part."
        )

    async def teardown(self, ctx: ReconcileContext) -> None:
        ref = ObjectRef(API, "HTTPRoute", ROUTE_NAME, ctx.spec.namespace)
        try:
            await self.api.delete(ref)
        except KubernetesError as exc:
            if not exc.not_found:
                raise k8s_failure(f"delete the team's route in {ctx.spec.namespace}", exc) from None
        await self.book(ctx).release(ctx.spec.environment_id)


register(WebAddressReconciler)
