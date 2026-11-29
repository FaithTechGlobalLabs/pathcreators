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

* ValidatingAdmissionPolicy ``…pods``: team workloads must select the teams node pool and may
  not turn ``automountServiceAccountToken`` on;
* ValidatingAdmissionPolicy ``…services``: no ``ExternalName`` Services and no
  ``externalIPs`` in team namespaces (they would lead out of the namespace, CVE-2020-8554);
* ValidatingAdmissionPolicy ``…orchestrator-scope``: the orchestrator's ServiceAccount may
  write only in team namespaces, may only create namespaces labelled as one, and may never
  relabel another namespace into one. Admission applies even where RBAC would allow;
* least-privilege RBAC for the orchestrator. Cluster-wide it may only manage namespaces,
  create RoleBindings, and ``bind`` exactly the two ClusterRoles above. Everything else it
  does in a team namespace comes from the ``team-admin`` binding it creates there, and the
  scope policy keeps that binding from being created anywhere else.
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
            "pod-security.kubernetes.io/enforce": "restricted",
            "pod-security.kubernetes.io/enforce-version": "latest",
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


def rbac_names(s: TeamNamespaceSettings) -> RbacNames:
    p = s.team_namespace_rbac_prefix
    return RbacNames(f"{p}team-deploy", f"{p}team-admin", f"{p}orchestrator")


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

    def __iter__(self) -> Iterator[str]:
        return iter((self.pods, self.services, self.scope))


def policy_names(s: TeamNamespaceSettings) -> PolicyNames:
    p = s.team_namespace_policy_prefix
    return PolicyNames(f"{p}pods", f"{p}services", f"{p}orchestrator-scope")


def _labels_match(var: str, labels: dict[str, str]) -> str:
    """CEL: ``var`` has every one of ``labels``."""
    checks = [f"has({var}.metadata.labels)"] + [
        f"'{k}' in {var}.metadata.labels && {var}.metadata.labels['{k}'] == '{v}'"
        for k, v in sorted(labels.items())
    ]
    return "(" + " && ".join(checks) + ")"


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
                            + ")) : (namespaceObject != null && "
                            + team
                            + ")"
                        ),
                        "message": "The orchestrator may only change team namespaces.",
                        "reason": "Forbidden",
                    }
                ],
            },
        ),
    ]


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
