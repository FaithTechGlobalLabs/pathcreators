#!/usr/bin/env bash
# Smoke-test a deployed environment over HTTPS.
#
#   scripts/smoke-test.sh <base url> [--cacert <file>] [--timeout <seconds>] [--expect <text>]
#                         [--browser]
#
# Passes when, within the timeout:
#   1. TLS verifies (against --cacert for the local CA, otherwise the system trust store),
#   2. GET /api/health says {"status": "healthy", "database": {"status": "connected"}},
#   3. GET / serves the web app (and contains --expect text, if given, in the HTML/JS),
#   4. with --browser: headless Chrome renders "API: healthy · DB: connected" on the page.
#      (Chrome is pointed at the same host; with --cacert it skips its own certificate check
#      because step 1 already verified the chain against that CA.)
set -euo pipefail

url="" cacert="" timeout=180 expect="" browser=0
while [ $# -gt 0 ]; do
  case "$1" in
    --cacert) cacert=$2; shift 2 ;;
    --timeout) timeout=$2; shift 2 ;;
    --expect) expect=$2; shift 2 ;;
    --browser) browser=1; shift ;;
    -*) echo "unknown argument: $1" >&2; exit 2 ;;
    *) url=${1%/}; shift ;;
  esac
done
[ -n "$url" ] || { sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

curl_opts=(--silent --show-error --fail --max-time 10 --proto '=https')
[ -n "$cacert" ] && curl_opts+=(--cacert "$cacert")

deadline=$(($(date +%s) + timeout))
attempt() {
  local health page
  health=$(curl "${curl_opts[@]}" "$url/api/health") || return 1
  printf '%s' "$health" | python3 -c '
import json, sys
h = json.load(sys.stdin)
ok = h.get("status") == "healthy" and h.get("database", {}).get("status") == "connected"
sys.exit(0 if ok else 1)' || { echo "  health: $health"; return 1; }
  page=$(curl "${curl_opts[@]}" "$url/") || return 1
  printf '%s' "$page" | grep -q '<div id="root">' || return 1
  if [ -n "$expect" ]; then
    # The copy may live in the HTML or in the hashed JS bundle the HTML references.
    local found=0 asset
    if printf '%s' "$page" | grep -qF "$expect"; then found=1; fi
    for asset in $(printf '%s' "$page" | grep -oE '/assets/[^"]+\.js' | sort -u); do
      [ "$found" -eq 1 ] && break
      if curl "${curl_opts[@]}" "$url$asset" | grep -qF "$expect"; then found=1; fi
    done
    [ "$found" -eq 1 ] || { echo "  '$expect' is not served yet"; return 1; }
  fi
  echo "  health: $health"
}

until attempt; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "smoke-test: FAILED for $url after ${timeout}s" >&2
    exit 1
  fi
  sleep 3
done
echo "smoke-test: $url is healthy (TLS verified${cacert:+ against $cacert})."

if [ "$browser" -eq 1 ]; then
  chrome=$(command -v google-chrome || command -v chromium || command -v chromium-browser || true)
  [ -n "$chrome" ] || { echo "smoke-test: --browser needs google-chrome or chromium" >&2; exit 1; }
  profile=$(mktemp -d)
  trap 'rm -rf "$profile"' EXIT
  flags=(--headless=new --disable-gpu --no-first-run --user-data-dir="$profile" --virtual-time-budget=15000 --dump-dom)
  [ -n "$cacert" ] && flags+=(--ignore-certificate-errors)
  want='API: healthy · DB: connected'
  until "$chrome" "${flags[@]}" "$url/" 2>/dev/null | grep -qF "$want"; do
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "smoke-test: the page never showed '$want'" >&2
      exit 1
    fi
    sleep 3
  done
  echo "smoke-test: the page shows '$want' (headless Chrome)."
fi
