#!/usr/bin/env bash
# Observability demo on local staging (E14.S3). Proves, against the in-cluster stand-ins:
#
#   errors   an API exception and a browser error envelope reach the "Sentry" ops stub;
#   alerts   killing the API pod (and killing it again as it returns) fires
#            PathCreatorsApiDown / PathCreatorsEndpointDown; Alertmanager delivers it to the
#            webhook receiver (the ops stub) and the resolved notification follows;
#   gateway  killing one of the two AI gateway pods while the namespace has no room for a
#            replacement fires PathCreatorsGatewayNotRedundant (NFR-05), and the Gateways
#            dashboard's panels (ready pods, healthy Envoy backends) drop from 2 to 1.
#
#   scripts/observability-demo.sh [errors|alerts|gateway|all]   (default: all)
#   just observability-demo [errors|alerts|gateway|all]
#
# Needs local staging up with the app deployed (just local-staging-up; just
# deploy-local-staging). Uses the same PC_STAGING_* variables as scripts/local-staging.sh.
# Port-forwards bind 127.0.0.1 on PC_DEMO_PORT (default 59130) and PC_DEMO_PORT+1.
#
# On local staging PATHCREATORS_SENTRY_DSN (ConfigMap pathcreators-environment, written by
# Terraform) points the API at the ops stub; "errors" restarts the API only if it started
# without it. "gateway" adds a ResourceQuota to pathcreators-system for a few minutes (no new
# pods there meanwhile) and removes it again, even if interrupted.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=scripts/lib/local-staging-env.sh
. "$repo_root/scripts/lib/local-staging-env.sh"
export KUBECONFIG="$PC_STAGING_KUBECONFIG"
ns=pathcreators-system
mon=monitoring
stub_port=${PC_DEMO_PORT:-59130}
prom_port=$((stub_port + 1))
what=${1:-all}
pids=()

