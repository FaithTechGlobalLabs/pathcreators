#!/usr/bin/env bash
# Backup and restore drill for the platform database (DATA-04, E01.S2.T8).
#
#   scripts/db-restore-drill.sh [--in-place]
#
# Proves that a backup brings back data written before it, and only that:
#   1. writes marker A to a drill table,
#   2. takes a backup with scripts/db-backup.sh,
#   3. writes marker B and deletes marker A (data written after the backup, and a loss),
#   4. restores the backup into a scratch database (default) or over the platform DB
#      (--in-place: local staging only, the app keeps running),
#   5. checks: marker A is back, marker B is not, the Alembic revision matches,
#   6. drops the scratch database and the drill table, deletes the helper pod.
# Exits non-zero if any check fails. Uses KUBECONFIG, or local staging's when unset.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
if [ -z "${KUBECONFIG:-}" ]; then
  # shellcheck source=scripts/lib/local-staging-env.sh
  . "$repo_root/scripts/lib/local-staging-env.sh"
  export KUBECONFIG="$PC_STAGING_KUBECONFIG"
fi
db="$repo_root/scripts/db-backup.sh"
in_place=0
[ "${1:-}" = --in-place ] && in_place=1

context=$(kubectl config current-context)
if [ "$in_place" -eq 1 ] && [[ "$context" != k3d-* ]]; then
  echo "drill: --in-place is for local staging (k3d) only; current context is $context" >&2
  exit 2
fi

scratch=pathcreators_restore_drill
backup="$repo_root/.run/backups/drill-$(date -u +%Y%m%dT%H%M%SZ).dump"
mkdir -p "$(dirname "$backup")"
marker_a="before-backup-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
marker_b="after-backup-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
fail=0
check() { if [ "$2" = "$3" ]; then echo "  ok    $1"; else echo "  FAIL  $1 (got '$2', want '$3')"; fail=1; fi; }

cleanup() {
  "$db" psql "DROP DATABASE IF EXISTS $scratch WITH (FORCE)" >/dev/null 2>&1 || true
  "$db" psql "DROP TABLE IF EXISTS ops_restore_drill" >/dev/null 2>&1 || true
  "$db" cleanup || true
}
trap cleanup EXIT
started=$(date +%s)

echo "drill: 1. write marker A ($context)"
"$db" psql "CREATE TABLE IF NOT EXISTS ops_restore_drill (marker text PRIMARY KEY, written_at timestamptz NOT NULL DEFAULT now());
INSERT INTO ops_restore_drill (marker) VALUES ('$marker_a');" >/dev/null
revision=$("$db" psql "SELECT version_num FROM alembic_version")

echo "drill: 2. back up"
"$db" backup --out "$backup"

echo "drill: 3. write marker B, delete marker A"
"$db" psql "INSERT INTO ops_restore_drill (marker) VALUES ('$marker_b'); DELETE FROM ops_restore_drill WHERE marker = '$marker_a';" >/dev/null
check "marker A is gone before the restore" "$("$db" psql "SELECT count(*) FROM ops_restore_drill WHERE marker = '$marker_a'")" 0

if [ "$in_place" -eq 1 ]; then
  echo "drill: 4. restore over the platform DB"
  "$db" restore "$backup" --in-place --yes
  query() { "$db" psql "$1"; }
else
  echo "drill: 4. restore into scratch database $scratch"
  "$db" psql "DROP DATABASE IF EXISTS $scratch WITH (FORCE)" >/dev/null 2>&1
  "$db" restore "$backup" --into "$scratch"
  query() {
    kubectl -n "${PC_DB_NAMESPACE:-pathcreators-system}" exec -i pc-db-backup -- sh -c \
      'u=$(sed -e "s#^postgresql+asyncpg://#postgresql://#" -e "s#ssl=require#sslmode=require#" /run/secrets/database_url); u=$(printf %s "$u" | sed -E "s#/[^/?]+(\?|$)#/'"$scratch"'\1#"); psql -v ON_ERROR_STOP=1 -qAt "$u"' <<<"$1"
  }
fi

echo "drill: 5. verify"
check "marker A (written before the backup) is restored" "$(query "SELECT count(*) FROM ops_restore_drill WHERE marker = '$marker_a'")" 1
check "marker B (written after the backup) is absent" "$(query "SELECT count(*) FROM ops_restore_drill WHERE marker = '$marker_b'")" 0
check "Alembic revision matches ($revision)" "$(query "SELECT version_num FROM alembic_version")" "$revision"

echo "drill: 6. clean up"
if [ "$fail" -ne 0 ]; then
  echo "drill: FAILED (backup kept at $backup)" >&2
  exit 1
fi
echo "drill: PASSED in $(($(date +%s) - started))s. Backup: $backup"
