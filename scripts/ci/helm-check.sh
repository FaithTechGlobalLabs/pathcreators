#!/usr/bin/env bash
# Lint and render the platform chart for every environment (part of `just ci-infra`).
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
chart="$repo_root/infra/helm/pathcreators"

for env in local-staging staging production; do
  echo "==> helm lint ($env)"
  helm lint --strict "$chart" -f "$chart/values-$env.yaml" --set-string image.tag=ci >/dev/null
  helm template pathcreators "$chart" -f "$chart/values-$env.yaml" --set-string image.tag=ci >/dev/null
  echo "    lint + template ok"
done
# The first DigitalOcean staging's overlay (docs/engineering/staging-on-digitalocean.md).
echo "==> helm lint (staging + values-staging-pilot)"
helm lint --strict "$chart" -f "$chart/values-staging.yaml" -f "$chart/values-staging-pilot.yaml" \
  --set-string image.tag=ci --set-string domain=203-0-113-10.sslip.io >/dev/null
helm template pathcreators "$chart" -f "$chart/values-staging.yaml" -f "$chart/values-staging-pilot.yaml" \
  --set-string image.tag=ci --set-string domain=203-0-113-10.sslip.io >/dev/null
echo "    lint + template ok"
# The local-staging-only charts installed by Terraform.
for c in "$repo_root"/infra/terraform/modules/*/chart "$repo_root"/infra/terraform/modules/*/charts/*; do
  [ -f "$c/Chart.yaml" ] || continue
  echo "==> helm lint ${c#"$repo_root"/}"
  helm lint --strict "$c" --set postgres.password=x --set redis.password=x --set "sourceCIDRs[0]=10.0.0.0/8" >/dev/null
  echo "    lint ok"
done
