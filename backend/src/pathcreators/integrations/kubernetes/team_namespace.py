"""The objects of one team's namespace, and the cluster-wide rules for every team namespace.

This is the template from ADR-005 (proven by spike E02.S3), promoted to code. The same objects
are packaged as the Helm chart ``infra/helm/team-namespace`` (for operators, and for the
one-time install of the cluster-wide objects). ``tests/unit/orchestrator/test_team_namespace.py``
renders the chart with ``helm template`` and fails if it and this module ever disagree, so the
chart and the orchestrator can't drift apart.

Per team (``render_team_namespace``):

* the Namespace: labels for event and team (HOST-01), ``pathcreators.io/team-routes=allowed``
  for the shared Gateway's apps listener (ADR-012), Pod Security ``restricted``, and the
  annotation ``pathcreators.io/db`` naming the team's database. Never the
  ``pathcreators.io/monitoring`` label (observability.md);
* ResourceQuota and LimitRange (sizes are settings, NFR-07): no LoadBalancers, NodePorts or
  volumes;
* NetworkPolicies (HOST-03): deny all, then only the Envoy proxies in, the namespace itself,
  DNS, the teams database on its port, and the public internet on 80/443 *except* private,
  CGNAT and link-local ranges, so no other team, no platform service, no node (kubelet), no
  Kubernetes API and no cloud metadata endpoint;
* ServiceAccounts ``default`` and ``deploy`` with ``automountServiceAccountToken: false``;
* RoleBinding ``pathcreators-orchestrator``: the orchestrator's rights *in this namespace*
  (ClusterRole ``…team-admin``), created first;
* RoleBinding ``deploy`` (HOST-04): the deploy identity gets ClusterRole ``…team-deploy``
  here only: Deployments, Services, ConfigMaps, Pods (read, delete), logs and events. No
  Secrets, exec, RBAC, routes, quotas or policies.

Cluster-wide, once per cluster (``render_cluster_policies``, ``render_cluster_rbac``):

* ValidatingAdmissionPolicy ``…pods``: team workloads must select the teams node pool, may
  not turn ``automountServiceAccountToken`` on, and may not mount a ``serviceAccountToken``
  through a projected volume (F-09): no pod in a team namespace holds a Kubernetes API token;
* ValidatingAdmissionPolicy ``…services``: no ``ExternalName`` Services and no
  ``externalIPs`` in team namespaces (they would lead out of the namespace, CVE-2020-8554);
* ValidatingAdmissionPolicy ``…orchestrator-scope``: the orchestrator's ServiceAccount may
  write only in team namespaces, may only create namespaces labelled as one, and may never
  relabel another namespace into one. A namespace it writes must keep Pod Security
  ``enforce=restricted`` (version ``latest``), and a RoleBinding it writes may only bind
  ``…team-deploy`` to that namespace's own ``deploy`` ServiceAccount or ``…team-admin`` to the
  orchestrator itself (F-06: a compromised worker can't relabel a namespace ``privileged`` or
  bind a role to itself). Admission applies even where RBAC would allow;
* least-privilege RBAC for the orchestrator. Cluster-wide it may only manage namespaces,
  create RoleBindings, and ``bind`` exactly the two ClusterRoles above. Everything else it
  does in a team namespace comes from the ``team-admin`` binding it creates there (including
  the team's HTTPRoute, E07.S4), and the scope policy keeps that binding from being created
  anywhere else;
* one Role in the shared Gateway's namespace (``…orchestrator-listeners``, E07.S4): get,
  create and patch each event's Gateway and wildcard Certificate (ADR-005 "URL and
  TLS"). The scope policy allows exactly those two kinds there and nothing else outside team
  namespaces;
* ValidatingAdmissionPolicy ``…orchestrator-listeners``, with its parameters in a ConfigMap of
  the same name in the Gateway's namespace: those writes must be per-event listeners by name
  (the listener prefix, so never the shared Gateway or the platform's own certificates), for
  exactly ``*.<event slug>.<apps domain>``, stored in ``<name>-tls``, of the shared
  GatewayClass with one HTTPS listener and nothing else, admitting only that event's team
  namespaces, from an allowed ClusterIssuer.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from pathcreators.integrations.kubernetes.api import MANAGED_BY, MANAGED_BY_LABEL, Manifest
from pathcreators.settings import ModuleSettings

PRIVATE_RANGES = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "169.254.0.0/16",
]
DB_SECRET_NAME = "team-db"  # noqa: S105  (the Secret's name, not a value)
DB_CA_MOUNT = "/etc/team-db/ca.crt"
TEAM_KIND_LABEL = "pathcreators.io/kind"
NS_NAME_LABEL = "kubernetes.io/metadata.name"
PSS_ENFORCE = "pod-security.kubernetes.io/enforce"
PSS_ENFORCE_VERSION = "pod-security.kubernetes.io/enforce-version"

# What the orchestrator owns inside a team namespace, for pruning objects a newer template no
# longer renders. (Secret ``team-db`` belongs to the database part, not the template.)
NAMESPACED_KINDS: tuple[tuple[str, str], ...] = (
    ("v1", "ResourceQuota"),
    ("v1", "LimitRange"),
    ("networking.k8s.io/v1", "NetworkPolicy"),
    ("v1", "ServiceAccount"),
    ("rbac.authorization.k8s.io/v1", "RoleBinding"),
)
ADMIN_BINDING = "pathcreators-orchestrator"


class TeamNamespaceSettings(ModuleSettings):
    """The team namespace template's knobs (env ``PATHCREATORS_TEAM_NAMESPACE_*``; dicts and
    lists as JSON). Defaults are ADR-005's sizes for a medium event."""

    team_namespace_quota: dict[str, str] = Field(
        default_factory=lambda: {
            "requests.cpu": "500m",
            "requests.memory": "512Mi",
            "limits.cpu": "2",
            "limits.memory": "1Gi",
            "pods": "4",
            "services": "2",
            "services.loadbalancers": "0",
            "services.nodeports": "0",
            "persistentvolumeclaims": "0",
            "configmaps": "10",
            "secrets": "6",
            "count/deployments.apps": "2",
        }
    )
    team_namespace_container_default_request: dict[str, str] = Field(
        default_factory=lambda: {"cpu": "50m", "memory": "128Mi"}
    )
    team_namespace_container_default_limit: dict[str, str] = Field(
        default_factory=lambda: {"cpu": "500m", "memory": "256Mi"}
    )
    team_namespace_container_max: dict[str, str] = Field(
        default_factory=lambda: {"cpu": "1", "memory": "512Mi"}
    )

    team_namespace_gateway_namespace: str = "envoy-gateway-system"
    team_namespace_gateway_pod_labels: dict[str, str] = Field(
        default_factory=lambda: {"pathcreators.io/role": "gateway-proxy"}
    )
    team_namespace_dns_namespace: str = "kube-system"
    team_namespace_dns_pod_labels: dict[str, str] = Field(
        default_factory=lambda: {"k8s-app": "kube-dns"}
    )

    team_namespace_teams_db_cidr: str | None = None
    """The teams database's private address as ``a.b.c.d/32`` (DigitalOcean). When set,
    egress to it is an ``ipBlock``; otherwise the in-cluster stand-in below is selected."""
    team_namespace_teams_db_namespace: str = "pathcreators-teams-db"
    team_namespace_teams_db_pod_labels: dict[str, str] = Field(
        default_factory=lambda: {"app.kubernetes.io/name": "teams-postgres"}
    )
    team_namespace_teams_db_port: int = 5432

    team_namespace_internet_ports: list[int] = Field(default_factory=lambda: [443, 80])
    team_namespace_internet_except: list[str] = Field(default_factory=lambda: list(PRIVATE_RANGES))
    """Never reachable on the internet rule. On DigitalOcean add the cluster API endpoint's
    public address as a /32 (ADR-005 go-live)."""

    team_namespace_pool: str = "teams"
    team_namespace_extra_labels: dict[str, str] = Field(default_factory=dict)
    """Added to every team namespace (integration tests mark theirs to scope the policies)."""

    team_namespace_policy_prefix: str = "pathcreators-team-"
    team_namespace_policy_selector: dict[str, str] = Field(
        default_factory=lambda: {TEAM_KIND_LABEL: "team"}
    )
    """Which namespaces the admission policies cover."""
    team_namespace_manage_cluster_policies: bool = False
    """Let the orchestrator apply the admission policies itself (needs rights the
    least-privilege role doesn't have; for local experiments only). Off: they are installed
    once with the chart (``mode=cluster``) and the orchestrator checks they are there."""

    team_namespace_listener_namespace: str = "pathcreators-gateway"
    """The shared Gateway's namespace, where the orchestrator keeps each event's Gateway and
    wildcard Certificate (E07.S4, ADR-005). Its only writes outside team namespaces."""
    team_namespace_gateway_class: str = "pathcreators"
    """GatewayClass of the shared Gateway and of every per-event Gateway. Its EnvoyProxy merges
    them onto one Envoy fleet and load balancer (mergeGateways, platform-gateway chart)."""
    team_namespace_listener_prefix: str = "apps-"
    """Each event's Gateway and Certificate are ``<this><event id hex>``; the listeners
    policy refuses any other name, so the shared Gateway and the platform's own certificates
    are out of reach."""
    team_namespace_apps_domain: str = "apps.pathcreators.localtest.me"
    """``apps.<zone>``: per-event hostnames must be exactly ``*.<event slug>.<this>``. Same
    value as ``team_repo_apps_domain``."""
    team_namespace_listener_issuers: list[str] = Field(default_factory=lambda: ["letsencrypt"])
    """ClusterIssuers a per-event certificate may use (local staging: pathcreators-local-ca)."""

    team_namespace_rbac_prefix: str = "pathcreators-"
    """ClusterRoles ``<prefix>team-deploy``, ``<prefix>team-admin``, ``<prefix>orchestrator``."""
    team_namespace_orchestrator_service_account: str = "pathcreators-worker"
    team_namespace_orchestrator_namespace: str = "pathcreators-system"


