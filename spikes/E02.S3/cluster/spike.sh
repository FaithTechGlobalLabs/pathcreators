#!/usr/bin/env bash
# E02.S3 cluster + DB spike (ADR-005): one command to build, demo, verify and tear down.
#
#   spikes/E02.S3/cluster/spike.sh up        k3d cluster pc-e02s3 via the platform's own
#                                            scripts/local-staging.sh (Envoy Gateway, cert-manager,
#                                            platform Postgres/Redis from infra/terraform/envs/local),
#                                            then the spike's cluster-wide parts (teams Postgres,
#                                            admission policy)
#   spikes/E02.S3/cluster/spike.sh provision EVENT TEAM...   event TLS + team namespaces + DBs
#   spikes/E02.S3/cluster/spike.sh github EVENT TEAM...      fake GitHub: repo from template,
#                                            invites, accept webhooks, Actions secrets
#   spikes/E02.S3/cluster/spike.sh deploy EVENT TEAM         the "GitHub Actions" run for TEAM
#   spikes/E02.S3/cluster/spike.sh verify EVENT TEAM_A TEAM_B   isolation, RBAC, quota, TLS, DB checks
#   spikes/E02.S3/cluster/spike.sh all       up + everything above for event "bn1", teams
#                                            "lumen" and "orbit"; writes evidence/*.txt
#   spikes/E02.S3/cluster/spike.sh down      stop the fake GitHub, delete cluster and registry
#
# On a host whose inotify limit is used up, run it in a VM: cluster/vm.sh all.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"

evidence="$spike_dir/evidence"
mkdir -p "$evidence"

need() { command -v "$1" >/dev/null || { echo "$1 is not installed" >&2; exit 1; }; }

platform_extras() {
  # Cluster-wide parts the spike adds on top of envs/local. In E07 these move into Terraform
  # (teams DB is DO Managed Postgres there) and the team-namespace chart.
  local pw_file="$SPIKE_RUN/teams-db-admin-password"
  [ -s "$pw_file" ] || (umask 077 && openssl rand -hex 24 >"$pw_file")
  kubectl apply -f "$here/manifests/teams-db.yaml" >/dev/null
  kubectl -n pathcreators-teams-db wait certificate/teams-postgres --for=condition=Ready --timeout=120s >/dev/null
  kubectl -n pathcreators-teams-db create secret generic teams-db-admin \
    --from-file=password="$pw_file" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl apply -f "$here/manifests/team-policies.yaml" >/dev/null
  kubectl -n pathcreators-teams-db rollout status statefulset/teams-postgres --timeout=180s
  for _ in $(seq 1 30); do
    kubectl -n pathcreators-teams-db exec teams-postgres-0 -- pg_isready -q -U teams_admin -d postgres && break
    sleep 2
  done
  kubectl -n pathcreators-teams-db exec -i teams-postgres-0 -- psql -q -U teams_admin -d postgres <"$here/manifests/teams-db-init.sql"
}

start_fake_github() {
  if [ -f "$SPIKE_RUN/fakegh.pid" ] && kill -0 "$(cat "$SPIKE_RUN/fakegh.pid")" 2>/dev/null; then return; fi
  (cd "$spike_dir" && uv sync --locked --quiet)
  # The fake GitHub and the orchestrator's webhook receiver; state in .run/e02s3/fakegh.
  nohup "$spike_dir/.venv/bin/python" "$spike_dir/scripts/fakegh_serve.py" \
    --port "$PC_FAKE_GITHUB_PORT" --receiver-port "$PC_WEBHOOK_RECEIVER_PORT" \
    --template "$spike_dir/sample-app" --state-dir "$SPIKE_RUN/fakegh" >"$SPIKE_RUN/fakegh.log" 2>&1 &
  echo $! >"$SPIKE_RUN/fakegh.pid"
  for _ in $(seq 1 50); do
    curl -fs "http://127.0.0.1:$PC_FAKE_GITHUB_PORT/_fake/health" >/dev/null 2>&1 && return
    sleep 0.2
  done
  echo "fake GitHub did not start; see $SPIKE_RUN/fakegh.log" >&2
  exit 1
}

stop_fake_github() {
  if [ -f "$SPIKE_RUN/fakegh.pid" ]; then
    kill "$(cat "$SPIKE_RUN/fakegh.pid")" 2>/dev/null || true
    rm -f "$SPIKE_RUN/fakegh.pid"
  fi
}

cmd=${1:-}
shift || true
# Every step but "up" (which creates the kubeconfig) first checks it really targets pc-e02s3.
[ "$cmd" = up ] || guard_cluster
case "$cmd" in
  up)
    need k3d; need kubectl; need helm; need terraform; need docker; need envsubst; need openssl
    "$repo_root/scripts/local-staging.sh" up
    guard_cluster
    platform_extras
    ;;
  extras)
    platform_extras
    ;;
  provision)
    event=$1; shift
    "$here/provision-event.sh" "$event"
    for team in "$@"; do "$here/provision-team.sh" "$event" "$team"; done
    ;;
  github)
    start_fake_github
    event=$1; shift
    (cd "$spike_dir" && .venv/bin/python scripts/github_flow.py --event "$event" "$@")
    ;;
  deploy)
    start_fake_github
    "$here/run-workflow.sh" "$1" "$2"
    ;;
  verify)
    "$here/verify.sh" "$@"
    ;;
  all)
    started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    log() { sed -u 's/\x1b\[[0-9;]*m//g' | tee "$evidence/$1"; }  # evidence without colour codes
    "$0" up 2>&1 | log 01-up.txt
    "$0" provision bn1 lumen orbit 2>&1 | log 02-provision.txt
    "$0" github bn1 lumen orbit 2>&1 | log 03-github.txt
    { "$0" deploy bn1 lumen && "$0" deploy bn1 orbit; } 2>&1 | log 04-deploy.txt
    "$0" verify bn1 lumen orbit 2>&1 | log 05-verify.txt
    echo "spike run ${started} .. $(date -u +%Y-%m-%dT%H:%M:%SZ) on cluster ${PC_STAGING_CLUSTER}" | tee "$evidence/00-run.txt"
    ;;
  down)
    stop_fake_github
    "$repo_root/scripts/local-staging.sh" down
    rm -rf "$SPIKE_RUN"/{fakegh,teams,events,teams-db-admin-password,ca.crt,big.yaml,third.yaml,github-summary.json}
    ;;
  *)
    sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
