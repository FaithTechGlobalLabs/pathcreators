#!/usr/bin/env bash
# Per-team database size check (DATA-03): what the orchestrator runs every few minutes.
#
# Postgres has no per-database size quota, and DigitalOcean Managed Postgres adds none. So:
#   < 80 % of the limit   ok
#   >= 80 %               "near the limit" (flag on the console)
#   >= 100 %              read-only: new sessions default to read-only transactions, so writes
#                         fail with "cannot execute INSERT in a read-only transaction"; open
#                         sessions are ended so they reconnect read-only
#   >= 120 %              stopped: the role's connection limit drops to 0. A team can switch
#                         read-only off in its own session, so this is the backstop.
# Back under 80 % (data deleted, or the limit raised), the database is unlocked.
# The team role does not own its database, so it cannot ALTER DATABASE the setting away.
# Recovery when locked: raise the limit (namespace annotation), or a cleanup window
# (db-maintenance.sh cleanup / compact / end): during the window nothing is locked, the team
# deletes data, the platform compacts the tables (VACUUM FULL) to give the space back.
#
#   spikes/E02.S3/cluster/db-size-check.sh          check every team namespace
# The limit is PC_TEAM_DB_LIMIT_MB (default 100), or the namespace annotation
# pathcreators.io/db-limit-mb for one team. The database name comes from the namespace's
# pathcreators.io/db annotation (the platform's mapping), never from the team's Secret.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"
guard_cluster

default_mb=${PC_TEAM_DB_LIMIT_MB:-100}
conn_limit=${PC_TEAM_DB_CONN_LIMIT:-5}
psql_admin() { kubectl -n pathcreators-teams-db exec -i teams-postgres-0 -- psql -qAtX -U teams_admin -d postgres -v ON_ERROR_STOP=1 "$@"; }

printf '%-16s %-22s %10s %10s %6s  %s\n' namespace database size_kb limit_kb used state
for ns in $(kubectl get ns -l pathcreators.io/kind=team -o jsonpath='{.items[*].metadata.name}'); do
  db=$(kubectl get ns "$ns" -o jsonpath='{.metadata.annotations.pathcreators\.io/db}')
  [[ "$db" =~ ^[a-z0-9_]{1,63}$ ]] || { echo "$ns: no valid pathcreators.io/db annotation, skipped" >&2; continue; }
  limit_mb=$(kubectl get ns "$ns" -o jsonpath='{.metadata.annotations.pathcreators\.io/db-limit-mb}')
  cleanup_until=$(kubectl get ns "$ns" -o jsonpath='{.metadata.annotations.pathcreators\.io/db-cleanup-until}')
  limit_kb=$(( ${limit_mb:-$default_mb} * 1024 ))
  read -r size_kb ro stopped < <(psql_admin -F ' ' <<SQL
SELECT pg_database_size('$db') / 1024,
       EXISTS (SELECT 1 FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase
                WHERE d.datname = '$db' AND s.setrole = 0 AND 'default_transaction_read_only=on' = ANY (s.setconfig)),
       (SELECT rolconnlimit = 0 FROM pg_roles WHERE rolname = '$db');
SQL
)
  pct=$(( size_kb * 100 / limit_kb ))
  if [ -n "$cleanup_until" ] && [ "$cleanup_until" -gt "$(date +%s)" ]; then
    kubectl annotate ns "$ns" --overwrite "pathcreators.io/db-state=cleanup-window" >/dev/null
    printf '%-16s %-22s %10s %10s %5s%%  %s\n' "$ns" "$db" "$size_kb" "$limit_kb" "$pct" "cleanup-window"
    continue
  fi
  state=ok
  if [ "$pct" -ge 120 ]; then
    state=stopped
    [ "$stopped" = t ] || psql_admin -c "ALTER ROLE \"$db\" CONNECTION LIMIT 0" -c "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '$db'" >/dev/null
  elif [ "$pct" -ge 100 ]; then
    state=read-only
  elif [ "$pct" -ge 80 ]; then
    state=near-limit
    [ "$ro" = t ] && state=read-only  # stays locked until it is back under 80 %
  fi
  if [ "$pct" -ge 100 ] && [ "$ro" != t ]; then
    psql_admin -c "ALTER DATABASE \"$db\" SET default_transaction_read_only = on" \
      -c "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '$db'" >/dev/null
  elif [ "$pct" -lt 80 ] && { [ "$ro" = t ] || [ "$stopped" = t ]; }; then
    psql_admin -c "ALTER DATABASE \"$db\" RESET default_transaction_read_only" -c "ALTER ROLE \"$db\" CONNECTION LIMIT $conn_limit" >/dev/null
    state=unlocked
  fi
  kubectl annotate ns "$ns" --overwrite "pathcreators.io/db-state=$state" >/dev/null
  printf '%-16s %-22s %10s %10s %5s%%  %s\n' "$ns" "$db" "$size_kb" "$limit_kb" "$pct" "$state"
done
