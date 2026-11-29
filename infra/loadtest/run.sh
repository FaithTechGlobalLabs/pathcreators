#!/usr/bin/env bash
# Gateway load test on the local staging stand-in (E14.S2.T2). See
# docs/engineering/gateway-load-test.md.
#
#   infra/loadtest/run.sh up      # mocks, k6 image, platform overlay, seeded events
#   infra/loadtest/run.sh run     # k6 + a rolling restart + an upstream failover
#   infra/loadtest/run.sh down    # remove the events, the mocks and the overlay
#   infra/loadtest/run.sh all     # up, run, down
#   infra/loadtest/run.sh k6      # (re)build the k6 image only
#   infra/loadtest/run.sh overlay # re-apply the overlay (e.g. another GATEWAY_REPLICAS)
#
# It does NOT build or deploy the platform: it tests whatever backend image the release in
# pathcreators-system runs now (deploy the code under test first, e.g.
# `just deploy-local-staging`). `up` and `down` re-apply the chart from this checkout with
# that release's image (helm upgrade with values-local-staging.yaml, plus the overlay for
# `up`); nothing is ever rolled back, and the chart must match the deployed code.
#
# Knobs (environment): EVENTS, TEAMS (per event), BUILDERS (per team), GREEDY, LONG (teams),
# SCALE (share of the builder loops: 1 = D-04 medium, 2 events x 50 teams x 6 builders x
# STREAMS_PER_BUILDER), RAMP, STEADY, DIRECT_VUS, GREEDY_VUS_PER_TEAM, LONG_SECONDS,
# GATEWAY_REPLICAS (during the test), RESTART_AT / FAILOVER_AT (seconds after k6 starts;
# empty = skip), RESULTS (directory for the committed summary). Uses the PC_STAGING_*
# variables of the shared cluster.
#
# Secrets: the mock's API key, its TLS key and the builder tokens are generated for each run
# and stay in .run/loadtest (git-ignored) and in Secrets of the load test's namespace, which
# `down` deletes. Only summaries (no tokens) are written to RESULTS.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
here="$repo_root/infra/loadtest"
# shellcheck source=scripts/lib/local-staging-env.sh
. "$repo_root/scripts/lib/local-staging-env.sh"
export KUBECONFIG="$PC_STAGING_KUBECONFIG"

NS=pc-e14s2-loadtest
SYS=pathcreators-system
RUN_DIR="$repo_root/.run/loadtest"
EVIDENCE="$RUN_DIR/evidence"
RESULTS=${RESULTS:-"$here/results"}
SCALE=${SCALE:-1}
EVENTS=${EVENTS:-2}
TEAMS=${TEAMS:-50}
BUILDERS=${BUILDERS:-6}
GREEDY=${GREEDY:-2}
LONG=${LONG:-2}
LONG_SECONDS=${LONG_SECONDS:-300}
GATEWAY_REPLICAS=${GATEWAY_REPLICAS:-4}
# Optional: the gateway's access-cache time (gateway.accessCacheSeconds; empty = the chart's).
ACCESS_CACHE_SECONDS=${ACCESS_CACHE_SECONDS:-}
# Optional: database connections per gateway replica (gateway.databasePoolSize).
DB_POOL_SIZE=${DB_POOL_SIZE:-}
RAMP=${RAMP:-1m}
STEADY=${STEADY:-5m}
STREAMS_PER_BUILDER=${STREAMS_PER_BUILDER:-2}
DIRECT_VUS=${DIRECT_VUS:-20}
GREEDY_VUS_PER_TEAM=${GREEDY_VUS_PER_TEAM:-20}
RESTART_AT=${RESTART_AT-60}
FAILOVER_AT=${FAILOVER_AT-200}
# Pinned images: xk6 builds k6 v2.4.0 with xk6-sse v0.2.0 (Go modules checked against go.sum;
# one-line fix, see build_k6).
XK6_IMAGE=grafana/xk6:1.5.1@sha256:d1a2b492dd587d3d6e16bae37ec13ee7cbe2d6de89a700965ec4f453ee4d8c4f
K6_TAG=2.4.0-sse0.2.0-fix2
K6_PUSH="$PC_STAGING_PUSH_REGISTRY/pc-e14s2-k6-sse:$K6_TAG"
K6_PULL="$PC_STAGING_PULL_REGISTRY/pc-e14s2-k6-sse:$K6_TAG"
GATEWAY_HOST="gateway.$PC_STAGING_DOMAIN"
MOCKS=(pc-e14s2-mock-a pc-e14s2-mock-b)

