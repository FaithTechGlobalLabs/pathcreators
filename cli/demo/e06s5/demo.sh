#!/usr/bin/env bash
# E06.S5 demo against the real local backend: "my setup is safe, repeatable and reversible".
#
#   1. creator setup lists its changes, signs in and points Claude Code at the local gateway;
#      a re-run changes nothing
#   2. break the config (settings.json edited, the sign-in removed); creator doctor reports it
#   3. creator setup --repair fixes it; doctor passes
#   4. creator uninstall leaves the home folder exactly as it was, with the builder's own
#      Claude Code settings intact and the token revoked on the server
#
#   cli/demo/e06s5/demo.sh          # needs Docker, uv and Go
#   PC_DEMO_KEEP=1 cli/demo/e06s5/demo.sh   # leave Postgres, the API and the gateway running
#
# It runs Postgres + Redis (compose project pc-e06s5), the API and the AI gateway on ports
# 59520-59526, in a sandboxed HOME / CLAUDE_CONFIG_DIR with a stand-in "claude" that only
# answers --version (no real Claude Code, no AI provider: the doctor's gateway probe never
# reaches one). The sign-in is approved with approve.py, standing in for the browser page.
# Everything it started is stopped and removed at the end.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../../.." && pwd)
here="$repo/cli/demo/e06s5"
cd "$repo"
export COMPOSE_PROJECT_NAME=pc-e06s5
export PC_POSTGRES_PORT=59520 PC_REDIS_PORT=59521 PC_MAILPIT_SMTP_PORT=59522 PC_MAILPIT_UI_PORT=59523
api_port=59524
gateway_port=59526
api="http://127.0.0.1:$api_port"
gateway="http://127.0.0.1:$gateway_port"
run_dir="$repo/.run/e06s5-demo"
rm -rf "$run_dir"
mkdir -p "$run_dir"
root=$(mktemp -d "${TMPDIR:-/tmp}/pc-e06s5-demo.XXXXXX")
home="$root/home"
pids=()

step() { printf '\n=== %s\n' "$*"; }
fail() { printf 'DEMO FAILED: %s\n' "$*" >&2; exit 1; }

compose() {
  local password=""
  [ -f .secrets/postgres_password ] && password=$(<.secrets/postgres_password)
  PC_POSTGRES_PASSWORD="${password:-unset}" docker compose --project-directory "$repo" "$@"
}

