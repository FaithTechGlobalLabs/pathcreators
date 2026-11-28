#!/usr/bin/env bash
# Run the REAL Claude Code CLI against the spike gateway, sealed off from any real login:
#  - env -i: nothing inherited (no ANTHROPIC_API_KEY / AUTH_TOKEN / cloud creds)
#  - throwaway HOME and CLAUDE_CONFIG_DIR under $PC_RUN (never ~/.claude)
#  - apiKeyHelper prints the fake builder token
#  - HTTPS_PROXY -> egress trap, so anything not bound for 127.0.0.1 is logged and refused
#  - cwd is a sandbox under $PC_RUN/work
# Usage: claude_safe.sh <sandbox-name> [claude args...]
set -euo pipefail
source "$(dirname "$0")/env.sh"
BOX="$PC_RUN/work/$1"; shift
mkdir -p "$BOX" "$PC_RUN/home" "$PC_RUN/claude-config"
CFG="$PC_RUN/claude-config"
if [ ! -f "$CFG/settings.json" ] || [ -n "${PC_RESET_SETTINGS:-}" ]; then
  cat >"$CFG/settings.json" <<JSON
{
  "apiKeyHelper": "$PC_RUN/device/token_helper.sh"
}
JSON
fi
CLAUDE_BIN="${CLAUDE_BIN:-$(command -v claude)}"
cd "$BOX"
exec env -i \
  HOME="$PC_RUN/home" \
  PATH="/usr/local/bin:/usr/bin:/bin" \
  TERM="${TERM:-xterm-256color}" LANG=C.UTF-8 \
  CLAUDE_CONFIG_DIR="$CFG" \
  ANTHROPIC_BASE_URL="${PC_BASE_URL:-http://127.0.0.1:$PORT_GATEWAY}" \
  CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
  DISABLE_AUTOUPDATER=1 \
  HTTPS_PROXY="http://127.0.0.1:$PORT_TRAP" HTTP_PROXY="http://127.0.0.1:$PORT_TRAP" \
  https_proxy="http://127.0.0.1:$PORT_TRAP" http_proxy="http://127.0.0.1:$PORT_TRAP" \
  NO_PROXY="127.0.0.1,localhost" no_proxy="127.0.0.1,localhost" \
  ${PC_EXTRA_ENV:-} \
  "$CLAUDE_BIN" "$@"
