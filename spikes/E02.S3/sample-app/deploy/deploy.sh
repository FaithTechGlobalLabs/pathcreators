#!/usr/bin/env bash
# The deploy step of .github/workflows/deploy.yml. The same script runs on a GitHub-hosted
# runner and in the local stand-in (spikes/E02.S3/cluster/run-workflow.sh), so what is
# proven locally is what the workflow does.
#
# Inputs (Actions secrets set by PathCreators when it creates the repo, GIT-03):
#   PC_KUBECONFIG      kubeconfig of the team's deploy ServiceAccount (one namespace only)
#   PC_REGISTRY        registry to push to (DOCR on DigitalOcean)
#   PC_REGISTRY_PULL   the same registry as the cluster names it (defaults to PC_REGISTRY)
#   PC_TEAM            team slug (image path and page title)
# and GITHUB_SHA (set by Actions; the local runner sets it from git).
set -euo pipefail
: "${PC_KUBECONFIG:?}" "${PC_REGISTRY:?}" "${PC_TEAM:?}" "${GITHUB_SHA:?}"
cd "$(dirname "$0")/.."

kubeconfig=$(mktemp)
trap 'rm -f "$kubeconfig"' EXIT
printf '%s' "$PC_KUBECONFIG" >"$kubeconfig"
chmod 600 "$kubeconfig"
k() { kubectl --kubeconfig "$kubeconfig" "$@"; }

image="$PC_REGISTRY/teams/$PC_TEAM/web"
echo "::group::build $image:$GITHUB_SHA"
docker build --quiet -t "$image:$GITHUB_SHA" .
docker push --quiet "$image:$GITHUB_SHA" >/dev/null
digest=$(docker inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$image:$GITHUB_SHA" | grep -m1 "^$image@" | cut -d@ -f2)
echo "::endgroup::"
# Deploy by digest: a tag can be overwritten by anyone holding a push token, a digest cannot.
pull="${PC_REGISTRY_PULL:-$PC_REGISTRY}/teams/$PC_TEAM/web@$digest"
echo "deploying $pull"

export IMAGE="$pull" TEAM_NAME="$PC_TEAM"
envsubst '${IMAGE} ${TEAM_NAME}' <deploy/k8s/app.yaml | k apply -f -
k rollout status deployment/web --timeout=180s
