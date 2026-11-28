#!/bin/sh
# Creator status line (CRT-03): team · % AI budget used · time left · attribution.
# Claude Code pipes session JSON on stdin; we only need PathCreators data, fetched
# from the gateway with the builder token and cached for 60 s (<= 1 request/min).
cat >/dev/null
CACHE="${PC_STATUS_CACHE:-${TMPDIR:-/tmp}/pc-statusline.json}"
now=$(date +%s)
if [ ! -f "$CACHE" ] || [ $((now - $(stat -c %Y "$CACHE" 2>/dev/null || echo 0))) -ge 60 ]; then
  # token on curl's stdin (-H @-), not its command line, so it never shows in ps
  { printf 'x-api-key: '; "$PC_TOKEN_HELPER"; } | curl -s -m 2 -H @- "$PC_GATEWAY_URL/pc/status" >"$CACHE.tmp" 2>/dev/null && mv "$CACHE.tmp" "$CACHE"
fi
python3 - "$CACHE" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("FaithTech PathCreators · status unavailable · runs Claude Code"); sys.exit()
if d.get("state") != "ok":
    print(f"FaithTech PathCreators · {d.get('message', d.get('state'))}"); sys.exit()
s = d["window_seconds_left"]
print(f"FaithTech PathCreators · {d['team']} · {d['budget_used_pct']:.0f}% AI budget · {s // 3600}h {s % 3600 // 60}m left · runs Claude Code")
PY
