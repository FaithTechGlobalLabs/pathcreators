# Local staging (k3d)

Local staging stands in for DigitalOcean staging until the account exists (ADR-011). It is a real Kubernetes cluster, built with the same Terraform add-ons, Helm chart, deploy script and smoke test as staging. Only the paid resources are swapped for local ones.

| DigitalOcean staging | Local staging |
| --- | --- |
| DOKS, system + teams node pools | k3d: a server node labelled `system` and an agent node labelled `teams` and tainted |
| DO load balancer (PROXY protocol) → Envoy Gateway | k3d load balancer on `127.0.0.1:<https port>` → Envoy Gateway (no PROXY protocol) |
| Let's Encrypt wildcard certificates on the Gateway listeners (DNS-01) | cert-manager self-signed CA → `pathcreators-local-ca` ClusterIssuer → the same wildcard certificates |
| `staging.pathcreators.faithtech.com` | `staging.pathcreators.localtest.me` (always resolves to 127.0.0.1) |
| DOCR | k3d registry `k3d-<cluster>-registry` on `127.0.0.1:<registry port>` |
| Managed Postgres + Valkey | Postgres 16 + Redis 7 in the cluster (Terraform `local-data`) |
| Managed Postgres "teams" (team databases, D-08) | Postgres 16 in `pathcreators-teams-db` with its own CA and a non-superuser admin (`local-data`); its admin URL and CA are in the worker-only Secret `pathcreators-worker` |
| Team namespace policies and orchestrator RBAC | `helm_release.team_policies` (the team-namespace chart, `mode=cluster`) in `envs/local` |
| Email provider (SMTP) | Mailpit in the cluster (`local-data`): `kubectl -n pathcreators-system port-forward svc/pathcreators-mailpit 8025:8025` |
| Sentry, on-call email/Slack | the ops stub in `monitoring` records Sentry envelopes and Alertmanager webhooks ([observability.md](./observability.md)) |
| CD on merge to main | `just deploy-local-staging`, or the post-receive hook on a local bare remote |

Needs Docker, k3d 5.x, kubectl, Helm 3, Terraform ≥ 1.11 and jq. `--browser` smoke tests also need Chrome or Chromium.

## Start, stop, recreate

```sh
just local-staging-up        # cluster + registry + terraform apply envs/local + app secrets (~3 min)
just deploy-local-staging    # build, push, migrate, roll out, smoke-test (~1-3 min)
just local-staging-status    # nodes, pods, URL
just local-staging-stop      # pause (keeps data); just local-staging-start resumes
just local-staging-down      # delete cluster, registry and all data
scripts/local-staging.sh recreate   # down + up
```

Then open the URL that `scripts/local-staging.sh url` prints. It shows **API: healthy · DB: connected**.

The browser does not trust the local CA. Either click through the warning, or trust the public CA certificate:

```sh
scripts/local-staging.sh ca > /tmp/pathcreators-local-ca.crt
curl --cacert /tmp/pathcreators-local-ca.crt "$(scripts/local-staging.sh url)/api/health"
```

`scripts/local-staging.sh env` prints the settings to export, including `KUBECONFIG`. The kubeconfig is in `.run/`, and the scripts never touch `~/.kube/config` or your current context.

## Names and ports

All of these are set by environment variables, and every command must see the same values:

| Variable | Default | |
| --- | --- | --- |
| `PC_STAGING_CLUSTER` | `pc-staging` | k3d adds the `k3d-` prefix to container names |
| `PC_STAGING_API_PORT` | `58450` | Kubernetes API |
| `PC_STAGING_REGISTRY_PORT` | `58451` | registry |
| `PC_STAGING_HTTP_PORT` / `PC_STAGING_HTTPS_PORT` | `58480` / `58481` | gateway (HTTP redirects to HTTPS) |
| `PC_STAGING_DOMAIN` | `staging.pathcreators.localtest.me` | zone; the app is on the apex |

Everything binds to 127.0.0.1. `up` checks every port before it creates anything.

## What `up` does

1. It creates the registry and the cluster. Traefik and the bundled metrics-server are disabled, because the add-ons come from Terraform as they do on DigitalOcean.
2. It runs `terraform apply` on `infra/terraform/envs/local`. This installs Envoy Gateway with the shared Gateway and its wildcard certificates (ADR-012), cert-manager with the local CA issuer, metrics-server, the monitoring add-on (Prometheus, Alertmanager, Grafana, blackbox exporter and the ops stub; see [observability.md](./observability.md)), Postgres, Redis and Mailpit, the `pathcreators-system` namespace, the `pathcreators-infra` Secret (`database_url` for the app's own role, `database_migrations_url` for the schema owner and `redis_url`, with generated passwords) and the `pathcreators-environment` ConfigMap (the public URL with the gateway port, for sign-in links, and the Sentry DSN of the ops stub). It also adds a CoreDNS override so pods resolve the zone to the Envoy Service. The state is stored in the cluster.
3. It runs `scripts/k8s-secrets.sh` to copy the app secrets that staging needs (`session_secret`, `credentials_master_key`, …) from `.secrets/` into the `pathcreators-app` Secret. It runs `just init-secrets` first if they are missing. Only names are printed.

## Deploying

`just deploy-local-staging` tags the images with the commit SHA. Uncommitted changes get a unique `-dirty-<time>` suffix, so what you built is always what rolls out.

It then runs `scripts/helm-deploy.sh --env local-staging`, which is the command CD uses. The migration Job runs before the new pods start. Options:

- `--skip-build`
- `--tag <tag>`
- `--no-browser`
- `--expect "<copy>"`: waits until the new text is served.

For "merge and watch it deploy", see the post-receive hook in [ci-cd.md](./ci-cd.md#the-local-stand-in).

## Troubleshooting

- **A route does not answer**: `kubectl get gateway -A` and `kubectl -n pathcreators-system get httproute -o yaml` (look at `status.parents[].conditions`).
- **A pod is stuck in `ContainerCreating`**: a Secret is missing. Run `scripts/local-staging.sh secrets`, then `kubectl -n pathcreators-system describe pod <pod>`.
- **The deploy fails at the migration**: run `kubectl -n pathcreators-system logs job/pathcreators-migrate`. The previous release keeps running (`--atomic`).
- **"port … already in use"**: choose other `PC_STAGING_*_PORT` values.
- **Start from scratch**: `scripts/local-staging.sh recreate`.