def _labels(extra: dict[str, str] | None = None) -> dict[str, str]:
    return {
        "app.kubernetes.io/part-of": "pathcreators",
        MANAGED_BY_LABEL: MANAGED_BY,
        **(extra or {}),
    }


def _meta(name: str, namespace: str | None = None, **extra: Any) -> dict[str, Any]:
    meta: dict[str, Any] = {"name": name, "labels": _labels()}
    if namespace is not None:
        meta["namespace"] = namespace
    meta.update(extra)
    return meta


def _netpol(namespace: str, name: str, types: list[str], **rules: Any) -> Manifest:
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": _meta(name, namespace),
        "spec": {"podSelector": {}, "policyTypes": types, **rules},
    }


def namespace_labels(
    s: TeamNamespaceSettings, *, team_id: uuid.UUID, event_id: uuid.UUID
) -> dict[str, str]:
    return _labels(
        {
            TEAM_KIND_LABEL: "team",
            "pathcreators.io/event": str(event_id),
            "pathcreators.io/team": str(team_id),
            "pathcreators.io/team-routes": "allowed",
            PSS_ENFORCE: "restricted",
            PSS_ENFORCE_VERSION: "latest",
            **s.team_namespace_extra_labels,
        }
    )


def render_team_namespace(
    s: TeamNamespaceSettings,
    *,
    namespace: str,
    team_id: uuid.UUID,
    event_id: uuid.UUID,
    database_name: str,
) -> list[Manifest]:
    """Every object of one team's namespace, Namespace first."""
    ns = namespace
    if s.team_namespace_teams_db_cidr:
        db_peer: dict[str, Any] = {"ipBlock": {"cidr": s.team_namespace_teams_db_cidr}}
    else:
        db_peer = {
            "namespaceSelector": {
                "matchLabels": {NS_NAME_LABEL: s.team_namespace_teams_db_namespace}
            },
            "podSelector": {"matchLabels": dict(s.team_namespace_teams_db_pod_labels)},
        }
    objects: list[Manifest] = [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": ns,
                "labels": namespace_labels(s, team_id=team_id, event_id=event_id),
                # The platform's mapping to the team's database: only the platform writes it.
                "annotations": {"pathcreators.io/db": database_name},
            },
        },
        {
            "apiVersion": "v1",
            "kind": "ResourceQuota",
            "metadata": _meta("team", ns),
            "spec": {"hard": dict(s.team_namespace_quota)},
        },
        {
            "apiVersion": "v1",
            "kind": "LimitRange",
            "metadata": _meta("team", ns),
            "spec": {
                "limits": [
                    {
                        "type": "Container",
                        "defaultRequest": dict(s.team_namespace_container_default_request),
                        "default": dict(s.team_namespace_container_default_limit),
                        "max": dict(s.team_namespace_container_max),
                    }
                ]
            },
        },
        _netpol(ns, "default-deny", ["Ingress", "Egress"]),
        _netpol(
            ns,
            "allow-from-gateway",
            ["Ingress"],
            ingress=[
                {
                    "from": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {NS_NAME_LABEL: s.team_namespace_gateway_namespace}
                            },
                            "podSelector": {
                                "matchLabels": dict(s.team_namespace_gateway_pod_labels)
                            },
                        }
                    ]
                }
            ],
        ),
        _netpol(
            ns,
            "allow-same-namespace",
            ["Ingress", "Egress"],
            ingress=[{"from": [{"podSelector": {}}]}],
            egress=[{"to": [{"podSelector": {}}]}],
        ),
        _netpol(
            ns,
            "allow-dns",
            ["Egress"],
            egress=[
                {
                    "to": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {NS_NAME_LABEL: s.team_namespace_dns_namespace}
                            },
                            "podSelector": {"matchLabels": dict(s.team_namespace_dns_pod_labels)},
                        }
                    ],
                    "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}],
                }
            ],
        ),
        _netpol(
            ns,
            "allow-teams-db",
            ["Egress"],
            egress=[
                {
                    "to": [db_peer],
                    "ports": [{"protocol": "TCP", "port": s.team_namespace_teams_db_port}],
                }
            ],
        ),
        _netpol(
            ns,
            "allow-internet-https",
            ["Egress"],
            egress=[
                {
                    "to": [
                        {
                            "ipBlock": {
                                "cidr": "0.0.0.0/0",
                                "except": list(s.team_namespace_internet_except),
                            }
                        }
                    ],
                    "ports": [
                        {"protocol": "TCP", "port": p} for p in s.team_namespace_internet_ports
                    ],
                }
            ],
        ),
        {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": _meta("default", ns),
            "automountServiceAccountToken": False,
        },
        {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": _meta("deploy", ns),
            "automountServiceAccountToken": False,
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": _meta("deploy", ns),
            "subjects": [{"kind": "ServiceAccount", "name": "deploy", "namespace": ns}],
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": rbac_names(s).deploy,
            },
        },
    ]
    objects.insert(1, admin_binding(s, ns))
    return objects


