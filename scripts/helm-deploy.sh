#!/usr/bin/env bash
# Deploy the PathCreators chart to an environment. The one deploy command shared by CD
# (.github/workflows/cd.yml) and local staging (scripts/deploy-local-staging.sh).
#
#   scripts/helm-deploy.sh --env local-staging|staging|production --tag <image tag> \
#       [--backend-digest sha256:… --web-digest sha256:…] \
#       [--registry <registry>] [--domain <zone>] [--timeout 10m] \
#       [--extra-values <file>]…
#
# --extra-values layers more values files on top of values-<env>.yaml, in order (e.g. the
# first DigitalOcean staging's values-staging-pilot.yaml).
#
# With digests (scripts/image-digests.sh) the pods pull image@digest: exactly the image
# that was tested, whatever the tag points at later.
#
# Uses the current KUBECONFIG. The namespace and the pathcreators-infra / pathcreators-app
# Secrets must already exist (Terraform and scripts/k8s-secrets.sh create them).
# Migrations run first as the chart's pre-install/pre-upgrade hook Job; --atomic rolls the
# release back if the migration or the rollout fails, so the previous version stays live.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
chart="$repo_root/infra/helm/pathcreators"
namespace=pathcreators-system
release=pathcreators
env="" tag="" registry="" domain="" timeout=10m backend_digest="" web_digest=""
extra_values=()
while [ $# -gt 0 ]; do
  case "$1" in
    --env) env=$2; shift 2 ;;
    --tag) tag=$2; shift 2 ;;
    --registry) registry=$2; shift 2 ;;
    --domain) domain=$2; shift 2 ;;
    --timeout) timeout=$2; shift 2 ;;
    --backend-digest) backend_digest=$2; shift 2 ;;
    --web-digest) web_digest=$2; shift 2 ;;
    --extra-values)
      [ -f "$2" ] || { echo "helm-deploy: no values file $2" >&2; exit 2; }
      extra_values+=(--values "$2"); shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$env" in
  local-staging|staging|production) ;;
  *) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
[ -n "$tag" ] || { echo "--tag is required" >&2; exit 2; }

context=$(kubectl config current-context 2>/dev/null) || {
  echo "helm-deploy: no kubectl context. Set KUBECONFIG to the $env cluster first." >&2
  exit 1
}
echo "==> deploying $tag${backend_digest:+ (by digest)} to $env (context $context, namespace $namespace)"

for secret in pathcreators-infra pathcreators-app; do
  kubectl -n "$namespace" get secret "$secret" >/dev/null 2>&1 || {
    echo "helm-deploy: Secret $namespace/$secret is missing. See docs/engineering/environments.md." >&2
    exit 1
  }
done

overrides=(--set-string "image.tag=$tag")
[ -n "$registry" ] && overrides+=(--set-string "image.registry=$registry")
[ -n "$domain" ] && overrides+=(--set-string "domain=$domain")
[ -n "$backend_digest" ] && overrides+=(--set-string "image.digests.backend=$backend_digest")
[ -n "$web_digest" ] && overrides+=(--set-string "image.digests.web=$web_digest")

started=$(date +%s)
helm upgrade --install "$release" "$chart" \
  --namespace "$namespace" \
  --values "$chart/values-$env.yaml" \
  ${extra_values[@]+"${extra_values[@]}"} \
  "${overrides[@]}" \
  --atomic --wait --wait-for-jobs --timeout "$timeout" \
  --history-max 10
echo "==> $env is on $tag ($(($(date +%s) - started))s)"
