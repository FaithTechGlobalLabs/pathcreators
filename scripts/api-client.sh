#!/usr/bin/env bash
# OpenAPI -> TypeScript client (implementation-plan §3.2: FastAPI OpenAPI + openapi-typescript).
#
#   scripts/api-client.sh generate   export the backend's OpenAPI document and regenerate the
#                                    typed client in frontend/src/api/generated/ (commit both)
#   scripts/api-client.sh check      fail if the committed client is stale (CI contract check)
#
# frontend/src/api/generated/ is derived (docs/plan/zones.md: api-client): never edit it by
# hand; on a merge conflict take either side and run `just api-client`.
# The frontend build (`pnpm run build`) regenerates schema.d.ts from the committed
# openapi.json, so the bundle can never use types that disagree with the document.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
out_dir="$repo_root/frontend/src/api/generated"

export_openapi() {
  # Imports the app factory and serialises app.openapi(); no server, no database needed.
  (cd "$repo_root/backend" && uv run --frozen --quiet python - "$1") <<'PY'
import json
import sys
from pathlib import Path

from pathcreators.app import create_app

spec = create_app().openapi()
Path(sys.argv[1]).write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY
}

generate_types() {
  (cd "$repo_root/frontend" && pnpm exec openapi-typescript "$1" --output "$2" >/dev/null)
}

case "${1:-}" in
  generate)
    mkdir -p "$out_dir"
    export_openapi "$out_dir/openapi.json"
    generate_types "$out_dir/openapi.json" "$out_dir/schema.d.ts"
    echo "Regenerated frontend/src/api/generated/{openapi.json,schema.d.ts}."
    ;;
  check)
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    export_openapi "$tmp/openapi.json"
    generate_types "$tmp/openapi.json" "$tmp/schema.d.ts"
    stale=0
    for f in openapi.json schema.d.ts; do
      if ! diff -u "$out_dir/$f" "$tmp/$f" >"$tmp/$f.diff" 2>&1; then
        stale=1
        echo "frontend/src/api/generated/$f is stale:" >&2
        head -40 "$tmp/$f.diff" >&2
      fi
    done
    if [ "$stale" -ne 0 ]; then
      echo >&2
      echo "The API changed but the generated client did not. Run \`just api-client\` and commit the result." >&2
      exit 1
    fi
    echo "API client is up to date with the backend's OpenAPI document."
    ;;
  *)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
