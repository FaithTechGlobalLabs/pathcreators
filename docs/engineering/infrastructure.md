# Infrastructure (Terraform)

Everything staging and production need is defined in `infra/terraform/`. One `terraform apply` per stage builds an environment from nothing.

```
infra/terraform/
├── modules/
│   ├── do-network/           DO project + VPC
│   ├── do-kubernetes/        DOKS: "system" pool (fixed, tagged) + "teams" pool (autoscaling, tainted), control plane firewall
│   ├── do-registry/          DOCR (one per account; production reuses staging's)
│   ├── do-databases/         Managed Postgres ×2 (platform, teams) + Managed Valkey; platform DB + cache trust the system-pool tag (+ the cluster, opt-in)
│   ├── do-dns/               the environment's DNS zone
│   ├── cluster-addons/       Envoy Gateway + the shared Gateway (ADR-012), cert-manager + ClusterIssuer, metrics-server,
│   │                         monitoring: kube-prometheus-stack + blackbox exporter (observability.md)   (DO and k3d)
│   ├── do-platform-cluster/  add-ons + namespace + pathcreators-infra Secret + DNS records for the gateway LB
│   └── local-data/           in-cluster Postgres + Redis + Mailpit, stand-ins for the managed DBs and email (k3d only)
└── envs/
    ├── local/                k3d stand-in: cluster-addons + local-data + namespace + Secret  (applied)
    ├── staging/10-infra      DO resources                     (validated, never applied by agents)
    ├── staging/20-cluster    inside the DOKS cluster          (validated, never applied by agents)
    └── production/…          same as staging, larger
```

There are two stages because the Kubernetes and Helm providers can only be configured once the cluster exists. `20-cluster` reads `10-infra`'s outputs through `terraform_remote_state` and fetches short-lived cluster credentials at apply time.

**What the state holds.** Remote state is not secret-free. `10-infra` stores the database and cache passwords. `20-cluster` stores the DNS-01 token, the `pathcreators-infra` Secret values and the cluster's short-lived API token (data sources are saved in state too). So:

- each state bucket must be **private** (the Spaces default; never enable a CDN or public listing);
- each bucket must have **versioning** on;
- each bucket must be reachable only with its own Spaces key. DigitalOcean encrypts Spaces at rest.

Staging and production use **separate buckets** (`pathcreators-tfstate`, `pathcreators-tfstate-production`) with separate keys, so a staging operator cannot read production secrets. Inside a bucket every root has its own key (`<env>/10-infra/terraform.tfstate`, `<env>/20-cluster/terraform.tfstate`).

**local-staging and DigitalOcean use the same `cluster-addons` module**, with the same chart versions and values. Only a few settings differ:

- the ClusterIssuer: a local CA on k3d, Let's Encrypt DNS-01 on DO;
- the PROXY protocol: on at the DO load balancer, off on k3d;
- the source range allowed to reach Envoy: the VPC on DO, private ranges on k3d;
- monitoring: on DO Prometheus keeps 15 days on a 10 Gi volume and alerts go to email/Slack; on k3d it keeps 12 hours in memory, alerts go to the in-cluster ops stub, and the uptime probes skip verifying the local CA ([observability.md](./observability.md)). So `just local-staging-up` really applies everything "terraform apply builds staging" means, except the paid DigitalOcean resources.

## How it is checked

`just ci-infra` (CI job *Infrastructure*) runs `scripts/ci/terraform-check.sh`, which does the following:

- runs `terraform fmt -check`;
- runs `terraform init -backend=false` and `terraform validate` on every root and module;
- runs `terraform test` with mocked providers. This covers:
  - node pool labels, taints, the system-pool tag and autoscale bounds;
  - the control plane firewall;
  - two distinct Postgres clusters;
  - platform DB and cache firewalls that trust the system-pool tag, and the whole cluster only when opted in;
  - the registry being optional and the output shapes;
  - the `pathcreators-infra` URLs;
  - DNS records that use the load balancer's IP from the DigitalOcean API;
- runs `tflint` with the recommended terraform ruleset.

`envs/local` is applied for real by `scripts/local-staging.sh up`. Its state is a Secret in the k3d cluster's `kube-system` namespace (`kubernetes` backend), so the state lives and dies with the cluster.

Agents never run `plan` or `apply` against DigitalOcean (ADR-011).

## Go live: build staging on DigitalOcean

Before the Spaces bucket and FaithTech's delegation exist, staging runs on the owner-delegated zone
`staging.pathcreators.estephanbe.com` with local state: [staging-on-digitalocean.md](./staging-on-digitalocean.md). The steps below are
the target setup.

Needs: a DigitalOcean account with billing, owned by FaithTech. Someone with access to FaithTech's `faithtech.com` DNS must add one delegation.

1. **Tokens and keys** (control panel → API). Save each one as a file in `.secrets/`:

   | File | What | Scope |
   | --- | --- | --- |
   | `.secrets/digitalocean_token` | API token for Terraform and CI | full access to the project |
   | `.secrets/digitalocean_dns_token` | API token for cert-manager DNS-01 | custom scopes: `domain:read`, `domain:update` |
   | `.secrets/do_spaces_access_key_id`, `.secrets/do_spaces_secret_access_key` | Spaces key for the Terraform state | the state bucket |

