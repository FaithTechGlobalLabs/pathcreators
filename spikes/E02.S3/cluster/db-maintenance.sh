#!/usr/bin/env bash
# Recovery for a team database that hit its size limit (DATA-03), run by the platform
# (in E07: event manager actions on the console).
#
#   db-maintenance.sh cleanup NAMESPACE [MINUTES]   open a cleanup window (default 30 min): the
#                                                   database is unlocked and the size job leaves
#                                                   it alone, so the team can delete data
#   db-maintenance.sh compact NAMESPACE             VACUUM FULL the team's tables, so deleted
#                                                   rows give their space back (plain deletes
#                                                   do not shrink the database)
#   db-maintenance.sh end NAMESPACE                 close the window and run the size check
# The other way out is to raise the limit:
#   kubectl annotate ns NAMESPACE pathcreators.io/db-limit-mb=<MB> --overwrite
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"
guard_cluster

cmd=${1:?command}; ns=${2:?namespace}
db=$(kubectl get ns "$ns" -o jsonpath='{.metadata.annotations.pathcreators\.io/db}')
[[ "$db" =~ ^[a-z0-9_]{1,63}$ ]] || { echo "$ns has no valid pathcreators.io/db annotation" >&2; exit 2; }
conn_limit=${PC_TEAM_DB_CONN_LIMIT:-5}
psql_admin() { kubectl -n pathcreators-teams-db exec -i teams-postgres-0 -- psql -qAtX -U teams_admin -v ON_ERROR_STOP=1 "$@"; }

case "$cmd" in
  cleanup)
    until=$(( $(date +%s) + ${3:-30} * 60 ))
    kubectl annotate ns "$ns" --overwrite "pathcreators.io/db-cleanup-until=$until" "pathcreators.io/db-state=cleanup-window" >/dev/null
    psql_admin -d postgres -c "ALTER DATABASE \"$db\" RESET default_transaction_read_only" -c "ALTER ROLE \"$db\" CONNECTION LIMIT $conn_limit" >/dev/null
    echo "$ns: cleanup window open until $(date -d "@$until" -u +%H:%M:%SZ 2>/dev/null || echo "$until"); $db accepts writes"
    ;;
  compact)
    # The team owns its tables. The admin acts as the team role (it may: it created it), so
    # this also works on DigitalOcean, where doadmin is not a superuser.
    before=$(psql_admin -d postgres -c "SELECT pg_database_size('$db') / 1024")
    psql_admin -d "$db" <<SQL >/dev/null
GRANT "$db" TO CURRENT_USER;
SET ROLE "$db";
SET client_min_messages = error;
VACUUM FULL;
RESET ROLE;
REVOKE "$db" FROM CURRENT_USER;
SQL
    after=$(psql_admin -d postgres -c "SELECT pg_database_size('$db') / 1024")
    echo "$ns: compacted $db from $before KB to $after KB"
    ;;
  end)
    kubectl annotate ns "$ns" pathcreators.io/db-cleanup-until- >/dev/null
    "$here/db-size-check.sh" | grep -E "^(namespace|$ns) "
    ;;
  *) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
