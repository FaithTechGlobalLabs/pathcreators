#!/usr/bin/env bash
# Offline Terraform checks for infra/terraform (part of `just ci-infra`):
#   fmt -check, then for every root and module: init -backend=false, validate,
#   `terraform test` where tests exist (mock providers only), then tflint.
# Never plans or applies against a real provider.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
tf_root="$repo_root/infra/terraform"
export TF_IN_AUTOMATION=1
export TF_PLUGIN_CACHE_DIR=${TF_PLUGIN_CACHE_DIR:-$HOME/.terraform.d/plugin-cache}
mkdir -p "$TF_PLUGIN_CACHE_DIR"

echo "==> terraform fmt -check"
terraform -chdir="$tf_root" fmt -check -recursive

dirs=$(find "$tf_root" -name '*.tf' -not -path '*/.terraform/*' -not -path '*/charts/*' -not -path '*/chart/*' \
  -exec dirname {} \; | sort -u)
for dir in $dirs; do
  rel=${dir#"$repo_root"/}
  echo "==> $rel"
  terraform -chdir="$dir" init -backend=false -input=false -no-color >/dev/null
  terraform -chdir="$dir" validate -no-color >/dev/null
  echo "    validate ok"
  if ls "$dir"/tests/*.tftest.hcl >/dev/null 2>&1; then
    terraform -chdir="$dir" test -no-color | grep -E '^(Success|Failure)!' | sed 's/^/    test: /'
  fi
done

echo "==> tflint"
(cd "$tf_root" && tflint --init --config "$tf_root/.tflint.hcl" >/dev/null && tflint --recursive --config "$tf_root/.tflint.hcl")
echo "    tflint ok"
