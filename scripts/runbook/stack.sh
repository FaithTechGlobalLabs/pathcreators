#!/usr/bin/env bash
# Start or stop the stand-in "staging" for the runbook rehearsal (E15.S1, ADR-011).
#
#   scripts/runbook/stack.sh up      # fakes, `just up` (API, web, Postgres, Redis, Mailpit),
#                                    # the worker (orchestrator on k3d pc-e01s2) and the AI gateway
#   scripts/runbook/stack.sh down    # tears all of it down: stops every process, wipes the
#                                    # stack's database volume (`just reset`), deletes what the
#                                    # rehearsal made on pc-e01s2, removes the worker's secrets
#   scripts/runbook/stack.sh status
#   scripts/runbook/stack.sh restart-worker   # after a settings change (e.g. the teams-DB CA)
#
# PC_RUNBOOK_NO_DB_CA=1 starts the worker without the teams-database CA, which reproduces the
# "Setup failed: Database" case the rehearsal used for the support playbook.
#
# On pc-e01s2 the rehearsal makes team namespaces pc-e15s1-team-* (labelled
# pathcreators.io/test-run=pc-e15s1) and, in pathcreators-gateway, the event's ListenerSet,
# Certificate (labelled pathcreators.io/event=<event id>) and TLS secret apps-<event hex>-tls.
# `down` deletes all of them, always with the pc-e01s2 kubeconfig and context. Team databases
# live in this stack's own Postgres (prefix pce15s1_t_) and go with its volume.
# Linux only (it uses setsid), like the rehearsal host; the product scripts stay portable.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo_root"
set -a
# shellcheck source=rehearsal.env
. scripts/runbook/rehearsal.env
set +a

state="$repo_root/.run/runbook"
mkdir -p "$state"
export KUBECONFIG="$state/pc-e01s2.kubeconfig"
export PATHCREATORS_KUBERNETES_KUBECONFIG="$KUBECONFIG"
export PATHCREATORS_SECRETS_DIR="$repo_root/.secrets:$state/github-secrets:$state/worker-secrets"
export PATHCREATORS_TEAM_CLOSE_DUMP_DIR="$state/dumps"
api="http://127.0.0.1:$PC_API_PORT"

say() { printf '==> %s\n' "$*"; }

start_bg() { # name, dir, command...
  local name=$1 dir=$2
  shift 2
  if [ -f "$state/$name.pid" ] && kill -0 "$(cat "$state/$name.pid")" 2>/dev/null; then
    say "$name already running"
    return
  fi
  (cd "$dir" && exec setsid "$@" >"$state/$name.log" 2>&1 </dev/null) &
  echo $! >"$state/$name.pid"
  say "$name started (log .run/runbook/$name.log)"
}

stop_bg() {
  local pidfile="$state/$1.pid"
  [ -f "$pidfile" ] || return 0
  local pid
  pid=$(cat "$pidfile")
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
  kill -KILL -- "-$pid" 2>/dev/null || true
  : >"$pidfile"
  say "$1 stopped"
}

wait_for() { # url, seconds
  for _ in $(seq 1 "$2"); do curl -fsS -o /dev/null "$1" 2>/dev/null && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2
  return 1
}

