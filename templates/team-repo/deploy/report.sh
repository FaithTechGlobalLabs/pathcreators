#!/usr/bin/env bash
# Tells PathCreators how your deploy is going, so your team page shows it. The workflow runs
# this at the start and at the end; you don't need to run it yourself.
#
#   deploy/report.sh started|success|failure|cancelled
#
# It proves who it is with a token GitHub signs for this run (the workflow's "id-token: write"
# permission): PathCreators checks GitHub's signature, then records the deploy for the team
# that owns this repository. No password is stored anywhere.
#
# It reads:
#   PC_API_URL                     Actions variable: PathCreators' address
#   ACTIONS_ID_TOKEN_REQUEST_URL,  set by GitHub when the workflow may ask for a token
#   ACTIONS_ID_TOKEN_REQUEST_TOKEN
#
# A report that can't be sent never fails your deploy: you get a warning instead.
set -uo pipefail
AUDIENCE=pathcreators-deploy

case "${1:-}" in
  started) status=started message= ;;
  success | succeeded) status=succeeded message= ;;
  cancelled) status=failed message=cancelled ;;
  *) status=failed message= ;;
esac

warn() {
  echo "::warning::Your team page may not show this deploy: $1"
  exit 0
}

[ -n "${PC_API_URL:-}" ] || warn "the Actions variable PC_API_URL isn't set. Ask your event manager."
[ -n "${ACTIONS_ID_TOKEN_REQUEST_URL:-}" ] && [ -n "${ACTIONS_ID_TOKEN_REQUEST_TOKEN:-}" ] ||
  warn "the workflow needs the permission 'id-token: write' (see .github/workflows/deploy.yml)."

reply=$(curl -fsS --max-time 20 --retry 3 --retry-all-errors \
  -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
  "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=$AUDIENCE") || warn "GitHub didn't hand out a token for this run."
token=$(printf '%s' "$reply" | jq -r '.value // empty')
[ -n "$token" ] || warn "GitHub didn't hand out a token for this run."
echo "::add-mask::$token"

body=$(jq -cn --arg status "$status" --arg message "$message" \
  '{status: $status} + (if $message == "" then {} else {message: $message} end)')
if curl -fsS --max-time 20 --retry 3 --retry-all-errors -o /dev/null \
  -X POST -H "Authorization: Bearer $token" -H "Content-Type: application/json" \
  --data "$body" "${PC_API_URL%/}/api/deployments/report"; then
  echo "PathCreators knows: $status"
else
  warn "PathCreators didn't accept the report. Your app itself is not affected."
fi