say() { printf '==> %s\n' "$*"; }
render() { # render <template> KEY=VALUE...
  python3 - "$@" <<'PY'
import string, sys
template = open(sys.argv[1]).read()
values = dict(arg.split("=", 1) for arg in sys.argv[2:])
print(string.Template(template).substitute(values))
PY
}
overlay_args() {
  printf '%s\n' -f "$here/values-loadtest.yaml" --set "gateway.replicas=$GATEWAY_REPLICAS"
  if [ -n "$ACCESS_CACHE_SECONDS" ]; then
    printf '%s\n' --set "gateway.accessCacheSeconds=$ACCESS_CACHE_SECONDS"
  fi
  if [ -n "$DB_POOL_SIZE" ]; then
    printf '%s\n' --set "gateway.databasePoolSize=$DB_POOL_SIZE"
  fi
}

# Re-apply the platform chart with the release's current image (no --reuse-values: the chart
# in this checkout may have new defaults). Extra arguments are added to helm upgrade.
platform_upgrade() {
  local overrides
  overrides=$(helm -n "$SYS" get values pathcreators -o json | python3 -c '
import json, sys
v = json.load(sys.stdin)
image = v.get("image", {})
pairs = {"image.registry": image.get("registry"), "image.tag": image.get("tag"),
         "image.digests.backend": image.get("digests", {}).get("backend"),
         "image.digests.web": image.get("digests", {}).get("web"), "domain": v.get("domain")}
print(" ".join(f"--set-string={k}={val}" for k, val in pairs.items() if val))')
  # shellcheck disable=SC2086 # one word per --set-string
  helm upgrade pathcreators "$repo_root/infra/helm/pathcreators" -n "$SYS" \
    -f "$repo_root/infra/helm/pathcreators/values-local-staging.yaml" "$@" $overrides \
    --wait --timeout 15m >/dev/null
  kubectl -n "$SYS" rollout status deploy/pathcreators-gateway --timeout=600s
}

backend_image() {
  kubectl -n "$SYS" get deploy pathcreators-gateway -o jsonpath='{.spec.template.spec.containers[0].image}'
}

build_k6() {
  # xk6-sse v0.2.0 hands its client to the script as a pointer to a pointer, so `client.on`
  # is undefined under k6 v2 (every sse.open fails). We take the module source as the Go
  # toolchain downloads and checks it against go.sum / sum.golang.org, apply that one-line
  # fix (k6/xk6-sse-client.sed), and build k6 v2.4.0 with it, all in the pinned xk6 image.
  local dir="$RUN_DIR/k6build"
  mkdir -p "$dir"
  if [ ! -x "$dir/k6" ] || ! cmp -s "$here/k6/xk6-sse-client.sed" "$dir/xk6-sse-client.sed"; then
    say "building k6 v2.4.0 + xk6-sse v0.2.0 (patched) with $XK6_IMAGE"
    cp "$here/k6/xk6-sse-client.sed" "$dir/"
    docker run --rm --name pc-e14s2-xk6-build -u "$(id -u):$(id -g)" \
      -e GOCACHE=/xk6/.gocache -e GOPATH=/xk6/.gopath -e GOFLAGS=-modcacherw \
      -v "$dir:/xk6" -w /xk6 --entrypoint sh "$XK6_IMAGE" -c '
        set -e
        src=$(go mod download -json github.com/phymbert/xk6-sse@v0.2.0 |
          sed -n "s/.*\"Dir\": \"\(.*\)\",/\1/p")
        work=$(mktemp -d /xk6/src.XXXXXX)
        cp -r "$src" "$work/xk6-sse" && chmod -R u+w "$work/xk6-sse"
        sed -i -f /xk6/xk6-sse-client.sed "$work/xk6-sse/sse.go"
        grep -q "rt.ToValue(client))" "$work/xk6-sse/sse.go"
        xk6 build v2.4.0 --with "github.com/phymbert/xk6-sse=$work/xk6-sse" --output /xk6/k6'
  fi
  "$dir/k6" version | grep -q 'k6/x/sse' || { echo "k6 build lacks xk6-sse" >&2; exit 1; }
  cp "$here/k6/Dockerfile" "$dir/Dockerfile"
  docker build -q -t "$K6_PUSH" -f "$dir/Dockerfile" "$dir" >/dev/null
  docker push -q "$K6_PUSH" >/dev/null
  say "k6 image $K6_PULL (binary sha256 $(sha256sum "$dir/k6" | cut -c1-16)…)"
}

make_tls() {
  local tls="$RUN_DIR/tls"
  mkdir -p "$tls"
  (
    umask 077
    cd "$tls"
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 \
      -subj "/CN=pc-e14s2 load test CA" -keyout ca.key -out ca.crt 2>/dev/null
    local sans="DNS:${MOCKS[0]}.$NS.svc,DNS:${MOCKS[1]}.$NS.svc"
    openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=${MOCKS[0]}" \
      -keyout tls.key -out tls.csr 2>/dev/null
    openssl x509 -req -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 2 \
      -extfile <(printf 'subjectAltName=%s\nbasicConstraints=CA:FALSE\n' "$sans") \
      -out tls.crt 2>/dev/null
    python3 -c 'import secrets; print("sk-mock-" + secrets.token_urlsafe(24))' >api_key
  )
}

up() {
  [ "$(kubectl config current-context)" = "k3d-$PC_STAGING_CLUSTER" ] || {
    echo "wrong cluster: $(kubectl config current-context)" >&2; exit 1; }
  mkdir -p "$RUN_DIR" "$EVIDENCE"
  # A namespace from an earlier `down` may still be terminating.
  kubectl wait --for=delete "namespace/$NS" --timeout=600s 2>/dev/null || true
  if kubectl get namespace "$NS" >/dev/null 2>&1; then
    echo "namespace $NS still exists; run down first" >&2
    exit 1
  fi
  build_k6
  make_tls
  local image
  image=$(backend_image)
  say "namespace $NS, mocks on $image"
  kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n "$NS" create secret generic pc-e14s2-mock-tls --from-file="$RUN_DIR/tls/tls.crt" \
    --from-file="$RUN_DIR/tls/tls.key" --from-file="$RUN_DIR/tls/api_key" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n "$NS" create configmap pc-e14s2-mock-code --from-file="$here/mock_upstream.py" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  for name in "${MOCKS[@]}"; do
    render "$here/k8s/mock.yaml" NAMESPACE="$NS" BACKEND_IMAGE="$image" NAME="$name" |
      kubectl apply -f - >/dev/null
  done
  kubectl -n "$NS" rollout status deploy/"${MOCKS[0]}" --timeout=180s
  kubectl -n "$NS" rollout status deploy/"${MOCKS[1]}" --timeout=180s

  say "platform overlay (gateway trusts the mocks' CA and may reach them)"
  kubectl -n "$SYS" create configmap pc-e14s2-loadtest-ca --from-file=ca.crt="$RUN_DIR/tls/ca.crt" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  mapfile -t args < <(overlay_args)
  platform_upgrade "${args[@]}"

  say "seeding $EVENTS events x $TEAMS teams x $BUILDERS builders (+$GREEDY greedy, +$LONG long)"
  kubectl -n "$SYS" exec -i deploy/pathcreators-api -- python -c "$(cat "$here/seed.py")" seed \
    --events "$EVENTS" --teams "$TEAMS" --builders "$BUILDERS" --greedy "$GREEDY" \
    --long "$LONG" --mock-url "https://{name}.$NS.svc:8443" <"$RUN_DIR/tls/api_key" \
    >"$RUN_DIR/seed.out"
  chmod 600 "$RUN_DIR/seed.out"
  (umask 077 && sed -n 's/^SEED_JSON //p' "$RUN_DIR/seed.out" >"$RUN_DIR/loadtest.json")
  rm -f "${RUN_DIR:?}/seed.out"
  kubectl -n "$NS" create secret generic pc-e14s2-k6-config \
    --from-file=loadtest.json="$RUN_DIR/loadtest.json" --dry-run=client -o yaml |
    kubectl apply -f - >/dev/null
  # Upstream lists refresh every 30 s; wait for both mocks to be served.
  sleep 35
  say "ready"
}

sample_resources() { # until the k6 job ends
  while kubectl -n "$NS" get job pc-e14s2-k6 -o jsonpath='{.status.active}' 2>/dev/null | grep -q 1; do
    {
      printf '%s load=%s\n' "$(date -u +%H:%M:%S)" "$(cut -d' ' -f1-3 /proc/loadavg)"
      kubectl top pods -n "$SYS" -l app.kubernetes.io/component=gateway --no-headers 2>/dev/null
      kubectl top pods -n "$NS" --no-headers 2>/dev/null
      kubectl top pods -n envoy-gateway-system --no-headers 2>/dev/null | grep envoy-pathcreators
    } >>"$EVIDENCE/resources.log"
    sleep 10
  done
}

rolling_restart() {
  sleep "$RESTART_AT"
  local log="$EVIDENCE/restart.log"
  {
    echo "## rolling restart at $(date -u +%H:%M:%S) (k6 +${RESTART_AT}s)"
    kubectl -n "$SYS" get pods -l app.kubernetes.io/component=gateway -o wide --no-headers
  } >>"$log"
  # Collect the old pods' logs until they are gone (drain lines, the cut streams' usage
  # lines): the last 15 s every second, de-duplicated afterwards (`kubectl logs -f` needs an
  # inotify watch, and this host has none left).
  for pod in $(kubectl -n "$SYS" get pods -l app.kubernetes.io/component=gateway -o name); do
    (
      while kubectl -n "$SYS" logs "$pod" --since=15s >>"$RUN_DIR/podlog-${pod##*/}.log" 2>/dev/null; do
        sleep 1
      done
    ) &
  done
  {
    kubectl -n "$SYS" rollout restart deploy/pathcreators-gateway
    kubectl -n "$SYS" rollout status deploy/pathcreators-gateway --timeout=900s 2>&1
    echo "## rollout complete at $(date -u +%H:%M:%S)"
    kubectl -n "$SYS" get pods -l app.kubernetes.io/component=gateway -o wide --no-headers
  } >>"$log"
  wait # until every old pod is gone
  echo "## old pods gone at $(date -u +%H:%M:%S)" >>"$log"
}

failover() {
  sleep "$FAILOVER_AT"
  echo "## mock-a answers 529 for 45 s from $(date -u +%H:%M:%S) (k6 +${FAILOVER_AT}s)" \
    >>"$EVIDENCE/restart.log"
  kubectl -n "$NS" exec deploy/pc-e14s2-mock-a -- python -c '
import json, ssl, urllib.request
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
req = urllib.request.Request("https://127.0.0.1:8443/_fault", method="POST",
    data=json.dumps({"mode": "error529", "seconds": 45}).encode())
print(urllib.request.urlopen(req, context=ctx).read().decode())' >>"$EVIDENCE/restart.log"
}

run() {
  mkdir -p "$EVIDENCE" "$RESULTS"
  : >"$EVIDENCE/resources.log"
  : >"$EVIDENCE/restart.log"
  rm -f "${EVIDENCE:?}"/drain-*.log "${RUN_DIR:?}"/podlog-*.log
  local envoy_ip
  envoy_ip=$(kubectl -n envoy-gateway-system get svc pathcreators-gateway -o jsonpath='{.spec.clusterIP}')
  kubectl -n "$NS" create configmap pc-e14s2-k6-script --from-file="$here/k6/gateway.js" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n "$NS" delete job pc-e14s2-k6 --ignore-not-found --wait >/dev/null
  render "$here/k8s/k6-job.yaml" NAMESPACE="$NS" K6_IMAGE="$K6_PULL" ENVOY_IP="$envoy_ip" \
    GATEWAY_HOST="$GATEWAY_HOST" SCALE="$SCALE" RAMP="$RAMP" STEADY="$STEADY" \
    STREAMS_PER_BUILDER="$STREAMS_PER_BUILDER" DIRECT_VUS="$DIRECT_VUS" \
    GREEDY_VUS_PER_TEAM="$GREEDY_VUS_PER_TEAM" LONG_SECONDS="$LONG_SECONDS" |
    kubectl apply -f - >/dev/null
  say "k6 started at $(date -u +%H:%M:%S): scale $SCALE, ramp $RAMP, steady $STEADY"
  until kubectl -n "$NS" get pods -l app=pc-e14s2-k6 -o name 2>/dev/null | grep -q pod/; do sleep 1; done
  kubectl -n "$NS" wait --for=condition=ready pod -l app=pc-e14s2-k6 --timeout=180s >/dev/null
  local pids=()
  sample_resources & pids+=($!)
  [ -n "$RESTART_AT" ] && { rolling_restart & pids+=($!); }
  [ -n "$FAILOVER_AT" ] && { failover & pids+=($!); }
  until kubectl -n "$NS" get job pc-e14s2-k6 \
    -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do
    sleep 10
  done
  local status
  status=$(kubectl -n "$NS" get job pc-e14s2-k6 -o jsonpath='{.status.conditions[*].type}')
  case "$status" in *Failed*) status=failed ;; *) status=complete ;; esac
  kubectl -n "$NS" logs job/pc-e14s2-k6 >"$EVIDENCE/k6.log" 2>&1
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  say "usage records and leases"
  kubectl -n "$SYS" exec -i deploy/pathcreators-api -- python -c "$(cat "$here/seed.py")" report |
    sed -n 's/^REPORT_JSON //p' >"$EVIDENCE/report.json"
  python3 - "$EVIDENCE" "$RESULTS" "$RUN_DIR" "$status" <<'PY'