2. **State bucket.** Create the **private** Spaces bucket `pathcreators-tfstate` in fra1, turn on versioning, and give it its own Spaces key. Production gets its own bucket, `pathcreators-tfstate-production`, with its own key. Then run `cp infra/terraform/envs/staging/backend.hcl.example infra/terraform/envs/staging/backend.hcl`. The copy is git-ignored.

3. **Stage 1 (DO resources):**

   ```sh
   export DIGITALOCEAN_TOKEN=$(cat .secrets/digitalocean_token)
   export AWS_ACCESS_KEY_ID=$(cat .secrets/do_spaces_access_key_id)
   export AWS_SECRET_ACCESS_KEY=$(cat .secrets/do_spaces_secret_access_key)
   cd infra/terraform/envs/staging/10-infra
   terraform init -backend-config=../backend.hcl -backend-config="key=staging/10-infra/terraform.tfstate"
   terraform apply
   # optional: lock the Kubernetes API to fixed addresses (operators, self-hosted CD runner)
   # terraform apply -var 'control_plane_allowed_cidrs=["203.0.113.0/24"]'
   ```

   GitHub-hosted runners have no fixed IPs. Before enabling `control_plane_allowed_cidrs`, move the deploy job to a self-hosted runner or to larger runners with static IPs. Otherwise CD can no longer reach the API.

   If the registry name `pathcreators` is taken (names are global), add `-var registry_name=<other>`. Use the same name in `DO_REGISTRY` and `values-*.yaml`.

4. **Delegate DNS.** FaithTech's DNS admin adds NS records for `staging.pathcreators.faithtech.com` pointing to `ns1.digitalocean.com`, `ns2.digitalocean.com` and `ns3.digitalocean.com`. Check with `dig NS staging.pathcreators.faithtech.com +short`.

5. **Stage 2 (inside the cluster):**

   ```sh
   export TF_VAR_dns01_digitalocean_token=$(cat .secrets/digitalocean_dns_token)
   # production only: lets 20-cluster refuse the full-access token for DNS-01 (compared by hash)
   export TF_VAR_digitalocean_token_sha256=$(printf %s "$DIGITALOCEAN_TOKEN" | shasum -a 256 | cut -d' ' -f1)
   cd ../20-cluster
   terraform init -backend-config=../backend.hcl -backend-config="key=staging/20-cluster/terraform.tfstate"
   terraform apply -var acme_email=<ops mailbox> \
     -var acme_server=https://acme-staging-v02.api.letsencrypt.org/directory
   ```

   The first apply waits about 4 minutes (`load_balancer_wait`) for DigitalOcean to create the gateway's load balancer, then reads its IP from the DigitalOcean API for the DNS records. If it still fails with "load balancer not found" or "no IPv4 address yet", wait a minute and run `terraform apply` again.

   Once a staging certificate has been issued (`kubectl get certificate -A`), run `terraform apply` again without `acme_server` to switch to Let's Encrypt production.

6. **CD.** Set up GitHub as described in [ci-cd.md](./ci-cd.md#go-live) and push to `main`.

**Production** follows the same steps with `production` in every path and key, and the production bucket in `envs/production/backend.hcl`, after staging, because production reuses staging's registry. The zone is `pathcreators.faithtech.com`, so the delegation is `pathcreators.faithtech.com NS ns1-3.digitalocean.com`.

## Costs

None are incurred until someone runs step 3. As configured, staging is:

- 3 small droplets;
- 2 single-node Postgres clusters (`db-s-1vcpu-2gb`);
- 1 Valkey node;
- 1 load balancer;
- DOCR basic.

Check the DigitalOcean pricing page before applying.

## Network isolation (DigitalOcean)

| Layer | Control |
| --- | --- |
| Kubernetes API | `control_plane_allowed_cidrs` (off while CD uses GitHub-hosted runners) |
| Into the cluster | DO load balancer → Envoy only. A NetworkPolicy admits only the VPC range to the Envoy pods, which also blocks the node ports DOKS opens to the internet |
| Into the app | NetworkPolicy: only the Envoy pods reach web, api and gateway |
| Out of the app | NetworkPolicy: DNS, its own namespace, the managed databases in the VPC, the internet on 443/465/587 |
| Platform DB and cache | DB firewall trusts droplets tagged `<cluster>-system` (system pool). On a VPC-native cluster pods reach the VPC with pod IPs, which that rule never matches, so staging also trusts the cluster (`platform_db_trust_cluster`); team pods are then kept out by the team egress NetworkPolicy and by never holding the credentials ([staging-on-digitalocean.md](./staging-on-digitalocean.md)) |
| Teams DB | DB firewall trusts the cluster |

Team namespaces (E07) must also pin team pods to the teams pool and deny egress to the VPC except the teams DB. That is the team-namespace chart's job.