cleanup() {
  for pid in "${pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true; done
  rm -rf "$root"
  if [ -z "${PC_DEMO_KEEP:-}" ]; then
    compose down -v --remove-orphans >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

for port in 59520 59521 $api_port $gateway_port; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then fail "port $port is in use"; fi
done

step "Start Postgres and Redis (compose project $COMPOSE_PROJECT_NAME), migrate"
(cd backend && uv sync --frozen --quiet && uv run --frozen python -m pathcreators.devtools.secrets --dir "$repo/.secrets" init >/dev/null)
compose up -d --wait --quiet-pull postgres redis
(cd backend && uv run --frozen alembic upgrade head >"$run_dir/migrate.log" 2>&1) || { cat "$run_dir/migrate.log"; fail "migrations"; }

step "Start the API ($api) and the AI gateway ($gateway)"
export PATHCREATORS_AUTH_PUBLIC_BASE_URL="$api" # the device flow's own address (Creator checks it)
export PATHCREATORS_GATEWAY_PUBLIC_URL="$gateway"
(cd backend && exec setsid uv run --frozen uvicorn pathcreators.app:create_app --factory \
  --host 127.0.0.1 --port $api_port --no-access-log >"$run_dir/api.log" 2>&1 </dev/null) &
pids+=($!)
(cd backend && exec setsid uv run --frozen uvicorn pathcreators.gateway.app:create_app --factory \
  --host 127.0.0.1 --port $gateway_port --no-access-log >"$run_dir/gateway.log" 2>&1 </dev/null) &
pids+=($!)
for url in "$api/healthz" "$gateway/healthz"; do
  for _ in $(seq 1 120); do curl -fsS -o /dev/null "$url" 2>/dev/null && break; sleep 0.25; done
  curl -fsS -o /dev/null "$url" || { tail -n 30 "$run_dir"/*.log; fail "$url did not come up"; }
done
curl -fsS "$api/api/gateway/client-config"; echo

step "Seed an event with an open AI window and an approved team (builder: Maya)"
builder=$(cd backend && PC_DEMO_RUN=$(date +%s) uv run --frozen --quiet python "$here/seed.py")
echo "builder $builder"

step "Sandbox: HOME=$home, Claude Code settings of Maya's own, creator in ~/.local/bin"
mkdir -p "$root/tools" "$root/tmp" "$home/.local/bin" "$home/.config" "$home/.claude"
printf '#!/bin/sh\n[ "$1" = --version ] && echo "2.1.332 (Claude Code)"\n' >"$root/tools/claude"
chmod +x "$root/tools/claude"
cat >"$home/.claude/settings.json" <<'JSON'
{
  "model": "claude-sonnet-4-5",
  "env": {
    "DISABLE_TELEMETRY": "1"
  }
}
JSON
snapshot() { (cd "$home" && find . -print0 | sort -z | xargs -0 -I{} sh -c 'if [ -f "{}" ]; then printf "%s %s\n" "{}" "$(sha256sum < "{}" | cut -c1-16)"; else printf "%s/\n" "{}"; fi'); }
snapshot >"$run_dir/before.txt"
(cd cli && CGO_ENABLED=0 go build -o "$home/.local/bin/creator" .)

creator() {
  env -i HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_CACHE_HOME="$home/.cache" \
    CLAUDE_CONFIG_DIR="$home/.claude" PATH="$home/.local/bin:$root/tools:/usr/bin:/bin" \
    TMPDIR="$root/tmp" PATHCREATORS_URL="$api" CREATOR_CREDENTIAL_STORE=file CREATOR_NO_BROWSER=1 \
    "$home/.local/bin/creator" "$@"
}

# with_approval runs creator in the background, approves the code it prints, and waits.
with_approval() {
  local log="$run_dir/creator-$1-$RANDOM.log"
  creator "$@" >"$log" 2>&1 &
  local pid=$! code=""
  for _ in $(seq 1 100); do
    code=$(grep -Eo '[B-Z]{4}-[B-Z]{4}' "$log" | head -n 1 || true)
    [ -n "$code" ] && break
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.1
  done
  if [ -n "$code" ]; then
    (cd backend && uv run --frozen --quiet python "$here/approve.py" "$code" "$builder")
  fi
  local status=0
  wait "$pid" || status=$?
  cat "$log"
  return $status
}

step "1. creator setup --yes (lists the plan first, then signs in and configures Claude Code)"
with_approval setup --yes || fail "setup"
cp "$home/.claude/settings.json" "$run_dir/healthy-settings.json"
step "1b. creator setup --yes again: nothing to change"
out=$(creator setup --yes); echo "$out"
grep -q "Nothing was changed" <<<"$out" || fail "a healthy re-run changed something"
cmp -s "$home/.claude/settings.json" "$run_dir/healthy-settings.json" || fail "settings.json changed on a re-run"
step "1c. creator doctor (healthy)"
creator doctor || fail "doctor should pass on a healthy setup"

step "2. Break it: edit settings.json, lose the sign-in"
sed -i "s#$home/.local/bin/creator token#/old/place/creator token#; s#$gateway#https://wrong.example#" "$home/.claude/settings.json"
rm "$home/.config/pathcreators/credentials.json"
cat "$home/.claude/settings.json"
step "2b. creator doctor reports it"
if creator doctor; then fail "doctor should fail on a broken setup"; fi
creator doctor --json >"$run_dir/doctor-broken.json" || true
grep -q '"overall": "fail"' "$run_dir/doctor-broken.json" || fail "doctor --json"

step "3. creator setup --repair --yes fixes it"
with_approval setup --repair --yes || fail "repair"
cmp -s "$home/.claude/settings.json" "$run_dir/healthy-settings.json" || fail "repaired settings differ"
creator doctor || fail "doctor should pass after the repair"

step "4. creator uninstall --yes"
token=$(creator token)
creator uninstall --yes || fail "uninstall"
status=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $token" "$api/api/creator/me")
[ "$status" = 401 ] || fail "the token still works on the server after uninstall (HTTP $status)"
echo "The server no longer accepts the old token (HTTP 401)."
cat "$home/.claude/settings.json"
snapshot >"$run_dir/after.txt"
if ! diff -u "$run_dir/before.txt" "$run_dir/after.txt"; then fail "uninstall left the home folder changed"; fi
echo "Home folder is exactly as it was before PathCreators."

step "Done. Logs: $run_dir"