cmd_up() {
  k3d kubeconfig get pc-e01s2 >"$KUBECONFIG"
  chmod 600 "$KUBECONFIG"
  mkdir -p "$state/dumps" "$state/worker-secrets"
  chmod 700 "$state/dumps" "$state/worker-secrets"

  start_bg fakes backend env PYTHONPATH="$repo_root/backend" uv run --frozen python "$repo_root/scripts/runbook/fakes.py" \
    --api-url "$api" --github-port "$PC_RUNBOOK_GITHUB_PORT" \
    --upstream-ports "$PC_RUNBOOK_UPSTREAM_PORTS" --chat-port "$PC_RUNBOOK_CHAT_PORT" \
    --state-dir "$state"
  if ! wait_for "http://127.0.0.1:$PC_RUNBOOK_GITHUB_PORT/_fake/health" 60; then
    stop_bg fakes
    return 1
  fi

  if ! just up; then
    say "just up failed: stopping the fakes"
    stop_bg fakes
    return 1
  fi

  # The worker's teams-database admin: this stack's own Postgres (a stand-in for doadmin).
  local db_url
  db_url=$(cat .secrets/database_migrations_url)  # the owner role, not the app role
  printf '%s' "${db_url/+asyncpg/}" >"$state/worker-secrets/teams_database_admin_url"
  chmod 600 "$state/worker-secrets/teams_database_admin_url"

  # A CA for the teams database: team apps get it as ca.crt (sslmode=verify-full). The
  # rehearsal's Postgres has no TLS, so any CA will do; without one, "Database" setup fails.
  if [ ! -s "$state/teams-db-ca.crt" ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj "/CN=pc-e15s1 teams db CA" \
      -keyout "$state/worker-secrets/teams-db-ca.key" -out "$state/teams-db-ca.crt" 2>/dev/null
  fi
  if [ "${PC_RUNBOOK_NO_DB_CA:-}" != 1 ]; then
    export PATHCREATORS_TEAMS_DATABASE_CA_FILE="$state/teams-db-ca.crt"
  fi
  PATHCREATORS_ORCHESTRATOR_ENABLED=true \
    start_bg worker backend uv run --frozen python -m pathcreators.jobs
  start_bg gateway backend uv run --frozen uvicorn pathcreators.gateway.app:create_app \
    --factory --host 127.0.0.1 --port "$PC_RUNBOOK_GATEWAY_PORT" --no-access-log
  wait_for "http://127.0.0.1:$PC_RUNBOOK_GATEWAY_PORT/healthz" 60
  say "Rehearsal stack is up: web http://127.0.0.1:$PC_WEB_PORT, Mailpit http://127.0.0.1:$PC_MAILPIT_UI_PORT"
}

kube() { kubectl --kubeconfig "$KUBECONFIG" --context k3d-pc-e01s2 "$@"; }

cleanup_cluster() {
  [ -s "$KUBECONFIG" ] || k3d kubeconfig get pc-e01s2 >"$KUBECONFIG"
  kube delete namespace -l pathcreators.io/test-run=pc-e15s1 --wait=false
  local event_id="" hex
  if [ -s "$state/rehearsal.json" ]; then
    event_id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ids"].get("event", ""))' \
      "$state/rehearsal.json")
  fi
  if [ -n "$event_id" ]; then
    hex=${event_id//-/}
    kube -n pathcreators-gateway delete listenersets.gateway.networking.k8s.io,certificates.cert-manager.io \
      -l "pathcreators.io/event=$event_id" --ignore-not-found
    kube -n pathcreators-gateway delete secret "apps-$hex-tls" --ignore-not-found
  else
    say "no event id in .run/runbook/rehearsal.json: nothing to delete in pathcreators-gateway"
  fi
}

cmd_down() {
  stop_bg gateway
  stop_bg worker
  just reset
  stop_bg fakes
  cleanup_cluster
  # The copied database owner URL and the stand-in CA key must not outlive the stack.
  rm -f "${state:?}/worker-secrets/teams_database_admin_url" "${state:?}/worker-secrets/teams-db-ca.key"
  say "Rehearsal stack torn down"
}

cmd_status() {
  local name
  for name in fakes worker gateway; do
    if [ -s "$state/$name.pid" ] && kill -0 "$(cat "$state/$name.pid")" 2>/dev/null; then
      echo "$name: running"
    else
      echo "$name: stopped"
    fi
  done
  just status
}

case "${1:-}" in
  up) cmd_up ;;
  down) cmd_down ;;
  status) cmd_status ;;
  restart-worker)
    stop_bg worker
    cmd_up
    ;;
  *)
    echo "usage: $0 up|down|status|restart-worker" >&2
    exit 2
    ;;
esac
