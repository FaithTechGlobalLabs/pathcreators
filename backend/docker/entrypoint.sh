#!/bin/sh
# Container entrypoint for the backend image. One image, four roles:
#
#   api       FastAPI web + admin API          (pathcreators.app:create_app)
#   gateway   AI gateway + MCP                 (pathcreators.gateway.app:create_app, E06.S2)
#   worker    Procrastinate worker             (python -m pathcreators.jobs, E05.S3): every
#             background job, outbox dispatch and the provisioning orchestrator; /healthz on
#             $PORT (pathcreators/jobs/README.md)
#   migrate   alembic upgrade head             (Helm pre-install/pre-upgrade hook)
#
# A role whose module is missing runs docker/placeholder.py, which says so in its logs and
# answers /healthz, so the deployments, probes and secrets are exercised from day one.
set -eu

port=${PORT:-8000}
# X-Forwarded-For/Proto are honoured only from these proxies (comma-separated IPs/CIDRs).
# The chart sets the pod network, where only the Envoy gateway proxies may connect from
# (NetworkPolicy). Default: nobody but localhost.
forwarded_allow_ips=${FORWARDED_ALLOW_IPS:-127.0.0.1}

has_module() {
  python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$1') else 1)" 2>/dev/null
}

role=${1:-api}
case "$role" in
  api)
    # Proxy headers are trusted only inside the app (trusted_proxy_cidrs, falling back to
    # FORWARDED_ALLOW_IPS), so uvicorn itself must not rewrite the client address.
    exec uvicorn pathcreators.app:create_app --factory --host 0.0.0.0 --port "$port" \
      --no-proxy-headers --no-access-log
    ;;
  gateway)
    if has_module pathcreators.gateway.app; then
      exec uvicorn pathcreators.gateway.app:create_app --factory --host 0.0.0.0 --port "$port" \
        --proxy-headers --forwarded-allow-ips "$forwarded_allow_ips" --no-access-log
    fi
    exec python /app/docker/placeholder.py gateway "$port"
    ;;
  worker)
    if has_module pathcreators.jobs.__main__; then
      exec python -m pathcreators.jobs
    fi
    exec python /app/docker/placeholder.py worker "$port"
    ;;
  migrate)
    # A new pod's network policy can take a few seconds to admit it (and a managed DB a few
    # seconds to accept connections), so retry; Alembic applies each migration in its own
    # transaction, so a retry after a real failure just fails again.
    attempt=1
    until alembic upgrade head; do
      if [ "$attempt" -ge "${MIGRATE_ATTEMPTS:-10}" ]; then
        echo "migrate: alembic upgrade head failed $attempt times" >&2
        exit 1
      fi
      echo "migrate: attempt $attempt failed; retrying in 3s" >&2
      attempt=$((attempt + 1))
      sleep 3
    done
    ;;
  *)
    exec "$@"
    ;;
esac
