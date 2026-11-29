#!/usr/bin/env bash
# Local stand-in for one run of the team repo's GitHub Actions workflow (.github/workflows/deploy.yml).
#
# What a GitHub-hosted runner would do on a push to main, with the same inputs:
#   1. actions/checkout: clone the repo with an installation token
#   2. read the Actions secrets PathCreators set when it created the repo (decrypted by "GitHub")
#   3. run the repo's own deploy/deploy.sh: build, push to the registry, kubectl apply with
#      ONLY the deploy ServiceAccount's kubeconfig, wait for the rollout
# The runner holds no cluster-admin credentials: KUBECONFIG is unset for the deploy step.
#
#   spikes/E02.S3/cluster/run-workflow.sh EVENT TEAM
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"
guard_cluster

event=${1:?event}; team=${2:?team}
org=faithtech-sandbox
repo=$(cat "$SPIKE_RUN/teams/$event-$team/repo")   # written by provision-team.sh (names.sh)
api="http://127.0.0.1:$PC_FAKE_GITHUB_PORT"
py="$spike_dir/.venv/bin/python"

work=$(mktemp -d "${TMPDIR:-/tmp}/pc-e02s3-run.XXXXXX")
trap 'rm -rf "$work"' EXIT

echo "== workflow 'deploy' for $org/$repo (push to main)"
token=$("$py" "$spike_dir/scripts/installation_token.py" "$SPIKE_RUN/fakegh/secrets" "$api/api/v3" "$org")
git -c credential.helper= clone --quiet "http://x-access-token:${token}@127.0.0.1:$PC_FAKE_GITHUB_PORT/$org/$repo.git" "$work/repo"
unset token
sha=$(git -C "$work/repo" rev-parse HEAD)
echo "   checkout $sha ($(git -C "$work/repo" log -1 --format=%s))"

# The secrets the run receives, as environment variables (never echoed).
curl -fsS "$api/_fake/repos/$org/$repo/actions" >"$work/actions.json"
names=$(jq -r '.secrets | keys | join(", ")' "$work/actions.json")
echo "   secrets available to the run: $names"

(
  cd "$work/repo"
  unset KUBECONFIG
  export GITHUB_SHA="$sha"
  PC_KUBECONFIG=$(jq -r '.secrets.PC_KUBECONFIG' "$work/actions.json")
  PC_REGISTRY=$(jq -r '.secrets.PC_REGISTRY' "$work/actions.json")
  PC_REGISTRY_PULL=$(jq -r '.secrets.PC_REGISTRY_PULL' "$work/actions.json")
  PC_TEAM=$(jq -r '.secrets.PC_TEAM' "$work/actions.json")
  export PC_KUBECONFIG PC_REGISTRY PC_REGISTRY_PULL PC_TEAM
  rm -f "$work/actions.json"
  ./deploy/deploy.sh 2>&1 | sed 's/^/   | /'
)
echo "   workflow succeeded"
