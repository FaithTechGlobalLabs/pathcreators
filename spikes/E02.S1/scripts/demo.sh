#!/usr/bin/env bash
# E02.S1 demo: a "laptop with no Anthropic login" runs the branded launcher; Claude Code
# writes a file through the spike gateway, then again after the primary upstream is
# switched off. With --mid-session, the primary is SIGKILLed while it is streaming a
# response in a multi-step session (a genuine mid-stream failure, not a clean shutdown).
# Mock upstreams only; Claude Code runs sealed (claude_safe.sh via the launcher).
set -euo pipefail
source "$(dirname "$0")/env.sh"
MID="${1:-}"
"$SPIKE_DIR/scripts/stop_stack.sh" >/dev/null 2>&1 || true
# --mid-session: the primary streams slowly, so the kill lands inside a response
PRIMARY_DELAY=0.3; [ "$MID" = "--mid-session" ] && PRIMARY_DELAY=0.5
PC_CHUNK_DELAY="${PC_CHUNK_DELAY:-0.3}" PC_PRIMARY_CHUNK_DELAY="$PRIMARY_DELAY" "$SPIKE_DIR/scripts/start_stack.sh"
BOX="$PC_RUN/work/demo"; rm -rf "$BOX"; mkdir -p "$BOX"
: >"$PC_RUN/logs/usage.jsonl"; : >"$PC_RUN/logs/egress-trap.jsonl"
creator() { CREATOR_BOX=demo "$SPIKE_DIR/launcher/creator-spike" -p "$1" --output-format json --allowedTools Write Bash </dev/null \
  | "$PY" -c 'import json,sys; r=json.load(sys.stdin); print("  Claude Code:", r.get("result"))'; }

echo; echo "== 1. Write a file through the gateway (2-key pool: primary + fallback, both up)"
creator "MOCK:WRITE path=$BOX/before.txt content=written while the primary upstream was up"
if [ "$MID" = "--mid-session" ]; then
  echo; echo "== 2. Multi-step session; the primary is SIGKILLed while streaming its 2nd tool-step response"
  "$PY" "$SPIKE_DIR/scripts/kill_mid_stream.py" --name primary --log "$PC_RUN/logs/upstream-primary.jsonl" --nth 2 --delay 2.2 & killer=$!
  creator "MOCK:LONG steps=6 dir=$BOX"
  wait "$killer"
else
  echo; echo "== 2. Switch the primary upstream off"
  "$SPIKE_DIR/scripts/kill_upstream.sh" primary
  echo; echo "== 3. Write again (primary down)"
  creator "MOCK:WRITE path=$BOX/after.txt content=written after the primary upstream was switched off"
fi
echo; echo "== Files on disk"; ls -1 "$BOX"
echo; echo "== Which upstream served each model request (gateway usage log, metadata only)"
"$PY" - "$PC_RUN/logs/usage.jsonl" <<'PY'
import json, sys
for line in open(sys.argv[1]):
    u = json.loads(line)
    if u.get("path") == "/v1/messages":
        print(f"  {u.get('upstream') or '-':9} {u.get('outcome'):45} attempts={u.get('attempts')}")
PY
echo; echo "== Egress trap (anything Claude Code tried to reach that is not our gateway): $(wc -l <"$PC_RUN/logs/egress-trap.jsonl") requests"
"$SPIKE_DIR/scripts/stop_stack.sh" >/dev/null 2>&1 || true
