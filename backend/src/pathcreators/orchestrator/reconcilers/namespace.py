"""Reconciler for the ``namespace`` part (PROV-01a, HOST-01, HOST-03, HOST-04).

Applies the team namespace template (``integrations.kubernetes.team_namespace``) with
server-side apply, then prunes objects the orchestrator owns there that the template no
longer renders. Before touching anything it checks the cluster-wide team policies (admission:
pods, Services, orchestrator scope) are installed as expected, or installs them when allowed
to: a team namespace without them would let a team create an ``ExternalName`` Service, so it
refuses instead.

It runs as the orchestrator's least-privilege ServiceAccount: it creates the namespace, then
(by POST) the RoleBinding that grants it ``team-admin`` there, and only then everything else.
``teardown`` deletes the namespace for a team withdrawn or rejected before the event.
"""

from __future__ import annotations

from typing import Any

import structlog

from pathcreators.integrations.kubernetes import (
    MANAGED_BY,
    MANAGED_BY_LABEL,
    KubernetesApi,
    KubernetesError,
    ObjectRef,
    get_kubernetes_api,
)
from pathcreators.integrations.kubernetes.team_namespace import (
    NAMESPACED_KINDS,
    TeamNamespaceSettings,
    render_cluster_policies,
    render_team_namespace,
)
from pathcreators.orchestrator.framework import (
    PartResult,
    ReconcileContext,
    ReconcileError,
    register,
)
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

POLICY_API = "admissionregistration.k8s.io/v1"
INSTALL_HINT = (
    "Install them once with: helm upgrade --install pathcreators-team-policies "
    "infra/helm/team-namespace --set mode=cluster"
)


def k8s_failure(action: str, exc: KubernetesError) -> ReconcileError:
    """A Kubernetes error in words for the console; 4xx other than throttling won't fix
    themselves, so they skip the automatic retries."""
    detail = exc.message or exc.reason
    return ReconcileError(
        f"The cluster refused to {action} ({exc.status} {exc.reason}): {detail}"
        if exc.status
        else f"Could not reach the cluster to {action}.",
        retryable=exc.retryable,
    )


class NamespaceReconciler:
    part = "namespace"
    title = "Hosting space"
    depends_on: tuple[str, ...] = ()

    def __init__(
        self, api: KubernetesApi | None = None, settings: TeamNamespaceSettings | None = None
    ) -> None:
        self._api = api
        self.settings = settings or get_settings(TeamNamespaceSettings)

    @property
    def api(self) -> KubernetesApi:
        if self._api is None:
            self._api = get_kubernetes_api()
        return self._api

    async def ensure_cluster_policies(self) -> None:
        """Refuse to build a team namespace unless the admission policies are installed as
        expected: the right namespace selector, and bindings that deny (not just warn)."""
        expected = {ObjectRef.of(o): o for o in render_cluster_policies(self.settings)}
        if self.settings.team_namespace_manage_cluster_policies:
            for obj in expected.values():
                try:
                    await self.api.apply(obj)
                except KubernetesError as exc:
                    raise k8s_failure(f"install {ObjectRef.of(obj)}", exc) from None
            return
        problems: list[str] = []
        for ref, want in expected.items():
            try:
                found = await self.api.get(ref)
            except KubernetesError as exc:
                raise k8s_failure("read the team policies", exc) from None
            if found is None:
                problems.append(f"{ref.kind} {ref.name} is missing")
            elif ref.kind == "ValidatingAdmissionPolicyBinding":
                spec = found.get("spec") or {}
                if spec.get("policyName") != ref.name or "Deny" not in (
                    spec.get("validationActions") or []
                ):
                    problems.append(f"{ref.kind} {ref.name} does not deny")
            else:
                got = found.get("spec") or {}
                wanted = want["spec"]
                # The API server fills an absent selector in as {}.
                have_selector = (got.get("matchConstraints") or {}).get("namespaceSelector") or {}
                want_selector = wanted["matchConstraints"].get("namespaceSelector") or {}
                if have_selector != want_selector:
                    problems.append(f"{ref.kind} {ref.name} covers the wrong namespaces")
                if wanted.get("matchConditions") and got.get("matchConditions") != wanted.get(
                    "matchConditions"
                ):
                    problems.append(f"{ref.kind} {ref.name} watches the wrong account")
        if problems:
            raise ReconcileError(
                "The cluster's team policies aren't installed as expected ("
                + "; ".join(problems)
                + "). "
                + INSTALL_HINT,
                retryable=False,
            )

    async def reconcile(self, ctx: ReconcileContext) -> PartResult:
        spec = ctx.spec
        await self.ensure_cluster_policies()
        try:
            current = await self.api.get(ObjectRef("v1", "Namespace", spec.namespace))
        except KubernetesError as exc:
            raise k8s_failure("read the namespace", exc) from None
        if current and current.get("status", {}).get("phase") == "Terminating":
            raise ReconcileError("The team's old hosting space is still being deleted.")

        objects = render_team_namespace(
            self.settings,
            namespace=spec.namespace,
            team_id=spec.team_id,
            event_id=spec.event_id,
            database_name=spec.database_name,
        )
        namespace, binding, rest = objects[0], objects[1], objects[2:]
        try:
            await self.api.apply(namespace)
            # The orchestrator can create RoleBindings but patch nothing in a new namespace
            # until this binding exists, so it is created (POST), not applied.
            if not await self.api.create(binding):
                await self.api.apply(binding)
        except KubernetesError as exc:
            raise k8s_failure(f"create the namespace {spec.namespace}", exc) from None
        for obj in rest:
            try:
                await self.api.apply(obj)
            except KubernetesError as exc:
                raise k8s_failure(f"create {ObjectRef.of(obj)}", exc) from None
        pruned = await self._prune(spec.namespace, objects)
        return PartResult(
            details={
                "namespace": spec.namespace,
                "objects": len(objects),
                "deploy_service_account": "deploy",
                **({"pruned": pruned} if pruned else {}),
            }
        )

    async def teardown(self, ctx: ReconcileContext) -> None:
        """Delete the team's namespace (and with it everything in it). Already gone is fine;
        Kubernetes finishes the deletion in the background."""
        try:
            await self.api.delete(ObjectRef("v1", "Namespace", ctx.spec.namespace))
        except KubernetesError as exc:
            raise k8s_failure(f"delete the namespace {ctx.spec.namespace}", exc) from None

    async def _prune(self, namespace: str, wanted: list[dict[str, Any]]) -> list[str]:
        keep = {(o["kind"], o["metadata"]["name"]) for o in wanted}
        removed: list[str] = []
        for api_version, kind in NAMESPACED_KINDS:
            try:
                found = await self.api.list_objects(
                    api_version,
                    kind,
                    namespace=namespace,
                    labels=f"{MANAGED_BY_LABEL}={MANAGED_BY}",
                )
                for obj in found:
                    name = obj["metadata"]["name"]
                    if (kind, name) not in keep:
                        await self.api.delete(ObjectRef(api_version, kind, name, namespace))
                        removed.append(f"{kind}/{name}")
            except KubernetesError as exc:
                raise k8s_failure(f"tidy up old {kind} objects", exc) from None
        if removed:
            log.info("namespace.pruned", namespace=namespace, objects=removed)
        return removed


register(NamespaceReconciler)
