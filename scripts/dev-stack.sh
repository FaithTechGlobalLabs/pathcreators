#!/usr/bin/env bash
# Local PathCreators stack: backing services in Docker Compose (project "pc"), the API and
# the web app as host processes in the background (logs and pids in .run/).
#
#   scripts/dev-stack.sh up | down | reset | status | logs [api|web]
#
# Used by `just up`, `just down`, `just reset`, `just status`, `just logs`.
#
# Portable: runs on Linux and on macOS's stock bash 3.2 with BSD tools. Keep it that way: no
# bash 4+ features (${x^^}, associative arrays, mapfile, &>>, |&), no GNU-only flags, no
# setsid without the perl fallback below. `just test` runs scripts/test-dev-stack.sh.
set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo_root"

: "${PC_POSTGRES_PORT:=58432}"
: "${PC_REDIS_PORT:=58379}"
: "${PC_MAILPIT_SMTP_PORT:=58025}"
: "${PC_MAILPIT_UI_PORT:=58026}"
: "${PC_API_PORT:=58000}"
: "${PC_WEB_PORT:=58173}"
export PC_POSTGRES_PORT PC_REDIS_PORT PC_MAILPIT_SMTP_PORT PC_MAILPIT_UI_PORT PC_API_PORT PC_WEB_PORT

run_dir="$repo_root/.run"
secrets_dir="$repo_root/.secrets"
api_url="http://127.0.0.1:${PC_API_PORT}"
web_url="http://127.0.0.1:${PC_WEB_PORT}"

say() { printf '==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

compose() {
  # The dev-only Postgres password is read from its secret file; never echoed.
  local password=""
  [ -f "$secrets_dir/postgres_password" ] && password=$(<"$secrets_dir/postgres_password")
  PC_POSTGRES_PASSWORD="${password:-unset}" docker compose --project-directory "$repo_root" "$@"
}

port_in_use() {
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

is_running() {
  local pidfile="$run_dir/$1.pid"
  [ -f "$pidfile" ] && kill -0 "$(<"$pidfile")" 2>/dev/null
}

wait_for_url() {
  local name=$1 url=$2 seconds=$3
  for _ in $(seq 1 $((seconds * 4))); do
    if curl -fsS -o /dev/null "$url" 2>/dev/null; then return 0; fi
    if ! is_running "$name"; then
      echo "--- last lines of .run/$name.log ---" >&2
      tail -n 30 "$run_dir/$name.log" >&2 || true
      die "$name exited during start-up (full log: .run/$name.log)"
    fi
    sleep 0.25
  done
  tail -n 30 "$run_dir/$name.log" >&2 || true
  die "$name did not answer on $url within ${seconds}s (log: .run/$name.log)"
}

upper() { printf '%s' "$1" | tr '[:lower:]' '[:upper:]'; }

# Prints how to run a program as the leader of a new process group (setsid or perl), so
# `stop_process` can signal the server and every child it spawns at once. Linux has setsid;
# macOS does not, but always ships perl. PC_DEV_DETACH=setsid|perl forces one (tests).
detach_prefix() {
  local how=${PC_DEV_DETACH:-}
  if [ -z "$how" ]; then
    if command -v setsid >/dev/null 2>&1; then how=setsid; else how=perl; fi
  fi
  case "$how" in
    setsid) echo setsid ;;
    perl)
      command -v perl >/dev/null 2>&1 || die "need setsid or perl to start background processes"
      echo perl ;;
    *) die "PC_DEV_DETACH must be setsid or perl" ;;
  esac
}

# run_detached setsid|perl CMD...: exec CMD as its own process-group leader (same pid).
run_detached() {
  local how=$1
  shift
  case "$how" in
    setsid) exec setsid "$@" ;;
    # setpgrp(0, 0) makes this process the leader of a new group; exec keeps the pid.
    perl) exec perl -e 'setpgrp(0, 0) or die "setpgrp: $!\n"; exec { $ARGV[0] } @ARGV or die "exec $ARGV[0]: $!\n"' "$@" ;;
  esac
}

ensure_port_free() {
  local name=$1 port=$2 var=$3
  if port_in_use "$port"; then
    die "port 127.0.0.1:$port is already in use, so $name cannot start. Pick another with $var=<port> just up"
  fi
}