@dataclass(frozen=True)
class RbacNames:
    deploy: str
    admin: str
    orchestrator: str
    listeners: str
    """Role and RoleBinding in the shared Gateway's namespace (per-event listeners)."""


def rbac_names(s: TeamNamespaceSettings) -> RbacNames:
    p = s.team_namespace_rbac_prefix
    return RbacNames(
        f"{p}team-deploy", f"{p}team-admin", f"{p}orchestrator", f"{p}orchestrator-listeners"
    )


def orchestrator_username(s: TeamNamespaceSettings) -> str:
    return (
        f"system:serviceaccount:{s.team_namespace_orchestrator_namespace}:"
        f"{s.team_namespace_orchestrator_service_account}"
    )


def admin_binding(s: TeamNamespaceSettings, namespace: str) -> Manifest:
    """The orchestrator's rights inside one team namespace. Created (POST) before anything
    else there, because creating RoleBindings is the only namespaced write it has outside."""
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": _meta(ADMIN_BINDING, namespace),
        "subjects": [
            {
                "kind": "ServiceAccount",
                "name": s.team_namespace_orchestrator_service_account,
                "namespace": s.team_namespace_orchestrator_namespace,
            }
        ],
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": "ClusterRole",
            "name": rbac_names(s).admin,
        },
    }


