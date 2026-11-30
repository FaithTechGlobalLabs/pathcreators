#!/usr/bin/env bash
# Create the worker's pathcreators-worker Secret on the DigitalOcean staging pilot (G-11, G-11b):
# teams_database_admin_url (doadmin, TLS verify-full against the mounted CA) and
# teams-database-ca.crt. Values go from Terraform and the DigitalOcean API through files in
# the git-ignored .secrets/staging-do/worker/ into kubectl; nothing is printed.
#
#   DIGITALOCEAN_ACCESS_TOKEN=… KUBECONFIG=… scripts/staging-do-worker-secret.sh
#
# doctl runs with an empty config file: on a machine where doctl is logged into another
# account, its context would otherwise win over the token (docs/engineering/staging-on-digitalocean.md).
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
infra="$repo_root/infra/terraform/envs/staging/10-infra"
out="$repo_root/.secrets/staging-do/worker"
: "${DIGITALOCEAN_ACCESS_TOKEN:?set DIGITALOCEAN_ACCESS_TOKEN (the staging token)}"
mkdir -p "$out" && chmod 700 "$out"
empty=$(mktemp)

teams=$(terraform -chdir="$infra" output -json teams_db)
cluster_id=$(printf '%s' "$teams" | python3 -c 'import json,sys; print(json.load(sys.stdin)["cluster_id"])')

doctl --config "$empty" -t "$DIGITALOCEAN_ACCESS_TOKEN" databases get-ca "$cluster_id" -o json |
  python3 -c '
import base64, json, sys
cert = json.load(sys.stdin)["certificate"]
sys.stdout.write(cert if "BEGIN" in cert else base64.b64decode(cert).decode())
' >"$out/teams-database-ca.crt"

(
  umask 077
  printf '%s' "$teams" | python3 -c '
import json, sys, urllib.parse as u
d = json.load(sys.stdin)
user, pw = u.quote(d["admin_user"], safe=""), u.quote(d["admin_password"], safe="")
host, port = d["private_host"], d["port"]
sys.stdout.write(
    f"postgresql://{user}:{pw}@{host}:{port}/defaultdb"
    "?sslmode=verify-full&sslrootcert=/run/secrets/teams-database-ca.crt"
)
' >"$out/teams_database_admin_url"
)

kubectl -n pathcreators-system create secret generic pathcreators-worker \
  --from-file="$out/teams_database_admin_url" --from-file="$out/teams-database-ca.crt" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
echo "pathcreators-worker: teams_database_admin_url, teams-database-ca.crt applied."
