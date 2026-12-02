# Staging on DigitalOcean

This is how PathCreators' staging runs on DigitalOcean before the Spaces bucket, the GitHub org, the
email provider and the AI keys exist. Everything that is missing runs behind the same interfaces as
local staging:

- **Domain:** `staging.pathcreators.estephanbe.com`, a zone the owner delegated to DigitalOcean DNS, with Let's Encrypt DNS-01 wildcard certificates. sslip.io is only a fallback for a cluster without a domain ([Fallback](#fallback-without-a-domain-sslipio)).
- **Email:** in-cluster Mailpit.
- **AI gateway:** an in-cluster mock Anthropic API as the only upstream.
- **GitHub:** the fake and in-memory GitHub modes.

| What | Where |
| --- | --- |
| Web app and API | <https://staging.pathcreators.estephanbe.com> |
| AI gateway (Claude Code's `ANTHROPIC_BASE_URL`) | <https://gateway.staging.pathcreators.estephanbe.com> |
| Team apps | `https://<team>.<event>.apps.staging.pathcreators.estephanbe.com` |

Staging was built with this runbook on 2026-11-30: see [Results](#results-2026-11-30) for the smoke
checks and the open items. The plan's own staging (`staging.pathcreators.faithtech.com`, state in
Spaces) is still Terraform's default: the pilot only adds `pilot.tfvars` and a local backend override.

## 0. Before anything: the right account

- **Token file format.** `.secrets/digitalocean_token` held `<NAME>=dop_v1_…` during phase 1 (so `$(cat …)` gave HTTP 401); it now holds the bare token. The snippet below handles both.
- **`doctl` ignores the token you give it when it has a configured context.** On this Mac `doctl` is logged into a different account (its current context runs unrelated `ts-…` clusters and `ts-registry-space`). Neither `DIGITALOCEAN_ACCESS_TOKEN` nor `-t` overrides that context. Every `doctl` call below therefore runs with an empty config file, and you check the account first.

Every command below uses these variables. Set them once per shell:

```sh
export PC_REPO=<the checkout you run from>                 # the main checkout after the merge
export PC_SECRETS=$PC_REPO/.secrets                         # git-ignored; the tokens live here
export PC_TFSTATE_DIR=<private folder outside every checkout> # mkdir -m 700; holds the live state
export PC_TFSTATE_BACKUP=<another private folder>           # mkdir -m 700; one copy per apply
export TF_VAR_infra_state_path=$PC_TFSTATE_DIR/staging/10-infra/terraform.tfstate
cd "$PC_REPO"
export DIGITALOCEAN_TOKEN=$(sed -e 's/^[A-Z_]*=//' -e 's/[[:space:]]*$//' "$PC_SECRETS/digitalocean_token")
export DIGITALOCEAN_ACCESS_TOKEN=$DIGITALOCEAN_TOKEN
mkdir -p .run && : > .run/doctl-empty.yaml                  # .run/ is git-ignored; holds no token
pcdoctl() { doctl --config "$PWD/.run/doctl-empty.yaml" -t "$DIGITALOCEAN_ACCESS_TOKEN" "$@"; }
pcdoctl kubernetes cluster list                            # must NOT list ts-… clusters
pcdoctl registry get                                       # before 10-infra: "registry does not exist"
# lets staging's 20-cluster warn if the DNS-01 token is this one (compared by hash, never the value)
export TF_VAR_digitalocean_token_sha256=$(printf %s "$DIGITALOCEAN_TOKEN" | shasum -a 256 | cut -d' ' -f1)
```

Never print, echo or write either variable. The Terraform provider reads `DIGITALOCEAN_TOKEN`, so the
token never appears in a plan or the state.

**What the account held at plan time (2026-11-30, read-only, names only):** one project
`first-project` (the default); no Kubernetes clusters, VPCs, databases, load balancers, registry,
domains, droplets, volumes, reserved IPs, apps, firewalls or tags. The droplet limit is 10, and the
pilot uses 3 to 5 droplets. Every resource below is new, carries the `pc-staging` prefix (the
registry's global name is `pathcreators-staging`), and is tagged `pathcreators` and `env:staging`
where DigitalOcean supports tags. VPCs, projects and registries cannot be tagged. Nothing existing is
imported, adopted or changed. The VPC range `10.110.0.0/20` and the pod and service networks
`10.140.0.0/16` and `10.141.0.0/16` collide with nothing in the account. DigitalOcean refuses the
module default `10.244.0.0/16` as reserved: the first apply failed on it at the cluster.

### The domain and its delegation

The owner controls `estephanbe.com` at Cloudflare and has delegated
`staging.pathcreators.estephanbe.com` to DigitalOcean DNS: three NS records in Cloudflare, DNS-only,
pointing to `ns1.digitalocean.com`, `ns2.digitalocean.com` and `ns3.digitalocean.com`. Nothing
else is done at Cloudflare, and no Cloudflare credential is used by the platform, the cluster or any script in this repo. The owner's Cloudflare token stays in the owner's local `.secrets/` and was used once, by hand, to add the three NS records.
10-infra creates the zone in the PathCreators DigitalOcean account (`dns_zone` in `pilot.tfvars`), and
20-cluster writes its records:

- the apex and `*` A records point at the gateway load balancer;
- cert-manager's `_acme-challenge` TXT records are written there for DNS-01.

A DNS wildcard answers any name below the zone that has no record of its own, so
`<team>.<event>.apps.<zone>` resolves too.

```sh
dig NS staging.pathcreators.estephanbe.com @adi.ns.cloudflare.com +short   # the delegation, at the parent
dig +short staging.pathcreators.estephanbe.com @1.1.1.1                       # the LB IP, once 20-cluster ran
dig +short gateway.staging.pathcreators.estephanbe.com @8.8.8.8
```

To undo it:

1. Destroy the DigitalOcean domain: `dns_zone = null` in `10-infra/pilot.tfvars` and apply, or tear everything down (step 8).
2. The orchestrator removes the three NS records in Cloudflare.

Until both are done, the parent keeps pointing at DigitalOcean.

## 1. Stage 1: `10-infra` (DigitalOcean resources)

```sh
cd "$PC_REPO/infra/terraform/envs/staging/10-infra"
mkdir -p -m 700 "$PC_TFSTATE_DIR/staging/10-infra" "$PC_TFSTATE_DIR/staging/20-cluster" "$PC_TFSTATE_BACKUP"
cp ../local-backend.tf.example backend_override.tf          # git-ignored; state outside the checkout
terraform init -backend-config="path=$PC_TFSTATE_DIR/staging/10-infra/terraform.tfstate"
terraform plan -var-file=pilot.tfvars -out=.plans/10-infra.tfplan   # a fresh account: only creates (15 with the zone)
terraform apply .plans/10-infra.tfplan                      # about 10 minutes (databases are the slow part)
chmod 600 "$PC_TFSTATE_DIR"/staging/*/terraform.tfstate* .plans/*
cp "$PC_TFSTATE_DIR/staging/10-infra/terraform.tfstate" "$PC_TFSTATE_BACKUP/10-infra-$(date +%Y%m%dT%H%M%S).tfstate"
```

The state holds the database and cache passwords. **Back it up after every apply.** If you lose it,
the paid resources are orphaned and you can only delete them by hand.

What gets created:

| Resource | Name | Size |
| --- | --- | --- |
| Project | `pc-staging` | n/a |
| VPC | `pc-staging-fra1` | `10.110.0.0/20` |
| DOKS cluster, non-HA, 1.36.x | `pc-staging` | control plane free |
| Node pool "system" (fixed) | `pc-staging-system` | 2 × s-2vcpu-4gb, tag `pc-staging-system` |
| Node pool "teams" (autoscaling, tainted) | `pc-staging-teams` | s-4vcpu-8gb, min 1, max 3 |
| Container registry | `pathcreators-staging` | basic (5 repositories, 5 GiB) |
| Managed Postgres (platform) | `pc-staging-platform` | db-s-1vcpu-2gb × 1, PG 16, db `pathcreators`, user `pathcreators_app` |
| Managed Postgres (teams) | `pc-staging-teams` | db-s-1vcpu-1gb × 1, PG 16 |
| Managed Valkey (cache) | `pc-staging-cache` | db-s-1vcpu-1gb × 1, Valkey 8 |
| DNS zone | `staging.pathcreators.estephanbe.com` | free |
| 3 database firewalls, the project attachment | n/a | n/a |

**Database firewalls on a VPC-native cluster.** Pods reach the VPC with their own pod IPs
(`10.140.x`), not the node's. So the plan's platform DB and cache rule, "trust only droplets tagged
`pc-staging-system`", matches only host-network pods and blocked every platform pod; the first
migration timed out. Staging therefore sets `platform_db_trust_cluster = true`: the platform DB and
cache also trust the cluster (rule type `k8s`), as the teams DB always did. Team pods are kept away
from the platform DB and cache by two other layers:

- the team namespaces' egress NetworkPolicy, which allows no private range except the teams DB `/32`;
- the platform credentials, which never reach a team namespace.

The firewall is no longer a third layer. Production has the same problem; see the results section.

The plan's staging sizes are kept except the teams Postgres, which drops to the smallest node. A
pilot's handful of team databases fits in it (22 connections). One system node was considered and
rejected: the platform, monitoring and add-ons request about 4 GiB, which does not fit one
s-2vcpu-4gb, and one s-4vcpu-8gb costs the same as two small nodes and loses node redundancy.

### Registry decision

The account has no container registry (`doctl registry get` returned 404), so the pilot creates the
account's single registry, `pathcreators-staging`. Names are global across DigitalOcean: if the name
is taken, the apply fails at the registry, and you re-run with `-var registry_name=<other>` (and
change `values-staging-pilot.yaml` to match). **Basic, not Starter:** Starter allows one repository
and 500 MiB, and there are two images plus their build caches. If the account ever holds someone
else's registry, set `registry_enabled = false`, which creates, reads and integrates no registry. The
images then need another private path, for example an in-cluster registry behind the Gateway with
authentication. Never use a public registry.

**No DOKS registry integration (security review).** DOKS registry integration copies a DOCR pull
secret into *every* namespace, team namespaces included. A team pod could mount it, because Kubernetes
RBAC does not gate a pod mounting a Secret from its own namespace, so it could pull platform images.
So:

- 10-infra sets `kubernetes_registry_integration = false`. The planned cluster has `registry_integration = false`.
- 20-cluster mints a **read-only** DOCR credential (`digitalocean_container_registry_docker_credentials`, `write = false`, 90 days). It writes that credential as the `dockerconfigjson` Secret `pathcreators-registry` only into `pathcreators-system` and `pc-staging-mock` (`registry_pull_namespaces`). The module refuses `team-*`, `default` and `kube-system`.
- Team namespaces cannot read Secrets through the API anyway. The `team-deploy` ClusterRole (`infra/helm/team-namespace/templates/orchestrator-rbac.yaml`, rules at the top) grants deployments, replicasets, services, configmaps, pods and logs, and no Secrets. Team pods get no API token: `automountServiceAccountToken: false` on both ServiceAccounts (`identity.yaml`), and the pods admission policy refuses it (`cluster-policies.yaml`). Security batch 2 (on main since `73b82f6`, installed on staging) also refuses projected `serviceAccountToken` volumes (F-09). It also pins RoleBinding subjects (F-06), so nothing in a team namespace can be bound to a role that reads Secrets. The real guarantee is that the DOCR secret is never placed in a team namespace at all.
- **Team apps' images** never come from DOCR. They are built by each team repo's GitHub Actions and pulled from GHCR with the team's own `ghcr-pull` credential (G-8c, ADR-004).
- **Staging and production must not share a registry.** A DOCR credential, read-only included, can pull every repository in its registry, so separate repository paths would *not* isolate them. Production must live in its own DigitalOcean team (account) with its own registry, and CD copies the tested digests across (for example `crane copy`). The production root today still plans to reuse staging's registry (`envs/production/10-infra`, `registry_create = false`). That needs changing before production is built.
- Renew the pull credential before `terraform output registry_pull` → `expires_at`, from `20-cluster`: `terraform apply -var-file=pilot.tfvars -replace='module.platform.digitalocean_container_registry_docker_credentials.pull[0]'`.

## 2. Cluster access

```sh
mkdir -p "$PC_REPO/.run"
(umask 077; pcdoctl kubernetes cluster kubeconfig show pc-staging --expiry-seconds 28800 > "$PC_REPO/.run/kubeconfig-pc-staging")
export KUBECONFIG=$PC_REPO/.run/kubeconfig-pc-staging       # git-ignored (.run/, kubeconfig*)
kubectl get nodes -L pathcreators.io/pool                          # 2 system + 1 teams node
```

`kubeconfig show --expiry-seconds` writes the API's kubeconfig with a cluster token that lasts 8
hours. It is not the API token. Don't use `kubeconfig save`: that writes an exec-plugin entry, and the
plugin calls `doctl` with its own (wrong) context. Check that the file has a `token:` and no `exec:` block.
Terraform's 20-cluster fetches its own credentials and does not need the file.

## 3. Images (linux/amd64, pushed to the new registry)

The Mac is arm64 and the nodes are amd64. `doctl registry docker-config` writes a short-lived
registry credential. It embeds a DigitalOcean token, so it goes only into `.secrets/`, with a 1-hour
expiry:

```sh
cd "$PC_REPO"
mkdir -p .secrets/docker-pc-staging
pcdoctl registry docker-config --read-write --expiry-seconds 3600 > .secrets/docker-pc-staging/config.json
export DOCKER_CONFIG=$PWD/.secrets/docker-pc-staging
# DOCKER_CONFIG hides Docker Desktop's context; point at its socket if docker can't connect:
export DOCKER_HOST=unix://$HOME/.docker/run/docker.sock
tag=$(git rev-parse --short=12 HEAD)
PC_DOCKER_BUILD_ARGS="--platform linux/amd64" \
  scripts/build-images.sh --registry registry.digitalocean.com/pathcreators-staging --tag "$tag" --push
scripts/image-digests.sh registry.digitalocean.com/pathcreators-staging "$tag" > .run/pc-staging-digests
cat .run/pc-staging-digests                                   # backend=sha256:… web=sha256:…
```

The web image also carries the user guide at `/guide/` (built from `docs/guide` in its own stage),
so `build-images.sh` builds it from the repository root:
`docker build -f frontend/Dockerfile .`, narrowed to `frontend/` and `docs/guide/` by
`frontend/Dockerfile.dockerignore`. `docker build frontend/` no longer works. After a deploy,
`curl -sI https://$DOMAIN/guide/` answers `200`.

## 4. Stage 2: `20-cluster` (add-ons, gateway, DNS records, certificates, pull secret)

`20-cluster` cannot be planned before 10-infra exists. It reads 10-infra's outputs from the state and
fetches the live cluster's credentials for the Kubernetes and Helm providers.

**The DNS-01 token.** cert-manager needs a DigitalOcean token that can write the zone's TXT records,
and that token ends up in a Secret in the `cert-manager` namespace. Use a **custom-scoped token**
(`domain:read` + `domain:update`), created by the owner in the control panel and saved as
`.secrets/digitalocean_dns_token`. The API won't mint one: `GET /v2/tokens` returns 403. Until that
file exists, staging falls back to the full staging account token. That is accepted only because
the account is dedicated to PathCreators staging. Production refuses it: its 20-cluster compares
the two tokens' SHA-256.

```sh
cd "$PC_REPO/infra/terraform/envs/staging/20-cluster"
cp ../local-backend.tf.example backend_override.tf
terraform init -backend-config="path=$PC_TFSTATE_DIR/staging/20-cluster/terraform.tfstate"
if [ -s "$PC_SECRETS/digitalocean_dns_token" ]; then
  export TF_VAR_dns01_digitalocean_token=$(cat "$PC_SECRETS/digitalocean_dns_token")
else
  echo "WARNING: no .secrets/digitalocean_dns_token: DNS-01 uses the FULL staging token (lands in a cluster Secret)."
  export TF_VAR_dns01_digitalocean_token=$DIGITALOCEAN_TOKEN
fi
terraform plan  -var-file=pilot.tfvars -out=.plans/20-cluster.tfplan    # review: creates only, inside the cluster and the zone
terraform apply .plans/20-cluster.tfplan          # about 10 min; waits 4 min for the gateway load balancer
chmod 600 "$PC_TFSTATE_DIR"/staging/*/terraform.tfstate* .plans/*
cp "$PC_TFSTATE_DIR/staging/20-cluster/terraform.tfstate" "$PC_TFSTATE_BACKUP/20-cluster-$(date +%Y%m%dT%H%M%S).tfstate"
kubectl get certificate -A                        # pathcreators-wildcard and pathcreators-apps READY=True
```

On a fresh cluster, apply once with
`-var acme_server=https://acme-staging-v02.api.letsencrypt.org/directory`, then without it for
production certificates. A changed issuer does not reissue an existing certificate:
`kubectl -n pathcreators-gateway delete secret pathcreators-wildcard-tls` makes cert-manager issue it
again.

A brand-new cluster may fail the first apply on `helm_release` resources, with `unexpected EOF`,
`context deadline exceeded` or `no matches for kind "EnvoyProxy"`. The control plane is still
settling, and the 670 KB EnvoyProxy CRD takes a minute to become `Established`. Plan and apply again.

The gateway's load balancer is pinned to DigitalOcean's classic `REGIONAL` type
(`load_balancer_type`). DOKS now defaults new LoadBalancer Services to `REGIONAL_NETWORK`, which
sends no PROXY header and connects from client addresses, so the gateway would refuse everything. A
load balancer's type cannot change in place. If one is `REGIONAL_NETWORK`
(`pcdoctl compute load-balancer list -o json`), run
`kubectl -n envoy-gateway-system delete svc pathcreators-gateway`. Envoy Gateway recreates the
Service, DigitalOcean gives it a new LB, and the next apply points the DNS records at the new IP.

**Team web addresses: one Gateway per event, merged.** DOKS installs the Gateway API CRDs itself,
at v1.2.1, and puts them back within minutes if you upgrade them. That version has no ListenerSet and
no `allowedListeners`. So each event gets its own Gateway `apps-<event id>` of the shared GatewayClass
in `pathcreators-gateway`, with one HTTPS listener for `*.<event>.apps.<zone>` and a Let's Encrypt
DNS-01 wildcard certificate. The EnvoyProxy's `mergeGateways` runs every Gateway on the one Envoy
fleet and load balancer. The ClientTrafficPolicy selects them all by the label
`pathcreators.io/edge=shared` (PROXY protocol, TLS 1.2+). See the ADR-005 amendment. Nothing depends
on a CRD newer than v1.2.1.

**One-off cleanup on clusters from before this change** (local k3d staging, or any cluster that ran
the ListenerSet version): the orchestrator's old per-event ListenerSets stay behind and serve nothing.
Delete them once:
`kubectl -n pathcreators-gateway delete listenersets.gateway.networking.k8s.io -l pathcreators.io/event`.
They carry the event label; the shared Gateway doesn't. Re-run each event's team web address part
(Team environments → Retry), and each event gets its Gateway.

## 5. Platform secrets and stand-ins

All values go from files or Terraform outputs straight into `kubectl`. Nothing is printed.

```sh
cd "$PC_REPO"
DOMAIN=$(python3 scripts/tf_outputs.py infra/terraform/envs/staging/20-cluster domain --raw)

# (a) App secrets (session_secret, credentials_master_key, magic_link_secret, builder_token_pepper, …):
#     fresh dev-strength values, generated into a git-ignored folder, never the local ones.
(unset VIRTUAL_ENV; cd backend && uv run --frozen python -m pathcreators.devtools.secrets --dir ../.secrets/staging-do init)
scripts/k8s-secrets.sh apply --env staging --from .secrets/staging-do      # no --strict: GitHub/Anthropic/SMTP keys don't exist

# (b) Worker: the teams DB admin URL (doadmin, TLS verify-full) and the teams DB CA (G-11, G-11b).
scripts/staging-do-worker-secret.sh

# (c) Team policies, once per cluster (G-11, G-12). Each event's certificate comes from 20-cluster's
#     apps_cluster_issuer: letsencrypt with the DNS zone (pathcreators-local-ca on the sslip.io fallback).
ISSUER=$(python3 scripts/tf_outputs.py infra/terraform/envs/staging/20-cluster apps_cluster_issuer --raw)
helm upgrade --install pathcreators-team-policies infra/helm/team-namespace -n pathcreators-system \
  --set mode=cluster --set orchestrator.serviceAccount=pathcreators-worker --set orchestrator.namespace=pathcreators-system \
  --set listeners.appsDomain=apps.$DOMAIN --set "listeners.issuers={$ISSUER}" --set listeners.issuer=$ISSUER

# (d) Mailpit: the same manifest local staging uses (only its Mailpit and NetworkPolicy parts).
helm template pathcreators-local-data infra/terraform/modules/local-data/chart -n pathcreators-system \
  --set postgres.password=unused --set redis.password=unused \
  --show-only templates/mailpit.yaml --show-only templates/networkpolicy.yaml | kubectl -n pathcreators-system apply -f -

# (e) Mock Anthropic upstream: own CA and key (git-ignored), code from infra/loadtest/mock_upstream.py.
M=.secrets/staging-do/mock; mkdir -p "$M"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 -subj "/CN=pc-staging mock CA" -keyout "$M/ca.key" -out "$M/ca.crt" 2>/dev/null
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=pc-staging-mock.pc-staging-mock.svc" -keyout "$M/tls.key" -out "$M/tls.csr" 2>/dev/null
openssl x509 -req -in "$M/tls.csr" -CA "$M/ca.crt" -CAkey "$M/ca.key" -CAcreateserial -days 365 \
  -extfile <(printf 'subjectAltName=DNS:pc-staging-mock.pc-staging-mock.svc,DNS:pc-staging-mock.pc-staging-mock.svc.cluster.local\nbasicConstraints=CA:FALSE\n') -out "$M/tls.crt" 2>/dev/null
openssl rand -hex 24 > "$M/api_key"
kubectl -n pc-staging-mock create secret generic pc-staging-mock-tls --from-file="$M/tls.crt" --from-file="$M/tls.key" --from-file="$M/api_key" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n pc-staging-mock create configmap pc-staging-mock-code --from-file=infra/loadtest/mock_upstream.py --dry-run=client -o yaml | kubectl apply -f -
kubectl -n pathcreators-system create configmap pc-staging-mock-ca --from-file=ca.crt="$M/ca.crt" --dry-run=client -o yaml | kubectl apply -f -
BACKEND_IMAGE=registry.digitalocean.com/pathcreators-staging/pathcreators-backend@$(sed -n 's/^backend=//p' .run/pc-staging-digests) \
  envsubst '$BACKEND_IMAGE' < infra/staging-do/mock-upstream.yaml | kubectl apply -f -
kubectl -n pc-staging-mock rollout status deploy/pc-staging-mock --timeout=180s
```

## 6. Platform (gateway, API, web, worker): Helm

Deploy from `main` rebased (it must carry the security batch 2 team policies). Two overlays: the
committed `values-staging-pilot.yaml`, and generated values that only Terraform and DNS know. The
generated file covers the teams DB host and `/32` for team egress, the cluster API `/32` that team
pods may never reach (G-9), the apps domain, and the local-CA issuer for team apps. It holds no secrets.

`staging-do-values.sh` and the smoke checks' `drift` and `isolation` read the Terraform outputs
straight from the live state, `$PC_TFSTATE_DIR/staging/<root>/terraform.tfstate`
(`scripts/tf_outputs.py`, read-only). A fresh checkout needs no `terraform init` for them: export
`PC_TFSTATE_DIR` as in step 0. One output by hand:
`python3 scripts/tf_outputs.py infra/terraform/envs/staging/20-cluster domain --raw`.

```sh
scripts/staging-do-values.sh configmap | kubectl apply -f -      # PATHCREATORS_* for every backend pod (the API too)
scripts/staging-do-values.sh drift-configmap | kubectl apply -f - # the platform DB/cache public IPs the drift job expects
scripts/staging-do-values.sh > .run/pc-staging-values.yaml
scripts/helm-deploy.sh --env staging --extra-values infra/helm/pathcreators/values-staging-pilot.yaml \
  --extra-values .run/pc-staging-values.yaml \
  --domain "$DOMAIN" --tag "$tag" \
  --backend-digest "$(sed -n 's/^backend=//p' .run/pc-staging-digests)" \
  --web-digest "$(sed -n 's/^web=//p' .run/pc-staging-digests)"
```

After the deploy, install the staging-only drift guard for the team egress deny list:

```sh
BACKEND_IMAGE=registry.digitalocean.com/pathcreators-staging/pathcreators-backend@$(sed -n 's/^backend=//p' .run/pc-staging-digests) \
  envsubst '$BACKEND_IMAGE' < infra/staging-do/db-ip-drift.yaml | kubectl apply -f -
kubectl -n pathcreators-system create job pc-staging-db-ip-drift-first --from=cronjob/pc-staging-db-ip-drift
```

The generated values deny team egress to every IPv4 address of the platform Postgres's and the
cache's **public** hosts, because the DB firewall's cluster rule would admit them. That list is a DNS
snapshot. The CronJob `pc-staging-db-ip-drift` re-resolves the hosts every 10 minutes and fails
when an address isn't on the list. Alert `PathCreatorsStagingDbPublicIpDrift` then fires in
Alertmanager. When it does: regenerate the values, redeploy, and re-run the smoke `drift isolation` steps.

The ConfigMap is needed because the chart sets `PATHCREATORS_GATEWAY_ANTHROPIC_API_HOSTS` on the
gateway pods only, and the API refuses to register an upstream whose host is not in it.

This runs migrations as the pre-upgrade hook Job and uses `--atomic`, so a failure rolls back.
`values-staging-pilot.yaml` sets the registry and the `pathcreators-registry` pull secret, Mailpit
SMTP, and the mock upstream (allowed host, its CA, and egress to it).

**First admin and the mock upstream** (G-6, G-25):

```sh
kubectl -n pathcreators-system exec deploy/pathcreators-api -- python -m pathcreators.domain.users grant --email <owner> --role admin
# Sign in at https://$DOMAIN; read the link in Mailpit:
kubectl -n pathcreators-system port-forward svc/pathcreators-mailpit 8025:8025   # http://127.0.0.1:8025
# The mock's key and upstream: scripts/staging_do_smoke.py upstream does both through the admin
# API (AI gateway settings → Keys, then Upstream pool), reading the key from
# .secrets/staging-do/mock/api_key.
```

## 7. Smoke checks

`scripts/staging_do_smoke.py` runs them all through the public endpoint, as the web app and Creator
would:

1. TLS and `/api/health` (healthy, database connected), and the web app.
2. A magic-link sign-in, with the link read from Mailpit.
3. Storing the mock key and registering the mock upstream.
4. An event and a team, approved, with its environment built by the orchestrator.
5. A Creator device sign-in and one Claude request through `gateway.<domain>` to the mock.
6. From a pod in the team's namespace: the platform Postgres and the cache are unreachable at their private **and** public host:port, and the teams Postgres is reachable.
7. Drift: every public address of the platform Postgres and the cache is on the deny list the worker runs with.
8. A minimal web server behind the team's `web` Service, served at `https://<team>.<event>.apps.<zone>` with a publicly trusted certificate.
9. Cleanup: the smoke event's AI access is closed, and its team withdrawn if the event hasn't started. The app can't end or delete an event early, so the smoke event is made as short as the rules allow and ends about an hour after the run; then it is **Ended** and leaves the organisers' home page (it stays under **Events**).

The smoke accounts are named **Smoke Admin**, **Smoke Organiser**, **Smoke Leader** and **Smoke
Member** through the profile API each time they sign in, so a wrong name is put right by the next
run. `drift` and `isolation` read Terraform outputs from `$PC_TFSTATE_DIR` (see step 6).

```sh
kubectl -n pathcreators-system port-forward svc/pathcreators-mailpit 18025:8025 &   # cluster-internal; never exposed
(unset VIRTUAL_ENV; cd backend && uv run --frozen python ../scripts/staging_do_smoke.py --domain staging.pathcreators.estephanbe.com all)
# on the sslip.io fallback with the local CA: add --cacert <that CA file>
```

The individual checks, by hand:

```sh
scripts/smoke-test.sh "https://$DOMAIN" --timeout 300            # after the switch to LE production
# while on LE staging or self-signed: add --cacert <that CA file>
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "https://gateway.$DOMAIN/v1/messages"   # AI gateway: TLS verifies; 401 without a token
kubectl get certificate -A; kubectl -n pathcreators-system get pods -o wide   # all on pc-staging-system nodes
kubectl -n pathcreators-system get secret pathcreators-registry  # exists
kubectl get secrets -A | grep -E 'registry|dockerconfig'         # only pathcreators-system and pc-staging-mock
kubectl -n monitoring port-forward svc/grafana 3000:80           # dashboards; alerts notify nobody yet (G-10)
```

Then sign in, create a test event, and check that sign-in mail arrives in Mailpit. Run one Claude
Code request through `https://gateway.$DOMAIN` with a builder token: the mock answers.

## Results (2026-11-30)

**Endpoints**

- Web app and API: <https://staging.pathcreators.estephanbe.com>, Let's Encrypt production (`*.staging…` and the apex).
- AI gateway: <https://gateway.staging.pathcreators.estephanbe.com>.
- Team apps: `https://<team>.<event>.apps.staging.pathcreators.estephanbe.com`, one Let's Encrypt wildcard per event.
- Load balancer: `pc-staging-gateway`, 157.245.20.90, classic `REGIONAL`, PROXY protocol on, shared by every Gateway.
- Kubernetes API: the DOKS endpoint, open to the internet but authenticated. `control_plane_allowed_cidrs` stays empty: deploys run from an operator machine whose public IP changes, and there is no fixed-IP CD runner yet, so an allowlist would lock people out. Go-live item below.
- Mailpit, Grafana, Prometheus and Alertmanager are ClusterIP only, reached with `kubectl port-forward`. The only public Service is the gateway's LoadBalancer.

The deployed image tag is `18f9123dd995` (main `31cfab4` with E14.S6, plus this branch). The drift
job's first run passed. A negative run with a wrong expected list failed with `staging.db_ip_drift`,
as it should. Prometheus has loaded `PathCreatorsStagingDbPublicIpDrift`.

**Smoke checks** (`scripts/staging_do_smoke.py --domain staging.pathcreators.estephanbe.com all`, 16 of 16 pass):

| Check | Result |
| --- | --- |
| HTTPS, `/api/health` healthy, database connected; web app on `/` | Pass |
| AI gateway host over TLS (401 without a token) | Pass |
| Magic-link sign-in, with the link read from in-cluster Mailpit | Pass |
| Mock key stored, mock upstream registered | Pass |
| Event created; team registered, member invited and joined, team approved | Pass |
| Team environment: namespace, team database, web address (then `awaiting_repo`, correct without GitHub) | Pass |
| Creator device sign-in, then a Claude request through `gateway.<domain>` to the mock (200) | Pass |
| From a team pod: platform Postgres and cache **closed** at their private and their public host:port; teams Postgres (private) open | Pass |
| Drift: every public IPv4 address of the platform Postgres and the cache is on the deny list the worker runs with (2 of 2) | Pass |
| `https://smoke-team.<event>.apps.staging.pathcreators.estephanbe.com/` serves 200 with a Let's Encrypt certificate (YE2) for `*.<event>.apps.<zone>` | Pass |

`dig` against 1.1.1.1 and 8.8.8.8 returns 157.245.20.90 for the apex and team hosts. Right after
the delegation, 8.8.8.8 had cached a negative answer for `gateway.` from before the zone existed;
that clears within the zone's 1800 s negative TTL.

**Problems found and fixed on the way**

- `10.244.0.0/16` is reserved by DigitalOcean. Staging's pod network is `10.140.0.0/16`.
- DOKS now creates network load balancers by default. The type is pinned to `REGIONAL`.
- VPC-native pods reach the VPC with pod IPs, so the platform DB and cache firewall trusts the cluster (opt-in, `pilot.tfvars`). The boundary is the team egress NetworkPolicy, with the public DB addresses on its deny list and a drift guard; the checks above test it.
- DOKS keeps its Gateway API CRDs at v1.2.1, so ListenerSets can't work. Team web addresses are one Gateway per event, merged (ADR-005 amendment).
- A null Terraform output is missing from remote state. 20-cluster reads optional outputs with `try()`.
- The live state moved out of the worktree to `$PC_TFSTATE_DIR/staging/<root>/` (`terraform init -migrate-state`, same lineage and serial, both roots "No changes" afterwards).
- A cluster-wide admission policy keeps Gateways of class `pathcreators` in `pathcreators-gateway`. Per-event Gateways can't set backend TLS or listener TLS options, and they admit only HTTPRoutes.

**Go-live items from this deploy**

1. **DNS-01 token.** Create a custom-scoped DigitalOcean token (domain read/update) in the control panel → `.secrets/digitalocean_dns_token`; re-apply 20-cluster so cert-manager uses it.
2. **Platform DB and cache boundary.** Before production, either run team workloads in a separate VPC or cluster, or use DigitalOcean's trusted-sources-by-tag once pod egress is SNAT'd to the node IP. Today only NetworkPolicy and credentials keep team pods out (threat model §6.2, §8).
3. **Kubernetes API allowlist.** Set `control_plane_allowed_cidrs` once deploys come from fixed addresses (a self-hosted runner or the operators' static IPs).
4. **Production Terraform.** It still has:
   - the reserved `10.244.0.0/16` (`envs/production/10-infra` and the chart's default `trustedProxyCIDRs`);
   - the tag-only DB firewall;
   - a registry shared with staging.

   Give production its own DigitalOcean team and registry. A DOCR credential can pull every repository in its registry.
5. **`PATHCREATORS_TEAM_CLOSE_DUMP_DIR`** is unset (G-32). The worker logs `team_close.staging_cleanup_failed` every minute.
6. **A staging Creator build** would set `CREATOR_DEFAULT_SERVER=https://staging.pathcreators.estephanbe.com`. Its gateway is then `gateway.<server>`, the only host the batch-1 check trusts, and team apps under `.apps.<server>` stay refused. No staging build exists yet.

**Leftover test data.** The smoke runs left test events ("Staging smoke …"), each with one team,
plus their `team-*` namespaces and team databases. They go with the teardown or the close policy.

**State backups** (private, outside the repo, `chmod 600`):
`$PC_TFSTATE_BACKUP/<root>-<timestamp>.tfstate`, one per apply (on this deploy, `pc-tfstate-backup/` next to the
checkouts; the live state is in `pc-tfstate/staging/<root>/`).

## 8. Teardown (reverse order; check that nothing is left behind)

Releases and namespaces go first, while the cluster still runs DigitalOcean's controllers: they delete
the load balancer and the block-storage volumes they created. Then the cluster, the databases, the
registry and the VPC.

```sh
cd "$PC_REPO"
# (0) account and cluster access, as in steps 0 and 2 (fresh kubeconfig: it expires after 8 h)
pcdoctl kubernetes cluster list                                  # only pc-staging; never ts-… (wrong account)
pcdoctl kubernetes cluster kubeconfig show pc-staging --expiry-seconds 3600 > .run/kubeconfig-pc-staging
export KUBECONFIG=$PWD/.run/kubeconfig-pc-staging

# (1) what Terraform did not create: the platform release, team policies, team namespaces (their pods and team-db)
helm -n pathcreators-system uninstall pathcreators pathcreators-team-policies --wait || true
kubectl get namespaces -l pathcreators.io/kind=team -o name | xargs -r kubectl delete --wait=true

# (2) 20-cluster: add-ons, gateway (the CCM deletes LB pc-staging-gateway), DNS records, namespaces (Mailpit, mock), pull secret
cd infra/terraform/envs/staging/20-cluster
export TF_VAR_dns01_digitalocean_token=$(cat "$PC_SECRETS/digitalocean_dns_token")   # or the staging token; destroy needs it too
terraform destroy -var-file=pilot.tfvars
kubectl get pvc -A                                               # must be empty (Prometheus' PVC goes with its namespace)
pcdoctl compute load-balancer list; pcdoctl compute volume list  # wait until both are empty
cp "$PC_TFSTATE_DIR/staging/20-cluster/terraform.tfstate" "$PC_TFSTATE_BACKUP/20-cluster-destroyed-$(date +%Y%m%dT%H%M%S).tfstate"

# (3) 10-infra: cluster and pools, 3 databases, registry (with its images), the DNS zone, VPC, project
cd ../10-infra
terraform destroy -var-file=pilot.tfvars
cp "$PC_TFSTATE_DIR/staging/10-infra/terraform.tfstate" "$PC_TFSTATE_BACKUP/10-infra-destroyed-$(date +%Y%m%dT%H%M%S).tfstate"

# (4) nothing left
pcdoctl kubernetes cluster list; pcdoctl databases list; pcdoctl compute droplet list
pcdoctl compute load-balancer list; pcdoctl compute volume list; pcdoctl vpcs list; pcdoctl registry get   # empty / 404
pcdoctl compute domain list                                                                                   # empty

# (5) the orchestrator removes the three NS records for staging.pathcreators.estephanbe.com in Cloudflare
```

If `10-infra` destroy fails on the VPC ("still has members"), something created outside Terraform is
still inside it. Find it with the list commands above. Delete it only if it is a `pc-staging` one.

## Costs (DigitalOcean list prices, USD per month, checked 2026-11-30)

Droplet and registry prices come from the DigitalOcean API (`/v2/sizes`, `/v2/registry/options`).
Managed database and load balancer prices come from DigitalOcean's pricing page.

| Resource | Size | $/month |
| --- | --- | --- |
| DOKS control plane | non-HA | 0 |
| System pool | 2 × s-2vcpu-4gb ($24) | 48 |
| Teams pool | 1 × s-4vcpu-8gb (autoscales to 3: +$48 each) | 48 |
| Postgres platform | db-s-1vcpu-2gb | 30 |
| Postgres teams | db-s-1vcpu-1gb | 15 |
| Valkey cache | db-s-1vcpu-1gb | 15 |
| Container registry | basic | 5 |
| Load balancer (from 20-cluster) | 1 node | 12 |
| Block storage (Prometheus) | 10 GiB at $0.10 | 1 |
| **Total at rest** | | **≈ $174** (≈ $270 with the teams pool at 3) |

The plan's sizing would have been about $194: the teams Postgres at db-s-1vcpu-2gb. Outbound transfer
is included up to the droplets' pooled allowance. Billing is hourly, so a 2-day trial costs about $12.

## State: local now, Spaces later

The live state is a local file **outside every checkout**: `$PC_TFSTATE_DIR/staging/<root>/terraform.tfstate`
(folder `chmod 700`, files `chmod 600`). On this deploy that is `pc-tfstate/` next to the checkouts,
migrated from the worktree on 2026-11-30 with `terraform init -migrate-state` (same lineage and serial;
both roots planned "No changes" afterwards). So the worktree and the main checkout use the same state.
`backend_override.tf` takes the path at `init` (`-backend-config="path=…"`), and 20-cluster reads
10-infra's state from `TF_VAR_infra_state_path`, which has no default.

The state holds passwords, the DB URLs and the registry credential. Keep a private backup after every
apply.

To use an existing state from another checkout, run `cp ../local-backend.tf.example backend_override.tf`
and `terraform init -backend-config="path=$PC_TFSTATE_DIR/staging/<root>/terraform.tfstate"` in each root.
Then `terraform plan -var-file=pilot.tfvars` must say "No changes".

To move it to Spaces once the bucket exists (G-2):

1. Create a private, versioned `pathcreators-tfstate` bucket with its own key.
2. Run `cp backend.hcl.example backend.hcl`.
3. In each root, run `rm backend_override.tf`, then `terraform init -migrate-state -backend-config=../backend.hcl -backend-config="key=staging/<root>/terraform.tfstate"`. Then move `$PC_TFSTATE_DIR/staging/<root>/` to the backup folder.
4. Drop `infra_state_backend = "local"` from `20-cluster/pilot.tfvars`.

## Fallback without a domain (sslip.io)

Without a delegated zone, `dns_zone = null` in 10-infra and `tls_mode = "letsencrypt-http01"` in
20-cluster serve the platform on `<lb-ip-dashed>.sslip.io`. This is how staging first ran. It needs
two applies:

1. The first creates the load balancer on a placeholder hostname with the local CA. A *check* names the IP.
2. Put that IP in a git-ignored `gateway.auto.tfvars` (`gateway_lb_ip = "…"`) and apply again.

HTTP-01 can't issue wildcards, so team apps get local-CA certificates. sslip.io is not on the Public
Suffix List: every sslip.io user shares one Let's Encrypt rate-limit bucket. If issuance fails, use
`tls_mode = "self-signed"`.

## Plan and apply logs (git-ignored)

- `infra/terraform/envs/staging/10-infra/.plans/10-infra.tfplan`, the saved plan to apply.
- `10-infra.plan.txt`, the output of `terraform show`.
- `10-infra.plan.json`, the output of `terraform show -json`.
- `10-infra.plan.log`, the output of the plan run.
- `infra/terraform/envs/staging/20-cluster/.plans/20-cluster.plan.log`: the expected "Unable to find remote state".

A saved plan only applies to an unchanged state. If anything was applied since, plan again.