import json, re, sys
from datetime import datetime, timezone
from pathlib import Path
evidence, results, run_dir = (Path(p) for p in sys.argv[1:4])
status = sys.argv[4]
log = (evidence / "k6.log").read_text()
summary = re.search(r"===SUMMARY_JSON===\n(.*?)\n===END===", log, re.S)
md = re.search(r"(# Gateway load test summary.*?)\n===SUMMARY_JSON===", log, re.S)
if summary and md:
    (results / "summary.json").write_text(summary.group(1) + "\n")
    (results / "summary.md").write_text(md.group(1).rstrip() + "\n")
else:
    # k6 died before handleSummary (OOM, a crash, a deleted pod): say so, so no earlier
    # run's summary is left looking current.
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tail = "\n".join(log.splitlines()[-20:])
    (results / "summary.md").write_text(
        "# Gateway load test summary (E14.S2)\n\n"
        f"**No summary: k6 ended before writing it** ({when}, Job {status}). "
        "This run's results are incomplete; see the last lines of the k6 log:\n\n"
        f"```\n{tail}\n```\n"
    )
    (results / "summary.json").write_text(
        json.dumps({"status": "no summary", "job": status, "at": when}, indent=2) + "\n"
    )
# Evidence without secrets or ids: timelines, drain lines, resource samples, counts.
for name in ["restart.log", "resources.log", "report.json"]:
    src = evidence / name
    if src.exists():
        (results / name).write_text(src.read_text())
