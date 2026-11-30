"""The team's web address in Kubernetes objects (HOST-02, ADR-005 "URL and TLS", ADR-012).

* **Per event**, in the shared Gateway's namespace (``render_event_listener``): a cert-manager
  ``Certificate`` for ``*.<event>.apps.<zone>`` and a ``Gateway`` of the shared GatewayClass
  with one HTTPS listener for it. Envoy Gateway merges every Gateway of the class onto the one
  Envoy fleet and load balancer (``mergeGateways`` in the platform-gateway chart's EnvoyProxy),
  so an event adds no load balancer. A per-event Gateway, not a ListenerSet: DOKS keeps its
  managed Gateway API CRDs at v1.2.1, which has no ListenerSet or ``allowedListeners``, so only
  Gateway API v1 objects are used. A wildcard covers one DNS label, so the shared Gateway's
  ``*.apps.<zone>`` certificate can't serve ``lumen.bn1.apps.<zone>``. The listener admits
  routes only from namespaces labelled ``pathcreators.io/team-routes=allowed`` *and* with this
  event's id, so one event's teams can't attach to another event's hostnames. The Gateway
  carries ``pathcreators.io/edge=shared``, which the platform's ClientTrafficPolicy selects
  (PROXY protocol, TLS 1.2+), exactly like the shared Gateway.
* **Per team**, in its namespace (``render_team_route``): HTTPRoute ``web`` for
  ``<team>.<event>.apps.<zone>`` to Service ``web:80``. The platform owns it; the deploy
  identity can't create or change routes, so a team can never claim another address.

The Helm chart ``infra/helm/team-namespace`` renders the same objects (``mode=event``, and
``route.*`` in ``mode=team``); ``tests/unit/test_deployments_routes.py`` keeps them equal.
"""

from __future__ import annotations

import uuid
from typing import Any

from pathcreators.integrations.kubernetes.api import MANAGED_BY, MANAGED_BY_LABEL, Manifest

ROUTE_NAME = "web"
SERVICE_NAME = "web"
SERVICE_PORT = 80
SECTION = "https"
GATEWAY_GROUP = "gateway.networking.k8s.io"
EDGE_LABEL = "pathcreators.io/edge"
"""On every Gateway of the shared Envoy fleet: the platform's ClientTrafficPolicy selects it."""
EDGE_VALUE = "shared"


def listener_name(prefix: str, event_id: uuid.UUID) -> str:
    """The event's Gateway and Certificate: the id keeps two events apart even when their
    names give the same slug."""
    return f"{prefix}{event_id.hex}"


def event_hostname(event_slug: str, apps_domain: str) -> str:
    """``*.bn1.apps.<zone>``: the event's wildcard (one DNS label per event slug)."""
    return f"*.{event_slug}.{apps_domain}"


def team_host(team_label: str, event_slug: str, apps_domain: str) -> str:
    """``lumen.bn1.apps.<zone>``."""
    return f"{team_label}.{event_slug}.{apps_domain}"


def public_url(app_host: str, port: int | None) -> str:
    return f"https://{app_host}" if port in (None, 443) else f"https://{app_host}:{port}"


def _meta(name: str, namespace: str, **labels: str) -> dict[str, Any]:
    return {
        "name": name,
        "namespace": namespace,
        "labels": {
            "app.kubernetes.io/part-of": "pathcreators",
            MANAGED_BY_LABEL: MANAGED_BY,
            **labels,
        },
    }


def render_event_listener(
    *,
    namespace: str,
    gateway_class: str,
    issuer: str,
    prefix: str,
    event_id: uuid.UUID,
    event_slug: str,
    apps_domain: str,
) -> list[Manifest]:
    """The listeners policy (``team_namespace._listeners_policy``) admits exactly this shape."""
    name = listener_name(prefix, event_id)
    hostname = event_hostname(event_slug, apps_domain)
    event = {"pathcreators.io/event": str(event_id)}
    labels = {**event, "pathcreators.io/event-slug": event_slug}
    gateway_labels = {**labels, EDGE_LABEL: EDGE_VALUE}
    secret = f"{name}-tls"
    return [
        {
            "apiVersion": "cert-manager.io/v1",
            "kind": "Certificate",
            "metadata": _meta(name, namespace, **labels),
            "spec": {
                "secretName": secret,
                "dnsNames": [hostname],
                "privateKey": {"algorithm": "ECDSA", "size": 256, "rotationPolicy": "Always"},
                "issuerRef": {"group": "cert-manager.io", "kind": "ClusterIssuer", "name": issuer},
            },
        },
        {
            "apiVersion": f"{GATEWAY_GROUP}/v1",
            "kind": "Gateway",
            "metadata": _meta(name, namespace, **gateway_labels),
            "spec": {
                "gatewayClassName": gateway_class,
                "listeners": [
                    {
                        "name": SECTION,
                        "protocol": "HTTPS",
                        "port": 443,
                        "hostname": hostname,
                        "tls": {
                            "mode": "Terminate",
                            "certificateRefs": [{"group": "", "kind": "Secret", "name": secret}],
                        },
                        "allowedRoutes": {
                            "kinds": [{"group": GATEWAY_GROUP, "kind": "HTTPRoute"}],
                            "namespaces": {
                                "from": "Selector",
                                "selector": {
                                    "matchLabels": {
                                        "pathcreators.io/team-routes": "allowed",
                                        **event,
                                    }
                                },
                            },
                        },
                    }
                ],
            },
        },
    ]


def render_team_route(
    *, namespace: str, host: str, listener_namespace: str, listener: str
) -> Manifest:
    return {
        "apiVersion": f"{GATEWAY_GROUP}/v1",
        "kind": "HTTPRoute",
        "metadata": _meta(ROUTE_NAME, namespace),
        "spec": {
            "parentRefs": [
                {
                    "group": GATEWAY_GROUP,
                    "kind": "Gateway",
                    "namespace": listener_namespace,
                    "name": listener,
                    "sectionName": SECTION,
                }
            ],
            "hostnames": [host],
            "rules": [
                {
                    "backendRefs": [
                        {"group": "", "kind": "Service", "name": SERVICE_NAME, "port": SERVICE_PORT}
                    ]
                }
            ],
        },
    }