DEPLOY_RULES: list[dict[str, Any]] = [
    {
        "apiGroups": ["apps"],
        "resources": ["deployments"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {
        "apiGroups": ["apps"],
        "resources": ["deployments/scale"],
        "verbs": ["get", "update", "patch"],
    },
    {"apiGroups": ["apps"], "resources": ["replicasets"], "verbs": ["get", "list", "watch"]},
    {
        "apiGroups": [""],
        "resources": ["services", "configmaps"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list", "watch", "delete"]},
    {"apiGroups": [""], "resources": ["pods/log", "events"], "verbs": ["get", "list", "watch"]},
]


@dataclass(frozen=True)
class PolicyNames:
    pods: str
    services: str
    scope: str
    listeners: str
    """The per-event listeners policy, and its parameters ConfigMap (same name)."""
    gateway_class: str
    """Gateways of the shared class exist only in the shared Gateway's namespace."""

    def __iter__(self) -> Iterator[str]:
        return iter((self.pods, self.services, self.scope, self.listeners, self.gateway_class))


def policy_names(s: TeamNamespaceSettings) -> PolicyNames:
    p = s.team_namespace_policy_prefix
    return PolicyNames(
        f"{p}pods",
        f"{p}services",
        f"{p}orchestrator-scope",
        f"{p}orchestrator-listeners",
        f"{p}gateway-class",
    )


def _labels_match(var: str, labels: dict[str, str]) -> str:
    """CEL: ``var`` has every one of ``labels``."""
    checks = [f"has({var}.metadata.labels)"] + [
        f"'{k}' in {var}.metadata.labels && {var}.metadata.labels['{k}'] == '{v}'"
        for k, v in sorted(labels.items())
    ]
    return "(" + " && ".join(checks) + ")"


NO_PROJECTED_SA_VOLUME = (
    "!has(variables.podSpec.volumes) || variables.podSpec.volumes.all(v, "
    "!has(v.projected) || !has(v.projected.sources) || "
    "v.projected.sources.all(src, !has(src.serviceAccountToken)))"
)
"""CEL (F-09): no projected ``serviceAccountToken`` volume. With ``automountServiceAccountToken``
off on every team ServiceAccount and refused on the pod, this was the remaining way for a team
pod to hold an API token. (The platform mints ``deploy`` tokens from the worker with
TokenRequest, never inside a pod, so E10.S2's log reader is unaffected.)"""


def _restricted(var: str) -> str:
    """CEL (F-06): ``var`` is a namespace with Pod Security ``enforce=restricted`` and no
    pinned older version (``enforce-version`` absent or ``latest``)."""
    labels = f"{var}.metadata.labels"
    return (
        f"(has({labels}) && '{PSS_ENFORCE}' in {labels} && "
        f"{labels}['{PSS_ENFORCE}'] == 'restricted' && "
        f"(!('{PSS_ENFORCE_VERSION}' in {labels}) || "
        f"{labels}['{PSS_ENFORCE_VERSION}'] == 'latest'))"
    )


def _rolebinding_subjects(s: TeamNamespaceSettings) -> str:
    """CEL (F-06): a RoleBinding the orchestrator writes binds ``…team-deploy`` only to the
    namespace's own ``deploy`` ServiceAccount, and ``…team-admin`` only to the orchestrator."""
    names = rbac_names(s)

    def only(name: str, namespace: str) -> str:
        return (
            "object.subjects.all(sub, sub.kind == 'ServiceAccount' && "
            f"sub.name == '{name}' && has(sub.namespace) && sub.namespace == {namespace})"
        )

    deploy = only("deploy", "request.namespace")
    admin = only(
        s.team_namespace_orchestrator_service_account,
        f"'{s.team_namespace_orchestrator_namespace}'",
    )
    return (
        "request.resource.resource != 'rolebindings' || request.operation == 'DELETE' || ("
        "object.roleRef.kind == 'ClusterRole' && has(object.subjects) && "
        "size(object.subjects) > 0 && ("
        f"(object.roleRef.name == '{names.deploy}' && {deploy}) || "
        f"(object.roleRef.name == '{names.admin}' && {admin})))"
    )


def _vap(name: str, spec: dict[str, Any]) -> list[Manifest]:
    return [
        {
            "apiVersion": "admissionregistration.k8s.io/v1",
            "kind": "ValidatingAdmissionPolicy",
            "metadata": _meta(name),
            "spec": {"failurePolicy": "Fail", **spec},
        },
        {
            "apiVersion": "admissionregistration.k8s.io/v1",
            "kind": "ValidatingAdmissionPolicyBinding",
            "metadata": _meta(name),
            "spec": {"policyName": name, "validationActions": ["Deny"]},
        },
    ]


def _event_listeners(s: TeamNamespaceSettings) -> str:
    """CEL: a write to the per-event listeners (Gateway and its Certificate, E07.S4) in the
    shared Gateway's namespace: the only place outside team namespaces the orchestrator writes."""
    return (
        f"(request.namespace == '{s.team_namespace_listener_namespace}' && "
        "((request.resource.group == 'gateway.networking.k8s.io' && "
        "request.resource.resource == 'gateways') || "
        "(request.resource.group == 'cert-manager.io' && "
        "request.resource.resource == 'certificates')))"
    )


def render_cluster_policies(s: TeamNamespaceSettings) -> list[Manifest]:
    names = policy_names(s)
    selector = {"matchLabels": dict(s.team_namespace_policy_selector)}
    pool = s.team_namespace_pool
    team = _labels_match("namespaceObject", s.team_namespace_policy_selector)
    return [
        *_vap(
            names.pods,
            {
                "matchConstraints": {
                    "namespaceSelector": selector,
                    "resourceRules": [
                        {
                            "apiGroups": [""],
                            "apiVersions": ["v1"],
                            "operations": ["CREATE", "UPDATE"],
                            "resources": ["pods"],
                        },
                        {
                            "apiGroups": ["apps"],
                            "apiVersions": ["v1"],
                            "operations": ["CREATE", "UPDATE"],
                            "resources": [
                                "deployments",
                                "statefulsets",
                                "replicasets",
                                "daemonsets",
                            ],
                        },
                    ],
                },
                "variables": [
                    {
                        "name": "podSpec",
                        "expression": (
                            "object.kind == 'Pod' ? object.spec : object.spec.template.spec"
                        ),
                    }
                ],
                "validations": [
                    {
                        "expression": (
                            "has(variables.podSpec.nodeSelector) && "
                            "'pathcreators.io/pool' in variables.podSpec.nodeSelector && "
                            f"variables.podSpec.nodeSelector['pathcreators.io/pool'] == '{pool}'"
                        ),
                        "message": (
                            f'Team apps run on the {pool} node pool. Keep "nodeSelector: '
                            f'pathcreators.io/pool: {pool}" and its toleration from the starter '
                            "template's deploy/k8s/app.yaml."
                        ),
                        "reason": "Forbidden",
                    },
                    {
                        "expression": (
                            "!has(variables.podSpec.automountServiceAccountToken) || "
                            "!variables.podSpec.automountServiceAccountToken"
                        ),
                        "message": (
                            "Team apps get no Kubernetes API token: remove "
                            '"automountServiceAccountToken: true".'
                        ),
                        "reason": "Forbidden",
                    },
                    {
                        "expression": NO_PROJECTED_SA_VOLUME,
                        "message": (
                            "Team apps get no Kubernetes API token: remove the projected "
                            "serviceAccountToken volume."
                        ),
                        "reason": "Forbidden",
                    },
                ],
            },
        ),
        *_vap(
            names.services,
            {
                "matchConstraints": {
                    "namespaceSelector": selector,
                    "resourceRules": [
                        {
                            "apiGroups": [""],
                            "apiVersions": ["v1"],
                            "operations": ["CREATE", "UPDATE"],
                            "resources": ["services"],
                        }
                    ],
                },
                "validations": [
                    {
                        "expression": (
                            "!has(object.spec.type) || object.spec.type != 'ExternalName'"
                        ),
                        "message": (
                            "Services of type ExternalName are not allowed in team namespaces."
                        ),
                        "reason": "Forbidden",
                    },
                    {
                        "expression": (
                            "!has(object.spec.externalIPs) || size(object.spec.externalIPs) == 0"
                        ),
                        "message": "Services with externalIPs are not allowed in team namespaces.",
                        "reason": "Forbidden",
                    },
                ],
            },
        ),
        *_vap(
            names.scope,
            {
                "matchConstraints": {
                    "resourceRules": [
                        {
                            "apiGroups": ["*"],
                            "apiVersions": ["*"],
                            "operations": ["CREATE", "UPDATE", "DELETE"],
                            "resources": ["*/*"],  # every resource and subresource
                        }
                    ]
                },
                "matchConditions": [
                    {
                        "name": "orchestrator",
                        "expression": f"request.userInfo.username == '{orchestrator_username(s)}'",
                    }
                ],
                "validations": [
                    {
                        "expression": (
                            "request.resource.resource == 'namespaces' ? ("
                            "(request.operation == 'CREATE' || "
                            + _labels_match("oldObject", s.team_namespace_policy_selector)
                            + ") && (request.operation == 'DELETE' || "
                            + _labels_match("object", s.team_namespace_policy_selector)
                            + ")) : (namespaceObject != null && ("
                            + team
                            + " || "
                            + _event_listeners(s)
                            + "))"
                        ),
                        "message": "The orchestrator may only change team namespaces.",
                        "reason": "Forbidden",
                    },
                    {
                        "expression": (
                            "request.resource.resource != 'namespaces' || "
                            "request.operation == 'DELETE' || " + _restricted("object")
                        ),
                        "message": (
                            "A team namespace keeps Pod Security enforce=restricted "
                            "(enforce-version latest)."
                        ),
                        "reason": "Forbidden",
                    },
                    {
                        "expression": _rolebinding_subjects(s),
                        "message": (
                            "The orchestrator may only bind the deploy role to the namespace's "
                            "own deploy ServiceAccount, and the team-admin role to itself."
                        ),
                        "reason": "Forbidden",
                    },
                ],
            },
        ),
        *_listeners_policy(s, names.listeners),
        *_gateway_class_policy(s, names.gateway_class),
    ]


def gateway_class_check(s: TeamNamespaceSettings) -> str:
    """CEL: a Gateway of the shared class is created only in the shared Gateway's namespace.
    Every such Gateway is merged onto the shared Envoy fleet and load balancer, so one anywhere
    else would put any namespace's listener on the platform's edge."""
    return (
        f"object.spec.gatewayClassName != '{s.team_namespace_gateway_class}' || "
        f"request.namespace == '{s.team_namespace_listener_namespace}'"
    )


def _gateway_class_policy(s: TeamNamespaceSettings, name: str) -> list[Manifest]:
    """Cluster-wide, for every user (not only the orchestrator)."""
    return _vap(
        name,
        {
            "matchConstraints": {
                "resourceRules": [
                    {
                        "apiGroups": ["gateway.networking.k8s.io"],
                        "apiVersions": ["*"],
                        "operations": ["CREATE", "UPDATE"],
                        "resources": ["gateways"],
                    }
                ]
            },
            "validations": [
                {
                    "expression": gateway_class_check(s),
                    "message": (
                        f"Gateways of class {s.team_namespace_gateway_class} exist only in "
                        f"{s.team_namespace_listener_namespace}: every one of them is served by "
                        "the shared Envoy fleet and load balancer."
                    ),
                    "reason": "Forbidden",
                }
            ],
        },
    )


EVENT_LABEL = "pathcreators.io/event"
EVENT_SLUG_LABEL = "pathcreators.io/event-slug"
LISTENER_CHECKS: list[tuple[str, str]] = [
    (
        # Create, update and delete: the object as it is and as it was must be ours by name.
        "(object == null || object.metadata.name.startsWith(params.data.listenerPrefix)) && "
        "(oldObject == null || oldObject.metadata.name.startsWith(params.data.listenerPrefix))",
        "The orchestrator may only change the per-event listeners (names starting with the "
        "listener prefix).",
    ),
    (
        "request.operation == 'DELETE' || (variables.event != '' && "
        "variables.slug.matches('^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$') && "
        "object.metadata.name == params.data.listenerPrefix + variables.event.replace('-', ''))",
        "A per-event listener carries its event's id and slug labels and is named after the "
        "event's id.",
    ),
    (
        "request.operation == 'DELETE' || request.resource.resource != 'certificates' || ("
        "has(object.spec.dnsNames) && object.spec.dnsNames == [variables.host] && "
        "has(object.spec.secretName) && object.spec.secretName == variables.secret && "
        "!has(object.spec.commonName) && !has(object.spec.ipAddresses) && "
        "!has(object.spec.uris) && !has(object.spec.emailAddresses) && "
        "object.spec.issuerRef.kind == 'ClusterIssuer' && "
        "(!has(object.spec.issuerRef.group) || "
        "object.spec.issuerRef.group == 'cert-manager.io') && "
        "object.spec.issuerRef.name in params.data.issuers.split(','))",
        "A per-event certificate covers only *.<event slug>.<apps domain>, is stored in "
        "<name>-tls and comes from an allowed ClusterIssuer.",
    ),
    (
        "request.operation == 'DELETE' || request.resource.resource != 'gateways' || ("
        "object.spec.gatewayClassName == params.data.gatewayClass && "
        "!has(object.spec.addresses) && !has(object.spec.infrastructure) && "
        "!has(object.spec.allowedListeners) && !has(object.spec.backendTLS) && "
        "size(object.spec.listeners) == 1 && "
        "has(object.metadata.labels) && 'pathcreators.io/edge' in object.metadata.labels && "
        "object.metadata.labels['pathcreators.io/edge'] == 'shared')",
        "A per-event Gateway uses the shared GatewayClass, has one listener and no addresses, "
        "infrastructure, listener sets or backend TLS, and carries pathcreators.io/edge=shared.",
    ),
    (
        "request.operation == 'DELETE' || request.resource.resource != 'gateways' || "
        "object.spec.listeners.all(l, "
        "l.name == 'https' && l.port == 443 && "
        "has(l.hostname) && l.hostname == variables.host && l.protocol == 'HTTPS' && "
        "has(l.tls) && (!has(l.tls.mode) || l.tls.mode == 'Terminate') && "
        "!has(l.tls.options) && "
        "has(l.tls.certificateRefs) && l.tls.certificateRefs.all(c, "
        "c.name == variables.secret && (!has(c.namespace) || c.namespace == request.namespace) "
        "&& (!has(c.kind) || c.kind == 'Secret')) && "
        "has(l.allowedRoutes) && has(l.allowedRoutes.kinds) && size(l.allowedRoutes.kinds) == 1 && "
        "l.allowedRoutes.kinds.all(k, k.kind == 'HTTPRoute' && "
        "(!has(k.group) || k.group == 'gateway.networking.k8s.io')) && "
        "has(l.allowedRoutes.namespaces) && "
        "has(l.allowedRoutes.namespaces.from) && l.allowedRoutes.namespaces.from == 'Selector' "
        "&& has(l.allowedRoutes.namespaces.selector) && "
        "has(l.allowedRoutes.namespaces.selector.matchLabels) && "
        "'pathcreators.io/team-routes' in l.allowedRoutes.namespaces.selector.matchLabels && "
        "l.allowedRoutes.namespaces.selector.matchLabels['pathcreators.io/team-routes'] == "
        "'allowed' && "
        "'pathcreators.io/event' in l.allowedRoutes.namespaces.selector.matchLabels && "
        "l.allowedRoutes.namespaces.selector.matchLabels['pathcreators.io/event'] == "
        "variables.event)",
        "A per-event Gateway serves only *.<event slug>.<apps domain> over HTTPS on 443 with "
        "its own certificate and no TLS options, to HTTPRoutes of that event's team "
        "namespaces only.",
    ),
]


def listener_params(s: TeamNamespaceSettings) -> Manifest:
    """The listeners policy's parameters, in the Gateway's namespace (the orchestrator can't
    write ConfigMaps there)."""
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": _meta(policy_names(s).listeners, s.team_namespace_listener_namespace),
        "data": {
            "appsDomain": s.team_namespace_apps_domain,
            "gatewayClass": s.team_namespace_gateway_class,
            "issuers": ",".join(s.team_namespace_listener_issuers),
            "listenerPrefix": s.team_namespace_listener_prefix,
        },
    }


def _listeners_policy(s: TeamNamespaceSettings, name: str) -> list[Manifest]:
    """What the orchestrator may write in the Gateway's namespace (E07.S4): only per-event
    Gateways and Certificates, by name, for ``*.<event slug>.<apps domain>``, of the shared
    GatewayClass with one HTTPS listener, admitting only that event's team namespaces, from an
    allowed issuer."""
    label = "has(variables.obj.metadata.labels) && '{k}' in variables.obj.metadata.labels"
    value = "variables.obj.metadata.labels['{k}']"
    policy, binding = _vap(
        name,
        {
            "paramKind": {"apiVersion": "v1", "kind": "ConfigMap"},
            "matchConstraints": {
                "namespaceSelector": {
                    "matchLabels": {NS_NAME_LABEL: s.team_namespace_listener_namespace}
                },
                "resourceRules": [
                    {
                        "apiGroups": ["gateway.networking.k8s.io"],
                        "apiVersions": ["*"],
                        "operations": ["CREATE", "UPDATE", "DELETE"],
                        "resources": ["gateways"],
                    },
                    {
                        "apiGroups": ["cert-manager.io"],
                        "apiVersions": ["*"],
                        "operations": ["CREATE", "UPDATE", "DELETE"],
                        "resources": ["certificates"],
                    },
                ],
            },
            "matchConditions": [
                {
                    "name": "orchestrator",
                    "expression": f"request.userInfo.username == '{orchestrator_username(s)}'",
                }
            ],
            "variables": [
                {
                    "name": "obj",
                    "expression": "request.operation == 'DELETE' ? oldObject : object",
                },
                {
                    "name": "event",
                    "expression": (
                        f"{label.format(k=EVENT_LABEL)} ? {value.format(k=EVENT_LABEL)} : ''"
                    ),
                },
                {
                    "name": "slug",
                    "expression": (
                        f"{label.format(k=EVENT_SLUG_LABEL)} ? "
                        f"{value.format(k=EVENT_SLUG_LABEL)} : ''"
                    ),
                },
                {
                    "name": "host",
                    "expression": "'*.' + variables.slug + '.' + params.data.appsDomain",
                },
                {"name": "secret", "expression": "variables.obj.metadata.name + '-tls'"},
            ],
            "validations": [
                {"expression": expr, "message": message, "reason": "Forbidden"}
                for expr, message in LISTENER_CHECKS
            ],
        },
    )
    binding["spec"]["paramRef"] = {
        "name": name,
        "namespace": s.team_namespace_listener_namespace,
        "parameterNotFoundAction": "Deny",
    }
    return [policy, binding]


TEAM_ADMIN_RULES: list[dict[str, Any]] = [
    {
        "apiGroups": [""],
        "resources": ["resourcequotas", "limitranges", "serviceaccounts"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {
        "apiGroups": ["networking.k8s.io"],
        "resources": ["networkpolicies"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {
        "apiGroups": ["rbac.authorization.k8s.io"],
        "resources": ["rolebindings"],
        "verbs": ["get", "list", "watch", "update", "patch", "delete"],
    },
    # Only the team's database Secret: created, read back (to keep the password) and updated.
    {"apiGroups": [""], "resources": ["secrets"], "verbs": ["create"]},
    {
        "apiGroups": [""],
        "resources": ["secrets"],
        "resourceNames": [DB_SECRET_NAME],
        "verbs": ["get", "update", "patch"],
    },
    # The deploy identity's short-lived token, for the repo's kubeconfig (E07.S2).
    {
        "apiGroups": [""],
        "resources": ["serviceaccounts/token"],
        "resourceNames": ["deploy"],
        "verbs": ["create"],
    },
    # The team's route on its event's listener (E07.S4). The deploy identity has no such right.
    {
        "apiGroups": ["gateway.networking.k8s.io"],
        "resources": ["httproutes"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
]

# Server-side apply (create or patch) and read back the status; never list, update or delete.
# What it may write is limited further by the listeners policy.
LISTENER_RULES: list[dict[str, Any]] = [
    {
        "apiGroups": ["gateway.networking.k8s.io"],
        "resources": ["gateways"],
        "verbs": ["get", "create", "patch"],
    },
    {
        "apiGroups": ["cert-manager.io"],
        "resources": ["certificates"],
        "verbs": ["get", "create", "patch"],
    },
]


def render_cluster_rbac(s: TeamNamespaceSettings) -> list[Manifest]:
    names = rbac_names(s)
    return [
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": _meta(names.deploy),
            "rules": DEPLOY_RULES,
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": _meta(names.admin),
            "rules": TEAM_ADMIN_RULES,
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": _meta(names.orchestrator),
            "rules": [
                {
                    "apiGroups": [""],
                    "resources": ["namespaces"],
                    "verbs": ["get", "list", "watch", "create", "patch", "delete"],
                },
                {
                    "apiGroups": ["rbac.authorization.k8s.io"],
                    "resources": ["rolebindings"],
                    "verbs": ["create"],
                },
                {
                    "apiGroups": ["rbac.authorization.k8s.io"],
                    "resources": ["clusterroles"],
                    "resourceNames": [names.deploy, names.admin],
                    "verbs": ["bind"],
                },
                {
                    "apiGroups": ["admissionregistration.k8s.io"],
                    "resources": [
                        "validatingadmissionpolicies",
                        "validatingadmissionpolicybindings",
                    ],
                    "verbs": ["get"],
                },
            ],
        },
        # The per-event listeners in the shared Gateway's namespace (E07.S4, ADR-005), and
        # the listeners policy's parameters (installed with the RBAC: the orchestrator never
        # reads them, the API server does).
        listener_params(s),
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "Role",
            "metadata": _meta(names.listeners, s.team_namespace_listener_namespace),
            "rules": LISTENER_RULES,
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": _meta(names.listeners, s.team_namespace_listener_namespace),
            "subjects": [
                {
                    "kind": "ServiceAccount",
                    "name": s.team_namespace_orchestrator_service_account,
                    "namespace": s.team_namespace_orchestrator_namespace,
                }
            ],
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "Role",
                "name": names.listeners,
            },
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": _meta(names.orchestrator),
            "subjects": [
                {
                    "kind": "ServiceAccount",
                    "name": s.team_namespace_orchestrator_service_account,
                    "namespace": s.team_namespace_orchestrator_namespace,
                }
            ],
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": names.orchestrator,
            },
        },
    ]


def render_db_secret(
    *,
    namespace: str,
    host: str,
    port: int,
    database: str,
    role: str,
    password: str,
    ca_pem: str,
) -> Manifest:
    """Secret ``team-db``: how the team's app reaches its database (DATA-01, GIT-08), with
    full TLS verification against ``ca.crt`` (ADR-005). Never logged."""
    url = (
        f"postgresql://{role}:{password}@{host}:{port}/{database}"
        f"?sslmode=verify-full&sslrootcert={DB_CA_MOUNT}"
    )
    values = {
        "database_url": url,
        "PGHOST": host,
        "PGPORT": str(port),
        "PGDATABASE": database,
        "PGUSER": role,
        "PGPASSWORD": password,
        "PGSSLMODE": "verify-full",
        "PGSSLROOTCERT": DB_CA_MOUNT,
        "ca.crt": ca_pem,
    }
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "metadata": _meta(DB_SECRET_NAME, namespace),
        "data": {k: base64.b64encode(v.encode()).decode() for k, v in values.items()},
    }


def deploy_kubeconfig(*, server: str, ca_b64: str | None, namespace: str, token: str) -> str:
    """A kubeconfig for the namespace's deploy identity (for the repo's Actions secret
    ``PC_KUBECONFIG``, E07.S2). YAML, built by hand so no value is ever logged by a library."""
    import yaml

    cluster: dict[str, Any] = {"server": server}
    if ca_b64:
        cluster["certificate-authority-data"] = ca_b64
    doc = {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{"name": "pathcreators", "cluster": cluster}],
        "users": [{"name": "deploy", "user": {"token": token}}],
        "contexts": [
            {
                "name": "deploy",
                "context": {"cluster": "pathcreators", "user": "deploy", "namespace": namespace},
            }
        ],
        "current-context": "deploy",
    }
    return str(yaml.safe_dump(doc, sort_keys=False))