drain_out, cut_out = [], []
keep = ("outcome", "status", "duration_s", "output_estimated", "cost_micros",
        "quota_reserved_micros", "upstream", "timestamp")
for raw in sorted(run_dir.glob("podlog-*.log")):
    pod = raw.stem.removeprefix("podlog-")
    seen, lines = set(), []
    for line in raw.read_text().splitlines():
        if line not in seen:
            seen.add(line)
            lines.append(line)
    drain_out.append(f"### {pod}")
    drain_out += [l for l in lines if re.search(r"gateway\.drain|gateway\.shutdown|Shutting down|Finished server", l)]
    cut = []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("event") == "gateway.request" and rec.get("outcome") == "drained":
            cut.append({k: rec.get(k) for k in keep})
    failed = sum(1 for l in lines if "metering.settle_failed" in l or "usage_sink_timeout" in l)
    cut_out.append(f"### {pod}: {len(cut)} streams cut at the bound, {failed} settle failures")
    cut_out += [json.dumps(c) for c in cut]
(results / "drain.log").write_text("\n".join(drain_out) + "\n")
(results / "cut-streams.log").write_text("\n".join(cut_out) + "\n")
warn = [l for l in log.splitlines() if "dropped:" in l]
(results / "k6-dropped.log").write_text("\n".join(warn[:200]) + ("\n" if warn else ""))
retry = [l for l in log.splitlines() if "retryable:" in l]
(results / "k6-retryable.log").write_text("\n".join(retry[:200]) + ("\n" if retry else ""))
PY
  say "results in ${RESULTS#"$repo_root"/}"
  cat "$RESULTS/summary.md"
  if [ "$status" = failed ]; then
    # k6 exits non-zero when a threshold fails (99) or it crashed: the Job failed.
    echo "run.sh: the k6 Job failed (thresholds not met, or k6 crashed); see $RESULTS/summary.md" >&2
    exit 1
  fi
}

down() {
  say "removing the seeded events, the overlay and the namespace"
  kubectl -n "$SYS" exec -i deploy/pathcreators-api -- python -c "$(cat "$here/seed.py")" teardown
  platform_upgrade  # the release's image again, without the overlay (never a rollback)
  kubectl -n "$SYS" delete configmap pc-e14s2-loadtest-ca --ignore-not-found
  kubectl delete namespace "$NS" --ignore-not-found --wait=false
  rm -rf "${RUN_DIR:?}/tls" "${RUN_DIR:?}/loadtest.json"
}

case "${1:-}" in
  k6) build_k6 ;;
  overlay) mapfile -t args < <(overlay_args); platform_upgrade "${args[@]}" ;;
  up) up ;;
  run) run ;;
  down) down ;;
  all) up; run; down ;;
  *) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
