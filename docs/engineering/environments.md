# Environments

PathCreators runs in four environments. Three of them are Kubernetes and share one chart, one set of Terraform modules and one deploy script. Only the values differ, and those values are listed here.

Domains follow D-13's default (`pathcreators.faithtech.com`). Each Kubernetes environment owns **one DNS zone**:

- the web app and API are on the zone apex;
- services are on subdomains (`gateway.<zone>`), team apps under `*.apps.<zone>` (E07);
- traffic enters through one shared Gateway (Gateway API, Envoy Gateway; [ADR-012](../adr/ADR-012-gateway-api-envoy.md)) whose listeners hold the wildcard certificates for `<zone>`, `*.<zone>` and `*.apps.<zone>`.

## Matrix

| Environment | Zone (web app on the apex) | Runs on | Data | Images | TLS | Deploys |
| --- | --- | --- | --- | --- | --- | --- |
| **local** | none: `http://127.0.0.1:58173` | Docker Compose plus host processes (`just up`) | Compose Postgres 16, Redis 7, Mailpit | none (source) | none | you, by saving a file |
| **local-staging** | `staging.pathcreators.localtest.me` | k3d cluster (`just local-staging-up`) | in-cluster Postgres 16 and Redis 7 (Terraform `local-data`) | k3d registry `k3d-<cluster>-registry` | cert-manager, self-signed CA ClusterIssuer `pathcreators-local-ca` | `just deploy-local-staging`, or a push to a local bare remote with the post-receive hook |
| **staging** | `staging.pathcreators.faithtech.com` | DOKS in the `PathCreators Staging` project (fra1) | DO Managed Postgres 16 ×2 (platform, teams), DO Managed Valkey 8 | DOCR `registry.digitalocean.com/pathcreators` | Let's Encrypt via DNS-01 (DO DNS), ClusterIssuer `letsencrypt` | CD on every push to `main` |
| **production** | `pathcreators.faithtech.com` | DOKS in the `PathCreators Production` project (fra1), HA control plane | as staging, larger and with standby nodes | same DOCR registry (one per account) | as staging | CD on a `v*` tag, after the `production` environment's reviewers approve |

`*.localtest.me` is public DNS that always answers 127.0.0.1 (and `::1`), so local staging needs no `/etc/hosts` edit and makes no DNS writes. The browser URL includes the k3d gateway port, for example `https://staging.pathcreators.localtest.me:58481` (`scripts/local-staging.sh url` prints it).

## Configuration by environment

| Setting | local | local-staging | staging | production |
| --- | --- | --- | --- | --- |
| `PATHCREATORS_ENVIRONMENT` | `local` | `staging` | `staging` | `production` |
| JSON logs | off | on | on | on |
| Edge | none (Vite proxy) | Envoy Gateway behind the k3d load balancer, no PROXY protocol | Envoy Gateway behind a DO load balancer with the PROXY protocol; only the VPC range may reach Envoy | as staging |
| Trusted proxy range (`FORWARDED_ALLOW_IPS`) | n/a | `10.42.0.0/16` (k3s pods) | `10.244.0.0/16` (DOKS pods) | as staging |
| VPC (databases) | n/a | n/a | `10.110.0.0/20` | `10.120.0.0/20` |
| Secrets come from | `.secrets/<name>` | `/run/secrets/<name>`: Secret `pathcreators-infra` (Terraform) + `pathcreators-app` (from `.secrets/`) | `/run/secrets/<name>`: `pathcreators-infra` (Terraform, from managed DB outputs) + `pathcreators-app` (CD, from GitHub environment secrets `PC_<NAME>`) | as staging |
| `database_url` | Compose Postgres on 127.0.0.1 | `pathcreators-postgres.pathcreators-system.svc` | managed Postgres private host, `?ssl=require` | as staging |
| `redis_url` | Compose Redis | `pathcreators-redis.pathcreators-system.svc` | managed Valkey private host, `rediss://` | as staging |
| Replicas: api / gateway / worker / web | 1 process each (no gateway or worker yet) | 1 / 2 / 1 / 1 | 1 / 2 / 1 / 1 | 2 / 3 / 1 / 2 |
| Node pools | n/a | k3d server (label `system`), k3d agent (label `teams`, tainted) | `system` (2 × s-2vcpu-4gb), `teams` (autoscale 1–3 × s-4vcpu-8gb, tainted) | `system` (3 × s-4vcpu-8gb), `teams` (autoscale 2–10 × s-8vcpu-16gb, tainted) |
| Chart values | n/a | `values-local-staging.yaml` | `values-staging.yaml` | `values-production.yaml` |
| Terraform | n/a | `envs/local` (applied) | `envs/staging/10-infra` + `20-cluster` | `envs/production/10-infra` + `20-cluster` |

The secret names are the same everywhere, because the file name is the setting name (implementation-plan §6). `config/secrets.manifest.yaml` says which names each environment needs.

## Names

| What | Name |
| --- | --- |
| Platform namespace | `pathcreators-system` |
| Helm release | `pathcreators` |
| Images | `pathcreators-backend` (api, worker, gateway, migrate), `pathcreators-web` |
| Shared Gateway | `pathcreators-gateway/pathcreators`; listeners `https-apex`, `https-services` (routes from `pathcreators-system` only), `https-apps` (routes from namespaces labelled `pathcreators.io/team-routes=allowed`), `http` (redirect) |
| TLS secrets (Gateway namespace) | `pathcreators-wildcard-tls` (`<zone>`, `*.<zone>`), `pathcreators-apps-tls` (`*.apps.<zone>`) |
| Routes | HTTPRoutes `pathcreators` (apex) and `pathcreators-gateway` (`gateway.<zone>`, 32 MiB body limit, 900 s timeout) |
| Secrets | `pathcreators-infra` (`database_url`, `redis_url`), `pathcreators-app` (everything else) |
| Node pool label | `pathcreators.io/pool=system` or `teams`; the teams pool has a `NoSchedule` taint |

Related pages: [infrastructure.md](./infrastructure.md) (Terraform), [ci-cd.md](./ci-cd.md), [local-staging.md](./local-staging.md) and [backup-restore.md](./backup-restore.md).
