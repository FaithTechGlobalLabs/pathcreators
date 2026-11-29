#!/usr/bin/env bash
# Logical backups of the platform database, taken from inside the cluster.
#
#   scripts/db-backup.sh backup [--out <file>]           pg_dump (custom format) to a local file
#   scripts/db-backup.sh restore <file> --into <db>      pg_restore into another database
#   scripts/db-backup.sh restore <file> --in-place --yes pg_restore over the platform database
#   scripts/db-backup.sh psql [<sql>]                    run SQL (or a shell) as the app user
#   scripts/db-backup.sh cleanup                         delete the helper pod
#
# A short-lived helper pod (postgres:16-alpine, same major as the server) mounts the
# pathcreators-infra Secret and reads database_migrations_url (the schema owner; falls back
# to database_url), so the same commands work on local
# staging and on DigitalOcean; no password ever reaches this machine. Dumps are written to
# .run/backups/ by default (git-ignored). Uses the current KUBECONFIG; PC_DB_NAMESPACE
# overrides the namespace (pathcreators-system).
#
# DigitalOcean also keeps daily backups with 7-day point-in-time recovery for managed
# Postgres; see docs/engineering/backup-restore.md for when to use which.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
namespace=${PC_DB_NAMESPACE:-pathcreators-system}
pod=pc-db-backup
image=${PC_DB_CLIENT_IMAGE:-postgres:16-alpine@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d}

context=$(kubectl config current-context 2>/dev/null) || {
  echo "db-backup: no kubectl context. Set KUBECONFIG to the target cluster first." >&2
  exit 1
}

# libpq DSN from the app's SQLAlchemy URL, computed inside the pod.
dsn_snippet='f=/run/secrets/database_migrations_url; [ -f "$f" ] || f=/run/secrets/database_url; u=$(cat "$f"); u=$(printf %s "$u" | sed -e "s#^postgresql+asyncpg://#postgresql://#" -e "s#ssl=require#sslmode=require#")'

ensure_pod() {
  if kubectl -n "$namespace" get pod "$pod" >/dev/null 2>&1; then
    kubectl -n "$namespace" wait --for=condition=Ready "pod/$pod" --timeout=120s >/dev/null
    return
  fi
  kubectl -n "$namespace" apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: $pod
  labels:
    app.kubernetes.io/part-of: pathcreators
    app.kubernetes.io/component: db-backup
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  enableServiceLinks: false
  activeDeadlineSeconds: 3600
  nodeSelector:
    pathcreators.io/pool: system
  securityContext:
    runAsNonRoot: true
    runAsUser: 70
    fsGroup: 70
  containers:
    - name: client
      image: $image
      command: ["sleep", "3600"]
      securityContext:
        allowPrivilegeEscalation: false
        capabilities: { drop: ["ALL"] }
      volumeMounts:
        - { name: infra, mountPath: /run/secrets, readOnly: true }
  volumes:
    - name: infra
      secret:
        secretName: pathcreators-infra
        defaultMode: 0440
YAML
  kubectl -n "$namespace" wait --for=condition=Ready "pod/$pod" --timeout=180s >/dev/null
}

in_pod() {
  # Runs a shell snippet in the helper pod with $u set to the platform DB's DSN.
  kubectl -n "$namespace" exec -i "$pod" -- sh -c "$dsn_snippet; $1"
}

case "${1:-}" in
  backup)
    shift
    out=""
    [ "${1:-}" = --out ] && out=$2
    if [ -z "$out" ]; then
      mkdir -p "$repo_root/.run/backups"
      out="$repo_root/.run/backups/pathcreators-$(date -u +%Y%m%dT%H%M%SZ).dump"
    fi
    ensure_pod
    echo "db-backup: dumping the platform DB ($context) to $out"
    (umask 077 && in_pod 'pg_dump --format=custom --no-owner --no-privileges "$u"' >"$out")
    [ -s "$out" ] || { echo "db-backup: the dump is empty" >&2; exit 1; }
    sum=$( (sha256sum "$out" 2>/dev/null || shasum -a 256 "$out") | cut -c1-16)
    echo "db-backup: $(wc -c <"$out" | tr -d ' ') bytes, sha256 $sum…"
    ;;
  restore)
    shift
    file=${1:?usage: restore <file> --into <db> | --in-place --yes}; shift
    into="" in_place=0 yes=0
    while [ $# -gt 0 ]; do
      case "$1" in
        --into) into=$2; shift 2 ;;
        --in-place) in_place=1; shift ;;
        --yes) yes=1; shift ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
      esac
    done
    [ -s "$file" ] || { echo "db-backup: $file is missing or empty" >&2; exit 1; }
    ensure_pod
    if [ "$in_place" -eq 1 ]; then
      [ "$yes" -eq 1 ] || { echo "db-backup: --in-place overwrites the platform DB on $context; add --yes" >&2; exit 2; }
      echo "db-backup: restoring $file over the platform DB ($context)"
      in_pod 'pg_restore --clean --if-exists --no-owner --no-privileges --exit-on-error --single-transaction -d "$u"' <"$file"
    else
      [[ "$into" =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "db-backup: --into <db> (lowercase letters, digits, _)" >&2; exit 2; }
      echo "db-backup: restoring $file into new database $into ($context)"
      in_pod "psql -v ON_ERROR_STOP=1 -q \"\$u\" -c 'CREATE DATABASE $into'"
      in_pod "t=\$(printf %s \"\$u\" | sed -E 's#/[^/?]+(\\?|\$)#/$into\\1#'); pg_restore --no-owner --no-privileges --exit-on-error --single-transaction -d \"\$t\"" <"$file"
    fi
    echo "db-backup: restore finished."
    ;;
  psql)
    shift
    ensure_pod
    if [ $# -gt 0 ]; then
      sql=$1
      in_pod 'psql -v ON_ERROR_STOP=1 -qAt "$u"' <<<"$sql"
    else
      kubectl -n "$namespace" exec -it "$pod" -- sh -c "$dsn_snippet; exec psql \"\$u\""
    fi
    ;;
  cleanup)
    kubectl -n "$namespace" delete pod "$pod" --ignore-not-found --wait=false >/dev/null
    ;;
  *)
    sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
