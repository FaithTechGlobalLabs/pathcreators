#!/usr/bin/env bash
# Provision one team (what the orchestrator does in PROV-01, by hand):
#   1. namespace, quota, limits, network policies, deploy identity, route   (team/namespace.yaml)
#   2. database + role with a connection limit on the teams server          (team/provision-db.sql)
#   3. the Secret team-db with the connection details, in the team namespace (DATA-02, GIT-08)
#   4. a kubeconfig for the deploy ServiceAccount, for the repo's Actions secret (HOST-04)
# Idempotent: re-running keeps the existing DB password and only refreshes the token.
#
#   spikes/E02.S3/cluster/provision-team.sh EVENT TEAM
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"
# shellcheck source=names.sh
. "$here/names.sh"
guard_cluster

event=${1:?event}; team=${2:?team}
team_names "$event" "$team"
export EVENT=$event TEAM=$team TEAM_KEY TEAM_DB
export NS=$TEAM_NS
export HOST="${team}.${event}.apps.${PC_STAGING_DOMAIN}"
export GATEWAY_NAME GATEWAY_SECTION
GATEWAY_NAME=$(cat "$SPIKE_RUN/events/$event/gateway-name")
GATEWAY_SECTION=$(cat "$SPIKE_RUN/events/$event/gateway-section")
conn_limit=${PC_TEAM_DB_CONN_LIMIT:-5}
db_host=teams-postgres.pathcreators-teams-db.svc.cluster.local
token_ttl=${PC_DEPLOY_TOKEN_TTL:-72h}   # the event window plus a margin; rotated by re-running

state="$SPIKE_RUN/teams/$event-$team"
mkdir -p "$state" && chmod 700 "$state"

echo "== team $team (event $event): namespace $NS, https://$HOST:$PC_STAGING_HTTPS_PORT/"
envsubst '${NS} ${TEAM} ${EVENT} ${TEAM_KEY} ${TEAM_DB} ${HOST} ${GATEWAY_NAME} ${GATEWAY_SECTION}' <"$here/team/namespace.yaml" | kubectl apply -f - | sed 's/^/   /'

# --- database --------------------------------------------------------------------------
role=$TEAM_DB
db=$TEAM_DB
if kubectl -n "$NS" get secret team-db >/dev/null 2>&1; then
  password=$(kubectl -n "$NS" get secret team-db -o jsonpath='{.data.PGPASSWORD}' | base64 -d)
else
  password=$(openssl rand -hex 24)
fi
{
  printf '\\set role %s\n\\set db %s\n\\set conn_limit %s\n' "$role" "$db" "$conn_limit"
  printf '\\set password %s\n' "$password"
  cat "$here/team/provision-db.sql"
} | kubectl -n pathcreators-teams-db exec -i teams-postgres-0 -- psql -q -U teams_admin -d postgres -v ON_ERROR_STOP=1 >/dev/null
echo "   database $db, role $role, connection limit $conn_limit"

# TLS with full verification: the server's CA goes into the Secret too. Locally it is the
# cluster's local CA; on DigitalOcean it is the managed cluster's CA (GET /v2/databases/{id}/ca).
kubectl -n cert-manager get secret pathcreators-local-ca -o jsonpath='{.data.ca\.crt}' | base64 -d >"$state/db-ca.crt"
kubectl -n "$NS" create secret generic team-db \
  --from-literal=database_url="postgresql://${role}:${password}@${db_host}:5432/${db}?sslmode=verify-full&sslrootcert=/etc/team-db/ca.crt" \
  --from-file=ca.crt="$state/db-ca.crt" \
  --from-literal=PGHOST="$db_host" --from-literal=PGPORT=5432 \
  --from-literal=PGDATABASE="$db" --from-literal=PGUSER="$role" --from-literal=PGPASSWORD="$password" \
  --from-literal=PGSSLMODE=verify-full --from-literal=PGSSLROOTCERT=/etc/team-db/ca.crt \
  --dry-run=client -o yaml | kubectl label --local -f - -o yaml app.kubernetes.io/managed-by=pathcreators | kubectl apply -f - >/dev/null
echo "   secret $NS/team-db (database_url with sslmode=verify-full, PG*, ca.crt)"
unset password

# --- deploy identity -------------------------------------------------------------------
# A bound, expiring token (TokenRequest), not a never-expiring token Secret.
token=$(kubectl -n "$NS" create token deploy --duration="$token_ttl")
server=$(kubectl config view --raw --minify -o jsonpath='{.clusters[0].cluster.server}')
ca=$(kubectl config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')
(umask 077 && cat >"$state/deploy-kubeconfig" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: pathcreators
    cluster: { server: "$server", certificate-authority-data: "$ca" }
users:
  - name: deploy
    user: { token: "$token" }
contexts:
  - name: deploy
    context: { cluster: pathcreators, user: deploy, namespace: "$NS" }
current-context: deploy
EOF
)
unset token
echo "   deploy ServiceAccount token (ttl $token_ttl) -> $state/deploy-kubeconfig"
echo "$NS" >"$state/namespace"
echo "$TEAM_REPO" >"$state/repo"
echo "$HOST" >"$state/host"
