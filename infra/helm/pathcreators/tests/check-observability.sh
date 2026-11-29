#!/usr/bin/env bash
# Offline checks for the platform chart's observability files (E14.S3):
#   1. promtool check + unit-test the alert rules (files/alerts, tests/alerts.test.yaml);
#   2. every dashboard is valid JSON with a unique uid;
#   3. every pathcreators_* metric the dashboards and rules query is defined in the backend
#      (observability/metrics.py or catalog.py), so a rename cannot silently blank a panel.
# Needs docker (for promtool) and python3. Run from anywhere:
#   infra/helm/pathcreators/tests/check-observability.sh
set -euo pipefail

chart=$(cd "$(dirname "$0")/.." && pwd)
repo_root=$(cd "$chart/../../.." && pwd)
addon_dashboards="$repo_root/infra/terraform/modules/cluster-addons/charts/observability/dashboards"
# Same Prometheus release as kube-prometheus-stack 93.3.0 (cluster-addons).
promtool_image=${PROMTOOL_IMAGE:-quay.io/prometheus/prometheus:v3.16.0}

echo "==> promtool check rules / test rules ($promtool_image)"
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$chart:/chart:ro" -w /chart/tests \
  --entrypoint /bin/promtool "$promtool_image" check rules ../files/alerts/slo.yaml ../files/alerts/ops.yaml
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$chart:/chart:ro" -w /chart/tests \
  --entrypoint /bin/promtool "$promtool_image" test rules alerts.test.yaml

echo "==> dashboards and metric names"
python3 - "$repo_root" "$chart" "$addon_dashboards" <<'PY'
import json, re, sys
from pathlib import Path

repo, chart, addon = (Path(p) for p in sys.argv[1:4])
backend = repo / "backend/src/pathcreators/observability"
defined = set()
for src in (backend / "metrics.py", backend / "catalog.py"):
    defined |= set(re.findall(r'"(pathcreators_[a-z0-9_]+)"', src.read_text()))
suffixes = ("_bucket", "_count", "_sum", "_created")

def base(name: str) -> str:
    for s in suffixes:
        if name.endswith(s) and name.removesuffix(s) in defined:
            return name.removesuffix(s)
    return name

uids, used = {}, set()
for path in sorted([*(chart / "dashboards").glob("*.json"), *addon.glob("*.json")]):
    board = json.loads(path.read_text())
    uid = board.get("uid")
    assert uid and uid not in uids, f"{path.name}: missing or duplicate uid {uid!r}"
    uids[uid] = path.name
    used |= set(re.findall(r"\b(pathcreators_[a-z0-9_]+)", path.read_text()))
for path in (chart / "files/alerts").glob("*.yaml"):
    used |= set(re.findall(r"\b(pathcreators_[a-z0-9_]+)", path.read_text()))
used = {n for n in used if not n.endswith("_")}  # "pathcreators_http_*" in prose
missing = sorted({base(n) for n in used} - defined)
assert not missing, f"queried but not defined in the backend: {missing}"
print(f"    {len(uids)} dashboards, {len(used)} pathcreators_* names, all defined")
PY
echo "observability checks passed"
