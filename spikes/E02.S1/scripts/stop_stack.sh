#!/usr/bin/env bash
# Stop everything start_stack.sh started (by recorded PID only).
source "$(dirname "$0")/env.sh"
[ -f "$PC_RUN/pids" ] || exit 0
while read -r name pid; do kill "$pid" 2>/dev/null && echo "stopped $name ($pid)"; done <"$PC_RUN/pids"
: > "$PC_RUN/pids"
