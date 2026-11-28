#!/usr/bin/env bash
# Switch off one upstream process to show failover: `kill_upstream.sh primary [-KILL]`
# (default SIGTERM lets uvicorn finish in-flight responses; -KILL cuts a stream mid-way).
source "$(dirname "$0")/env.sh"
for pid in $(awk -v n="$1" '$1==n{print $2}' "$PC_RUN/pids"); do
  kill ${2:-} "$pid" 2>/dev/null && echo "upstream '$1' (pid $pid) switched off"
done
sed -i "/^$1 /d" "$PC_RUN/pids"
