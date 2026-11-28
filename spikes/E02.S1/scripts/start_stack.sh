#!/usr/bin/env bash
# Start the spike stack on 127.0.0.1: two mock Anthropic upstreams, a mock OpenAI
# provider, the egress trap and the gateway. PIDs go to $PC_RUN/pids.
# Usage: start_stack.sh [gateway-config]   (default config/mock-pool.yaml)
set -euo pipefail
source "$(dirname "$0")/env.sh"
CONFIG="${1:-$SPIKE_DIR/config/mock-pool.yaml}"
CHUNK_DELAY="${PC_CHUNK_DELAY:-0.05}"
PRIMARY_DELAY="${PC_PRIMARY_CHUNK_DELAY:-$CHUNK_DELAY}"   # a slower primary makes mid-stream kills land reliably
"$PY" "$SPIKE_DIR/scripts/setup_run.py"
mkdir -p "$PC_RUN/logs"; : > "$PC_RUN/pids"
cd "$SPIKE_DIR"
start() { local name=$1; shift; nohup "$@" >"$PC_RUN/logs/$name.out" 2>&1 & echo "$name $!" >>"$PC_RUN/pids"; }
start primary  "$PY" -m mocks.anthropic_mock --port $PORT_PRIMARY  --name primary  --key-file "$PC_RUN/secrets/mock_key_primary"  --log "$PC_RUN/logs/upstream-primary.jsonl"  --chunk-delay "$PRIMARY_DELAY"
start fallback "$PY" -m mocks.anthropic_mock --port $PORT_FALLBACK --name fallback --key-file "$PC_RUN/secrets/mock_key_fallback" --log "$PC_RUN/logs/upstream-fallback.jsonl" --chunk-delay "$CHUNK_DELAY"
start openai   "$PY" -m mocks.openai_mock    --port $PORT_OPENAI   --name oss-mock --key-file "$PC_RUN/secrets/mock_key_openai"   --log "$PC_RUN/logs/upstream-openai.jsonl"   --chunk-delay "$CHUNK_DELAY"
start trap     "$PY" "$SPIKE_DIR/scripts/egress_trap.py" --port $PORT_TRAP --log "$PC_RUN/logs/egress-trap.jsonl"
PC_GATEWAY_CONFIG="$CONFIG" start gateway "$PY" -m uvicorn gateway.app:app --host 127.0.0.1 --port $PORT_GATEWAY --log-level warning
for p in $PORT_PRIMARY $PORT_FALLBACK $PORT_OPENAI $PORT_GATEWAY; do
  for _ in $(seq 50); do curl -s -o /dev/null "http://127.0.0.1:$p/" && break; sleep 0.1; done
done
echo "stack up: gateway http://127.0.0.1:$PORT_GATEWAY (config $(basename "$CONFIG")); logs in $PC_RUN/logs"
