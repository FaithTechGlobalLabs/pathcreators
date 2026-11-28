#!/usr/bin/env bash
# Run the Playwright suite (just frontend::e2e / screenshots). Never downloads anything:
# if the Chromium headless shell is missing it skips loudly (or fails when CI is set).
# One-time setup: just frontend::setup-e2e
set -euo pipefail
cd "$(dirname "$0")/.."

# Where Playwright expects the shell for the pinned version (honours PLAYWRIGHT_BROWSERS_PATH).
shell_dir="$(pnpm exec playwright install --dry-run --only-shell chromium 2>/dev/null |
  awk '/Install location:/ { print $3; exit }')"
if [ -z "$shell_dir" ] || [ ! -f "$shell_dir/INSTALLATION_COMPLETE" ]; then
  {
    echo ""
    echo "############################################################################"
    echo "#  SKIPPING browser tests (axe, keyboard, responsive): Chromium is missing."
    echo "#  Expected it in: ${shell_dir:-<unknown>}"
    echo "#  Install it once with:   just frontend::setup-e2e"
    echo "############################################################################"
    echo ""
  } >&2
  if [ -n "${CI:-}" ]; then
    echo "CI is set, so a missing browser is a failure." >&2
    exit 1
  fi
  exit 0
fi

# A free port per run, so parallel worktrees never collide (override with PC_E2E_PORT).
if [ -z "${PC_E2E_PORT:-}" ]; then
  PC_E2E_PORT="$(node -e "const s=require('net').createServer();s.listen(0,'127.0.0.1',()=>{console.log(s.address().port);s.close()})")"
fi
export PC_E2E_PORT
exec pnpm exec playwright test "$@"
