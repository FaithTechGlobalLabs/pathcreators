# Shared settings for the E02.S1 spike scripts. Source it.
SPIKE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SPIKE_DIR
export PC_RUN="${PC_RUN:-/tmp/claude-1000/pc-E02.S1/run}"
export PORT_GATEWAY=58610 PORT_PRIMARY=58611 PORT_FALLBACK=58612 PORT_OPENAI=58613 PORT_TRAP=58614 PORT_LITELLM=58620
export PY="$SPIKE_DIR/.venv/bin/python"
