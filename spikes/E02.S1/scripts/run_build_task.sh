#!/usr/bin/env bash
# Run the scripted Claude Code build task through the gateway and record a capability row.
#   run_build_task.sh <provider-label> [--mock]
# --mock sends the MOCK:BUILD directive (mock upstreams play the same steps); without it
# the real prompt in build_task/TASK.md goes to whatever upstream the running gateway uses.
# For a real provider, start the gateway first with config/real-providers.example.yaml and
# PC_PROVIDER=<upstream id> (see README "Real providers"). Results append to
# $PC_RUN/logs/capability-results.jsonl.
set -euo pipefail
source "$(dirname "$0")/env.sh"
LABEL="$1"; MODE="${2:-}"
BOX_NAME="build-$LABEL-$(date +%H%M%S)"; BOX="$PC_RUN/work/$BOX_NAME"; mkdir -p "$BOX"
if [ "$MODE" = "--mock" ]; then PROMPT="MOCK:BUILD dir=$BOX"; else PROMPT="$(cat "$SPIKE_DIR/build_task/TASK.md")"; fi
LOG="$PC_RUN/logs/$BOX_NAME.stream.jsonl"
USAGE="${PC_USAGE_LOG:-$PC_RUN/logs/usage.jsonl}"; touch "$USAGE"; USAGE_FROM=$(wc -l <"$USAGE")   # to count which upstreams served
EXTRA=(); [ -n "${PC_SETTINGS_JSON:-}" ] && EXTRA=(--settings "$PC_SETTINGS_JSON")   # e.g. a LiteLLM key helper
"$SPIKE_DIR/scripts/claude_safe.sh" "$BOX_NAME" "${EXTRA[@]}" -p "$PROMPT" --output-format stream-json --verbose --include-partial-messages \
  --allowedTools "Write" "Edit" "Read" "Bash(python3:*)" "Bash(cd:*)" --max-turns 30 </dev/null >"$LOG" 2>"$LOG.err" || true
"$PY" "$SPIKE_DIR/build_task/check.py" "$BOX" "$LOG" "$LABEL" "$USAGE" "$USAGE_FROM" | tee -a "$PC_RUN/logs/capability-results.jsonl"
