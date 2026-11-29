#!/usr/bin/env bash
# Provision one event's TLS entry point: team apps are served at <team>.<event>.apps.<zone>.
#
# A wildcard certificate covers exactly one label, so the platform's *.apps.<zone> certificate
# cannot serve <team>.<event>.apps.<zone>. Each event gets its own *.<event>.apps.<zone>
# certificate and listener. The listener lives in a ListenerSet (Gateway API v1.5+, standard
# channel; supported by Envoy Gateway) owned by the orchestrator, so the Terraform-owned
# shared Gateway is never edited per event. It accepts routes only from team namespaces of
# this event (labels pathcreators.io/team-routes=allowed and pathcreators.io/event=<event>).
#
#   spikes/E02.S3/cluster/provision-event.sh EVENT
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"
guard_cluster

event=${1:?event}
[[ "$event" =~ ^[a-z0-9]([a-z0-9-]{0,18}[a-z0-9])?$ ]] || { echo "invalid event slug: $event" >&2; exit 2; }
zone=$PC_STAGING_DOMAIN
issuer=$(kubectl get clusterissuer -o jsonpath='{.items[0].metadata.name}')

# One-time opt-in on the shared Gateway: accept ListenerSets from its own namespace only
# (teams cannot create objects there). In E07 this line moves into the platform-gateway chart.
kubectl -n pathcreators-gateway patch gateway pathcreators --type merge \
  -p '{"spec":{"allowedListeners":{"namespaces":{"from":"Same"}}}}' >/dev/null

kubectl apply -f - <<EOF
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: apps-${event}
  namespace: pathcreators-gateway
  labels: { pathcreators.io/event: "${event}" }
spec:
  secretName: apps-${event}-tls
  dnsNames: ["*.${event}.apps.${zone}"]
  privateKey: { algorithm: ECDSA, size: 256, rotationPolicy: Always }
  issuerRef: { kind: ClusterIssuer, group: cert-manager.io, name: ${issuer} }
---
apiVersion: gateway.networking.k8s.io/v1
kind: ListenerSet
metadata:
  name: apps-${event}
  namespace: pathcreators-gateway
  labels: { pathcreators.io/event: "${event}" }
spec:
  parentRef:
    group: gateway.networking.k8s.io
    kind: Gateway
    name: pathcreators
  listeners:
    - name: https
      protocol: HTTPS
      port: 443
      hostname: "*.${event}.apps.${zone}"
      tls:
        mode: Terminate
        certificateRefs: [{ name: apps-${event}-tls }]
      allowedRoutes:
        namespaces:
          from: Selector
          selector:
            matchLabels:
              pathcreators.io/team-routes: allowed
              pathcreators.io/event: "${event}"
EOF
kubectl -n pathcreators-gateway wait certificate "apps-${event}" --for=condition=Ready --timeout=120s >/dev/null
mkdir -p "$SPIKE_RUN/events/$event"
echo "apps-${event}" >"$SPIKE_RUN/events/$event/gateway-name"
echo "https" >"$SPIKE_RUN/events/$event/gateway-section"
echo "event $event: certificate *.${event}.apps.${zone} ready, ListenerSet pathcreators-gateway/apps-${event}"
