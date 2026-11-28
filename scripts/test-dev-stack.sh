#!/usr/bin/env bash
# Checks that scripts/*.sh stay portable (Linux and macOS's stock bash 3.2 + BSD tools), and
# that dev-stack.sh starts a server as its own process group and stops it with every child,
# with both the setsid (Linux) and perl (macOS) methods. Starts no containers and binds no
# ports. Run with `just test-dev-stack` (part of `just test`).
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
fail=0
pass() { printf '  ok    %s\n' "$1"; }
bad() { printf '  FAIL  %s\n' "$1"; fail=1; }

echo "Dev stack portability"

# --- 1. no bash 4+ syntax or GNU-only process tools in our scripts ---------------
# ${x^^} ${x,,} (case), declare/local -A (assoc arrays), mapfile/readarray, &>> and |& (bash 4
# redirections), ;;& (bash 4 case), coproc. setsid is allowed only inside dev-stack.sh's
# detach helpers, which fall back to perl.
# POSIX classes only (BSD grep has no \s or \b). This file is skipped: it spells the patterns.
w='(^|[^A-Za-z0-9_])'
patterns='\$\{[A-Za-z_][A-Za-z0-9_]*(\^\^?|,,?)\}|(declare|local|typeset) +-[a-zA-Z]*A|'"$w"'(mapfile|readarray|coproc)([^A-Za-z0-9_]|$)|&>>|\|&|;;&'
for script in "$repo_root"/scripts/*.sh "$repo_root"/.githooks/pre-commit; do
  rel=${script#"$repo_root"/}
  [ "$rel" = scripts/test-dev-stack.sh ] && continue
  hits=$(grep -nE "$patterns" "$script" | grep -vE '^[0-9]+:[[:space:]]*#' || true)
  if [ -n "$hits" ]; then bad "$rel uses bash 4+ syntax: $hits"; else pass "$rel has no bash 4+ syntax"; fi
done
setsid_hits=$(grep -nE "${w}setsid([^A-Za-z0-9_]|\$)" "$repo_root"/scripts/*.sh \
  | grep -v '/scripts/test-dev-stack\.sh:' | grep -vE ':[0-9]+:[[:space:]]*#' \
  | grep -vE 'dev-stack\.sh:[0-9]+:.*(command -v setsid|how=setsid|setsid\) |setsid or perl)' || true)
if [ -n "$setsid_hits" ]; then bad "setsid used without the perl fallback: $setsid_hits"; else pass "setsid only behind the perl fallback"; fi

for sh in bash /bin/bash; do
  command -v "$sh" >/dev/null 2>&1 || continue
  if "$sh" -n "$repo_root"/scripts/*.sh; then pass "$sh -n parses scripts/*.sh ($("$sh" -c 'echo $BASH_VERSION'))"; else bad "$sh -n failed"; fi
done

# --- 2. process-group start/stop with each detach method ---------------------------
scratch=$(mktemp -d "${TMPDIR:-/tmp}/pc-dev-stack-test.XXXXXX")
trap 'rm -rf "$scratch"' EXIT

# shellcheck source=dev-stack.sh
. "$repo_root/scripts/dev-stack.sh"
set +e  # dev-stack.sh turns on -e; this test reports failures itself.
run_dir="$scratch"

group_size() { ps -A -o pgid= | awk -v g="$1" '$1 == g' | wc -l | tr -d ' '; }

methods="perl"
command -v setsid >/dev/null 2>&1 && methods="setsid perl"
command -v perl >/dev/null 2>&1 || methods=${methods% perl}
for how in $methods; do
  name="probe-$how"
  # port 0 is never "in use", so the port guard passes without binding anything.
  PC_DEV_DETACH=$how start_process "$name" "$scratch" 0 sh -c 'sleep 300 & sleep 300 & wait' >/dev/null
  pid=$(cat "$run_dir/$name.pid")
  for _ in $(seq 1 40); do [ "$(group_size "$pid")" -ge 3 ] && break; sleep 0.1; done
  pgid=$(ps -A -o pid= -o pgid= | awk -v p="$pid" '$1 == p { print $2 }')
  if [ "$pgid" = "$pid" ]; then pass "$how: server leads its own process group (pid kept)"; else bad "$how: pgid $pgid != pid $pid"; fi
  size=$(group_size "$pid")
  if [ "$size" -ge 3 ]; then pass "$how: children share the group ($size processes)"; else bad "$how: expected 3 processes in group, saw $size"; fi
  stop_process "$name" >/dev/null
  for _ in $(seq 1 20); do [ "$(group_size "$pid")" -eq 0 ] && break; sleep 0.1; done
  if [ "$(group_size "$pid")" -eq 0 ]; then pass "$how: stop_process ends the server and its children"; else bad "$how: processes left in group $pid"; kill -KILL -- "-$pid" 2>/dev/null; fi
  if [ ! -f "$run_dir/$name.pid" ]; then pass "$how: pid file removed"; else bad "$how: pid file left behind"; fi
done
case "$methods" in *perl*) ;; *) echo "  skip  perl is not installed, so the macOS method was not exercised" ;; esac

if [ "$fail" -ne 0 ]; then
  echo "Dev stack portability: FAILED" >&2
  exit 1
fi
echo "Dev stack portability: all passed"