say() { printf '\n==> %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
quota=observability-demo-no-room
cleanup() {
  kubectl -n "$ns" delete resourcequota "$quota" --ignore-not-found >/dev/null 2>&1 || true
  for p in ${pids[@]+"${pids[@]}"}; do kill "$p" 2>/dev/null || true; done
}
trap cleanup EXIT

k3d kubeconfig get "$PC_STAGING_CLUSTER" >"$KUBECONFIG" 2>/dev/null || fail "no cluster $PC_STAGING_CLUSTER"
ca="$repo_root/.run/${PC_STAGING_CLUSTER}-ca.crt"
"$repo_root/scripts/local-staging.sh" ca >"$ca"
curl_app() { curl -sS --cacert "$ca" "$@"; }

forward() { # forward <namespace> <service> <local port> <remote port>
  kubectl -n "$1" port-forward "svc/$2" "$3:$4" --address 127.0.0.1 >/dev/null 2>&1 &
  pids+=($!)
  for _ in $(seq 1 50); do curl -s -o /dev/null "http://127.0.0.1:$3/" && return 0; sleep 0.2; done
  fail "port-forward to $1/$2 did not come up"
}

stub_events() { curl -s "http://127.0.0.1:$stub_port/events?kind=$1"; }

wait_for() { # wait_for <seconds> <description> <command…>
  local deadline=$(($(date +%s) + $1)) what=$2
  shift 2
  until "$@"; do
    [ "$(date +%s)" -lt "$deadline" ] || fail "timed out waiting for: $what"
    sleep 3
  done
}

forward "$mon" ops-stub "$stub_port" 8080
forward "$mon" kps-prometheus "$prom_port" 9090

errors_demo() {
  say "Errors: the API reports to the Sentry stand-in (PATHCREATORS_SENTRY_DSN from pathcreators-environment)"
  sentry_on() { [ "$(curl_app "$PC_STAGING_URL/api/observability/client-config" | jq -r .sentry.enabled)" = "true" ]; }
  if ! sentry_on; then
    echo "the API started before sentry_dsn existed; restarting it"
    kubectl -n "$ns" rollout restart deploy/pathcreators-api >/dev/null
    kubectl -n "$ns" rollout status deploy/pathcreators-api --timeout=180s >/dev/null
  fi

  local enabled
  enabled=$(curl_app "$PC_STAGING_URL/api/observability/client-config" | jq -r .sentry.enabled)
  [ "$enabled" = "true" ] || fail "client-config says Sentry is off"
  echo "client-config: enabled, browser gets the placeholder DSN and the /api tunnel"

  say "Errors: raise an exception in the API (POST /api/observability/debug/error)"
  local code seen
  # The stub keeps earlier runs' events: wait for one more than there are now.
  seen=$(stub_events sentry | jq '[.[].events[] | select(.component=="api" and .exception=="RuntimeError")] | length')
  code=$(curl_app -o /dev/null -w '%{http_code}' -X POST "$PC_STAGING_URL/api/observability/debug/error")
  [ "$code" = "500" ] || fail "expected 500 from the debug endpoint, got $code"
  api_event() { stub_events sentry | jq -e --argjson n "$seen" '[.[].events[] | select(.component=="api" and .exception=="RuntimeError")] | length > $n' >/dev/null; }
  wait_for 60 "the API exception at the ops stub" api_event
  stub_events sentry | jq -c '[.[].events[] | select(.component=="api")][-1]'

  say "Errors: a browser error envelope through the public tunnel"
  local id payload body
  id=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
  payload=$(printf '{"event_id":"%s","platform":"javascript","environment":"staging","exception":{"values":[{"type":"TypeError","value":"demo: x is undefined"}]}}' "$id")
  body=$(printf '{"event_id":"%s","dsn":"https://browser@sentry.invalid/0"}\n{"type":"event"}\n%s\n' "$id" "$payload")
  code=$(curl_app -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: text/plain;charset=UTF-8' \
    --data-binary "$body" "$PC_STAGING_URL/api/observability/sentry-tunnel")
  [ "$code" = "200" ] || fail "tunnel answered $code"
  browser_event() { stub_events sentry | jq -e --arg id "$id" '[.[].events[] | select(.event_id==$id)] | length > 0' >/dev/null; }
  wait_for 30 "the browser event at the ops stub" browser_event
  stub_events sentry | jq -c --arg id "$id" '[.[].events[] | select(.event_id==$id)][0]'
  echo "errors: OK"
}

prom() { curl -s --get "http://127.0.0.1:$prom_port/api/v1/query" --data-urlencode "query=$1"; }

alerts_demo() {
  say "Alerts: Prometheus sees the API and the uptime probes"
  api_up() { prom 'up{job="pathcreators-api"}' | jq -e '.data.result[0].value[1]=="1"' >/dev/null; }
  probes_ok() { prom 'min(probe_success{job="probe/pathcreators-system/pathcreators-uptime"})' | jq -e '.data.result[0].value[1]=="1"' >/dev/null; }
  wait_for 180 "the API target up" api_up
  wait_for 180 "all uptime probes succeeding" probes_ok
  prom 'probe_success{job="probe/pathcreators-system/pathcreators-uptime"}' |
    jq -r '.data.result[] | "  probe \(.metric.target): \(.value[1])  \(.metric.instance)"'

  local before started
  before=$(stub_events alert | jq length)
  started=$(date +%s)
  say "Alerts: kill the API pod, and keep killing it as it comes back (a crash-looping API)"
  firing() {
    kubectl -n "$ns" delete pod -l app.kubernetes.io/component=api --wait=false >/dev/null 2>&1 || true
    stub_events alert | jq -e --argjson n "$before" \
      '.[$n:] | [.[] | select(.status=="firing") | .alerts[] | select(.name=="PathCreatorsEndpointDown" or .name=="PathCreatorsApiDown")] | length > 0' >/dev/null
  }
  wait_for 300 "a firing alert at the webhook receiver" firing
  echo "fired and delivered $(($(date +%s) - started))s after the first kill:"
  stub_events alert | jq -c --argjson n "$before" '.[$n:][] | select(.status=="firing") | .alerts[] | {name, status, severity, summary}' | sort -u

  say "Alerts: stop killing; wait for the resolved notification"
  kubectl -n "$ns" rollout status deploy/pathcreators-api --timeout=180s >/dev/null
  resolved() {
    stub_events alert | jq -e --argjson n "$before" \
      '.[$n:] | [.[] | .alerts[] | select(.status=="resolved" and (.name=="PathCreatorsEndpointDown" or .name=="PathCreatorsApiDown"))] | length > 0' >/dev/null
  }
  wait_for 300 "a resolved notification" resolved
  echo "resolved $(($(date +%s) - started))s after the first kill"
  echo "alerts: OK"
}

# The Gateways dashboard's PromQL for the two panels that should react.
panel_ready='sum(kube_deployment_status_replicas_available{namespace="pathcreators-system",deployment="pathcreators-gateway"})'
panel_backends='sum(envoy_cluster_membership_healthy{envoy_cluster_name=~"httproute/pathcreators-system/pathcreators-gateway/.*"})'
panel_value() { prom "$1" | jq -r '.data.result[0].value[1] // "none"'; }
show_panels() {
  printf '  %-34s %s\n' "Gateway pods (ready):" "$(panel_value "$panel_ready")" \
    "Healthy backends (Envoy):" "$(panel_value "$panel_backends")"
}

gateway_demo() {
  say "Gateway: the dashboard before (2 ready pods, 2 healthy Envoy backends)"
  two_ready() { [ "$(panel_value "$panel_ready")" = "2" ] && [ "$(panel_value "$panel_backends")" = "2" ]; }
  wait_for 180 "2 ready gateway pods on the dashboard" two_ready
  show_panels

  local before started pods victim
  before=$(stub_events alert | jq length)
  # No room for a replacement: cap the namespace's pods at what is left after the kill.
  pods=$(kubectl -n "$ns" get pods --field-selector=status.phase!=Succeeded,status.phase!=Failed --no-headers | wc -l | tr -d ' ')
  kubectl -n "$ns" create resourcequota "$quota" --hard="pods=$((pods - 1))" >/dev/null
  victim=$(kubectl -n "$ns" get pods -l app.kubernetes.io/component=gateway \
    --sort-by=.metadata.creationTimestamp -o name | head -1)
  started=$(date +%s)
  say "Gateway: kill $victim (the namespace has no room for its replacement)"
  kubectl -n "$ns" delete "$victim" --wait=false >/dev/null

  one_ready() { [ "$(panel_value "$panel_ready")" = "1" ] && [ "$(panel_value "$panel_backends")" = "1" ]; }
  wait_for 120 "the dashboard to show 1 ready pod" one_ready
  echo "the dashboard after $(($(date +%s) - started))s:"
  show_panels

  not_redundant() {
    stub_events alert | jq -e --argjson n "$before" \
      '.[$n:] | [.[] | select(.status=="firing") | .alerts[] | select(.name=="PathCreatorsGatewayNotRedundant")] | length > 0' >/dev/null
  }
  wait_for 300 "PathCreatorsGatewayNotRedundant at the webhook receiver" not_redundant
  echo "fired and delivered $(($(date +%s) - started))s after the kill:"
  stub_events alert | jq -c --argjson n "$before" '[.[$n:][] | select(.status=="firing") | .alerts[] | select(.name=="PathCreatorsGatewayNotRedundant") | {name, status, severity, summary}][0]'

  say "Gateway: give the namespace room again; wait for 2 pods and the resolved notification"
  kubectl -n "$ns" delete resourcequota "$quota" >/dev/null
  # The ReplicaSet retries with back-off; a restart makes it try at once.
  kubectl -n "$ns" rollout restart deploy/pathcreators-gateway >/dev/null
  kubectl -n "$ns" rollout status deploy/pathcreators-gateway --timeout=180s >/dev/null
  gw_resolved() {
    stub_events alert | jq -e --argjson n "$before" \
      '.[$n:] | [.[] | .alerts[] | select(.status=="resolved" and .name=="PathCreatorsGatewayNotRedundant")] | length > 0' >/dev/null
  }
  wait_for 300 "the resolved notification" gw_resolved
  wait_for 120 "2 ready gateway pods on the dashboard" two_ready
  show_panels
  echo "resolved $(($(date +%s) - started))s after the kill"
  echo "gateway: OK"
}

case "$what" in
  errors) errors_demo ;;
  alerts) alerts_demo ;;
  gateway) gateway_demo ;;
  all) errors_demo; alerts_demo; gateway_demo ;;
  *) sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