start_process() {
  local name=$1 dir=$2 port=$3
  shift 3
  if is_running "$name"; then
    say "$name already running (pid $(<"$run_dir/$name.pid"))"
    return
  fi
  ensure_port_free "$name" "$port" "PC_$(upper "$name")_PORT"
  local how
  how=$(detach_prefix)
  mkdir -p "$run_dir"
  # The subshell cds, then execs into the server as a new process-group leader, so $! is the
  # server's own pid and `down` can stop it together with its children. All three std
  # streams are redirected so nothing holds the caller's terminal or pipe open.
  (cd "$dir" && run_detached "$how" "$@" >"$run_dir/$name.log" 2>&1 </dev/null) &
  echo $! >"$run_dir/$name.pid"
  say "$name starting (pid $(<"$run_dir/$name.pid"), log .run/$name.log)"
}

stop_process() {
  local name=$1 pidfile="$run_dir/$1.pid"
  [ -f "$pidfile" ] || return 0
  local pid
  pid=$(<"$pidfile")
  if kill -0 "$pid" 2>/dev/null; then
    # The negative pid addresses the whole process group (server plus children).
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
    say "$name stopped"
  fi
  rm -f "$pidfile"
}

cmd_up() {
  command -v docker >/dev/null || die "docker is not installed"
  command -v uv >/dev/null || die "uv is not installed (https://docs.astral.sh/uv/)"
  command -v pnpm >/dev/null || die "pnpm is not installed (https://pnpm.io/installation)"

  # Ports first, before anything is written: a conflict must not leave half a setup behind.
  local port var
  if [ -z "$(compose ps -q 2>/dev/null)" ]; then
    for var in PC_POSTGRES_PORT PC_REDIS_PORT PC_MAILPIT_SMTP_PORT PC_MAILPIT_UI_PORT; do
      port=${!var}
      ensure_port_free "docker compose" "$port" "$var"
    done
  fi
  is_running api || ensure_port_free api "$PC_API_PORT" PC_API_PORT
  is_running web || ensure_port_free web "$PC_WEB_PORT" PC_WEB_PORT

  # init also rewrites the generated database_url / redis_url when PC_POSTGRES_PORT or
  # PC_REDIS_PORT changed since the last run. It never touches passwords.
  say "Secrets: creating any missing dev-only values in .secrets/"
  (cd backend && uv run --frozen python -m pathcreators.devtools.secrets --dir "$secrets_dir" init) >/dev/null

  say "Installing backend and frontend dependencies"
  (cd backend && uv sync --frozen --quiet)
  (cd frontend && pnpm install --frozen-lockfile --prefer-offline --silent)

  say "Starting Postgres, Redis and Mailpit (docker compose project 'pc')"
  compose up -d --wait --quiet-pull

  say "Applying database migrations"
  (cd backend && uv run --frozen alembic upgrade head)

  start_process api backend "$PC_API_PORT" \
    uv run --frozen uvicorn pathcreators.app:create_app --factory --reload \
    --host 127.0.0.1 --port "$PC_API_PORT" --no-access-log
  start_process web frontend "$PC_WEB_PORT" ./node_modules/.bin/vite

  wait_for_url api "$api_url/healthz" 60
  wait_for_url web "$web_url/" 60

  local health
  health=$(curl -fsS "$web_url/api/health")
  cat <<EOF

PathCreators is up.
  Web app   $web_url
  API       $api_url   (docs: $api_url/docs)
  Mailpit   http://127.0.0.1:${PC_MAILPIT_UI_PORT}
  Health    $health

Logs: just logs   ·   Stop: just down
EOF
}

cmd_down() {
  stop_process web
  stop_process api
  if [ -n "$(compose ps -aq 2>/dev/null)" ]; then
    say "Stopping docker compose project 'pc' (data volume kept; \`just reset\` wipes it)"
    compose down
  fi
}

cmd_reset() {
  stop_process web
  stop_process api
  say "Removing docker compose project 'pc' and its data volume"
  compose down -v
}

cmd_status() {
  for name in api web; do
    if is_running "$name"; then echo "$name: running (pid $(<"$run_dir/$name.pid"))"; else echo "$name: stopped"; fi
  done
  compose ps
  curl -fsS "$api_url/api/health" 2>/dev/null && echo || echo "API not reachable on $api_url"
}

cmd_logs() {
  local which=${1:-}
  if [ -n "$which" ]; then exec tail -n 100 -f "$run_dir/$which.log"; fi
  exec tail -n 50 -f "$run_dir"/api.log "$run_dir"/web.log
}

main() {
  case "${1:-}" in
    up) cmd_up ;;
    down) cmd_down ;;
    reset) cmd_reset ;;
    status) cmd_status ;;
    logs) shift; cmd_logs "${1:-}" ;;
    *) die "usage: $0 up|down|reset|status|logs [api|web]" ;;
  esac
}

# Sourcing the script (scripts/test-dev-stack.sh does) loads the functions without running.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
