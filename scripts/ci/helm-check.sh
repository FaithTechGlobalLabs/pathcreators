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
# The local-staging-only charts installed by Terraform.
for c in "$repo_root"/infra/terraform/modules/*/chart "$repo_root"/infra/terraform/modules/*/charts/*; do
  [ -f "$c/Chart.yaml" ] || continue
  echo "==> helm lint ${c#"$repo_root"/}"
  helm lint --strict "$c" --set postgres.password=x --set redis.password=x --set "sourceCIDRs[0]=10.0.0.0/8" >/dev/null
  echo "    lint ok"
done
