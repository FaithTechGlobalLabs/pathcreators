#!/usr/bin/env bash
# Start LiteLLM (pinned 1.108.3, throwaway venv) on 127.0.0.1:58620 against the spike mocks.
# Install once:  uv venv /tmp/claude-1000/pc-E02.S1/litellm-venv && \
#   VIRTUAL_ENV=/tmp/claude-1000/pc-E02.S1/litellm-venv uv pip install 'litellm[proxy]==1.108.3'
set -euo pipefail
source "$(dirname "$0")/../scripts/env.sh"
LV="${LITELLM_VENV:-/tmp/claude-1000/pc-E02.S1/litellm-venv}"
export MOCK_KEY_PRIMARY="$(cat "$PC_RUN/secrets/mock_key_primary")"
export MOCK_KEY_FALLBACK="$(cat "$PC_RUN/secrets/mock_key_fallback")"
export MOCK_KEY_OPENAI="$(cat "$PC_RUN/secrets/mock_key_openai")"
export LITELLM_MASTER_KEY="$(cat "$PC_RUN/secrets/litellm_master_key")"
export LITELLM_TELEMETRY=False NO_DOCS=True
# keep LiteLLM itself offline too (it fetches a model cost map at start-up)
export LITELLM_LOCAL_MODEL_COST_MAP=True
export HTTPS_PROXY="http://127.0.0.1:$PORT_TRAP" NO_PROXY="127.0.0.1,localhost"
nohup "$LV/bin/litellm" --config "$SPIKE_DIR/litellm/config.yaml" --host 127.0.0.1 --port $PORT_LITELLM >"$PC_RUN/logs/litellm.out" 2>&1 &
echo "litellm $!" >>"$PC_RUN/pids"
for _ in $(seq 120); do curl -s -o /dev/null "http://127.0.0.1:$PORT_LITELLM/health/liveliness" && break; sleep 0.5; done
echo "litellm up on 127.0.0.1:$PORT_LITELLM"
