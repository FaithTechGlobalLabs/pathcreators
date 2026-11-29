#!/usr/bin/env bash
# Compatibility smoke test: Creator and the FaithTech plugin against the Claude Code installed
# on this computer (E14.S4.T3). The weekly workflow (.github/workflows/compat.yml) installs the
# latest Claude Code release first, then runs this; locally it checks whatever `claude` you have.
#
#   cli/release/compat-smoke.sh                   # or: just compat-smoke
#   PC_CLAUDE_BIN=/path/to/claude cli/release/compat-smoke.sh
#
# 1. `claude plugin validate` accepts the plugin (manifest, skills, hooks, output styles).
# 2. The E06.S6 demo (backend/tests/db/test_creator_terminal_demo.py) with this claude: the real
#    API, gateway, built creator and plugin channel, the fake Anthropic upstream, a sealed HOME
#    and an egress trap. It covers the launch, the welcome hook, the status line, /team-status,
#    plain `claude` through the gateway, and the session log. A skipped test counts as a failure.
#
# Needs Docker (Postgres via testcontainers), uv, Go, git and openssl. Writes a short Markdown
# report to $PC_COMPAT_REPORT (default .run/compat-smoke/report.md).
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
out="$repo/.run/compat-smoke"
report=${PC_COMPAT_REPORT:-$out/report.md}
mkdir -p "$out" "$(dirname "$report")"
claude=${PC_CLAUDE_BIN:-$(command -v claude || true)}
[ -n "$claude" ] && [ -x "$claude" ] || { echo "Claude Code is not installed (or set PC_CLAUDE_BIN)." >&2; exit 1; }
claude_version=$("$claude" --version 2>/dev/null | head -n 1)
plugin_version=$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$repo/creator-plugin/.claude-plugin/plugin.json" | head -n 1)
[ -z "${GITHUB_OUTPUT:-}" ] || echo "claude_version=$claude_version" >>"$GITHUB_OUTPUT"
echo "Claude Code: $claude_version ($claude)"
echo "FaithTech plugin: $plugin_version"

status=0
validate="pass"
echo ""
echo "=== claude plugin validate creator-plugin"
if ! "$claude" plugin validate "$repo/creator-plugin" </dev/null >"$out/validate.log" 2>&1; then
  validate="FAIL"
  status=1
fi
cat "$out/validate.log"

echo ""
echo "=== Creator + plugin with this Claude Code (test_creator_terminal_demo.py, fake upstream)"
junit="$out/junit.xml"
rm -f "$junit"
set +e
(cd "$repo/backend" && PC_CLAUDE_BIN="$claude" PC_SKIP_CLAUDE_CLI="" uv run --frozen pytest \
  tests/db/test_creator_terminal_demo.py -v -rs -p no:cacheprovider --junitxml="$junit") 2>&1 | tee "$out/demo.log"
demo_exit=${PIPESTATUS[0]}
set -e
counts=$(python3 - "$junit" <<'PY' 2>/dev/null || echo "0 0 0 0"
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
suite = root if root.tag == "testsuite" else root.find("testsuite")
print(suite.get("tests"), suite.get("failures"), suite.get("errors"), suite.get("skipped"))
PY
)
read -r tests failures errors skipped <<<"$counts"
demo="pass ($tests tests)"
if [ "$demo_exit" != 0 ] || [ "${tests:-0}" = 0 ] || [ "${skipped:-0}" != 0 ]; then
  demo="FAIL (exit $demo_exit; $tests tests, $failures failed, $errors errors, $skipped skipped)"
  status=1
fi

{
  echo "## Creator compatibility with Claude Code $claude_version"
  echo ""
  echo "| Check | Result |"
  echo "| --- | --- |"
  echo "| \`claude plugin validate\` (FaithTech plugin $plugin_version) | $validate |"
  echo "| Creator + plugin demo against the fake upstream | $demo |"
} >"$report"
echo ""
cat "$report"
exit "$status"
