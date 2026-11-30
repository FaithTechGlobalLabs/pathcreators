# ADR-005: Team namespace, deploy identity, per-event TLS and per-team database

- **Status:** Accepted (orchestrator decision under ADR-011, 2026-11-29). Proven on the local k3d stand-in; DigitalOcean specifics are listed under Go-live.
- **Date:** 2026-11-29
- **Deciders:** Orchestrator (ADR-011 autonomy), on the evidence of spike E02.S3.T2
- **Story / task:** E02.S3.T2
- **Requirements:** A-5, D-04, D-07, D-08, HOST-01 to HOST-04, DATA-01 to DATA-03, GIT-07, GIT-08, PROV-01, NFR-07
- **Related:** ADR-004 (repo and Actions secrets), ADR-012 (Envoy Gateway, Gateway API), [infrastructure.md](../engineering/infrastructure.md), [environments.md](../engineering/environments.md)

## Context and problem

Each approved team gets its own namespace on the shared DOKS cluster and its own database on the shared teams Postgres server. A push to the team repo's default branch deploys the app through GitHub Actions to a public URL with valid TLS (D-07, D-08, HOST-*, DATA-*, GIT-07). Teams control their repo, workflow and manifests, so every rule that matters must be enforced by the cluster.

A-5 asks whether one cluster and one database server can host the D-04 event size (50 teams × 6) within a per-team cap, and what it costs.

The spike built all of it on a k3d cluster, `pc-e02s3`, created by the platform's own `scripts/local-staging.sh` and `infra/terraform/envs/local`. That gives the same Envoy Gateway, cert-manager and node pools as staging. Two teams (`lumen`, `orbit`) in event `bn1` were taken from provisioning to a live page, then the checks in `spikes/E02.S3/cluster/verify.sh` ran (output in `evidence/05-verify.txt`). The scripts only ever act on `pc-e02s3`: they ignore inherited `PC_STAGING_*` settings and refuse a kubeconfig for any other cluster.

## Decision drivers

- Isolation between teams, and between teams and the platform (HOST-03, DATA-01).
- Teams hold no cluster credentials. Only the pipeline deploys, and only into its namespace (HOST-04).
- Sizes are configuration (NFR-07), and the cost must be known before go-live (A-5).
- The same objects work on k3d and DOKS.
- Hostnames: the plan's `<team>.<event>.apps.<zone>` (implementation-plan §7).

## Considered options

For the team URL and its certificate:

1. **Per-event wildcard certificate in a ListenerSet owned by the orchestrator** (Gateway API `ListenerSet`, which Envoy Gateway v1.9 supports). Chosen first; replaced on 2026-11-30 by option 4 with merging (see "Amendment").
2. Add per-event certificates or listeners to the shared Gateway. Rejected: that Gateway belongs to a Terraform-managed Helm release, so every event would fight the next `terraform apply`.
3. Flat hostnames `<team>-<event>.apps.<zone>` under the existing `*.apps.<zone>` certificate. Workable and simpler, but it changes the plan's URL scheme. This is the fallback if ListenerSet support regresses.
4. One Gateway per event. Rejected at first: each Gateway gets its own Envoy fleet and load balancer unless merging is turned on platform-wide. **Chosen on 2026-11-30, with merging turned on** (see "Amendment").

For who owns the route: the team, through its deploy identity, or **the platform**. The platform owns it (see below).

For database size limits: Postgres and DO Managed Postgres have no per-database quota. Options were tablespace quotas (not available on managed Postgres), revoking privileges (owners can re-grant themselves), or **a size job with a read-only switch and a hard stop**. The size job was chosen.

## Decision outcome

**Chosen option:** One namespace per team, built from one template (`spikes/E02.S3/cluster/team/namespace.yaml`, to become the E07 team-namespace chart). Option 1 for TLS. A platform-owned HTTPRoute. A role and a database per team on the teams server, owned by the platform, with a size job.

### Names

Slugs alone collide: event `bn1` + team `x-lumen` and event `bn1-x` + team `lumen` both give `bn1-x-lumen`. Every name therefore ends in a key derived from the pair (`cluster/names.sh`, tested in `tests/test_names.py`):

- namespace `team-<event>-<team>-<key>`;
- role and database `t_<event>_<team>_<key>`;
- repo `<event>-<team>-<key>`.

In E07 the key is the team's immutable id from the platform DB (`team-<event-id>-<team-id>`); the slugs stay for people. The database name is recorded on the namespace as the annotation `pathcreators.io/db`, which only the platform can write. The size job reads it from there, never from the team's Secret.

### Namespace

| Object | Setting |
| --- | --- |
| Labels | `pathcreators.io/kind=team`, `pathcreators.io/event`, `pathcreators.io/team`, `pathcreators.io/team-routes=allowed`, Pod Security `enforce: restricted` |
| ResourceQuota | requests 500m CPU / 512Mi, limits 2 CPU / 1Gi, 4 pods, 2 Services, **0 LoadBalancers, 0 NodePorts, 0 PVCs**, 10 ConfigMaps, 6 Secrets, 2 Deployments |
| LimitRange (per container) | default request 50m / 128Mi, default limit 500m / 256Mi, max 1 CPU / 512Mi |
| NetworkPolicies | `default-deny` (ingress and egress); in from the Envoy proxy pods only; within the namespace; DNS to kube-dns; out to the teams DB on its port only; out to the public internet on 80/443 except private, CGNAT and link-local ranges (so no other team, no platform service, no metadata endpoint, no Kubernetes API) |
| Admission | ValidatingAdmissionPolicy `pathcreators-team-placement`: Pods and workload objects in team namespaces must select `pathcreators.io/pool=teams`. This pins team apps to the tainted teams pool, which infrastructure.md requires. ValidatingAdmissionPolicy `pathcreators-team-services`: no Service of type `ExternalName` and no `spec.externalIPs` (see below). Pod Security `restricted` refuses privileged, root and host-access pods |
| API tokens | The namespace's `default` and `deploy` ServiceAccounts have `automountServiceAccountToken: false`, so pods carry no Kubernetes API token |
| Egress denied | Other namespaces, the Kubernetes API (Service and node addresses), the nodes (kubelet), the VPC and private ranges, CGNAT, and link-local including cloud metadata `169.254.169.254`. Only DNS, the teams DB, and the public internet on 80/443 are allowed. On DigitalOcean the cluster API endpoint's public address is added as a `/32` to the `except` list (Go-live) |

### Deploy identity

- ServiceAccount `deploy` with Role `deploy`. It may change Deployments (and scale them), Services and ConfigMaps, delete Pods, and read ReplicaSets, Pod logs and Events.
- It may **not** read Secrets through the API, exec into pods, create Roles or RoleBindings, escalate, bind, impersonate, request tokens, or change routes, quotas, LimitRanges or NetworkPolicies. It sees no other namespace.
- **RBAC is the boundary, and the boundary is the namespace.** The credential is scoped to the team's own namespace only. Two consequences are accepted, and the spike shows them:
  - A Deployment the identity creates can mount any Secret of its own namespace. "Cannot read Secrets" stops API reads, not that. The only Secret there is the team's own `team-db`, which the app gets anyway.
  - Anyone with push access to the repo can change the workflow to print `PC_KUBECONFIG` and use it outside GitHub. The holder can do exactly what the workflow can: deploy into that one namespace, within its quota and policies, until the token expires.
- Its token is a bound, expiring TokenRequest: 72 h, covering the event window. The orchestrator re-issues it for longer events.
- The token goes into a kubeconfig, stored as the repo's Actions secret `PC_KUBECONFIG` (ADR-004). No team member ever holds it outside GitHub's secret store.
- The workflow is `sample-app/.github/workflows/deploy.yml`. It runs the repo's own `deploy/deploy.sh`: build, push, `kubectl apply` with only that kubeconfig, wait for the rollout. The local stand-in `cluster/run-workflow.sh` runs the same script with the secrets the fake GitHub hands a run.
- **Images are deployed by digest** (`…/teams/<team>/web@sha256:…`). A tag can be overwritten by anyone with push rights; a digest cannot.

### Registry (decision)

Each team gets its own registry repository (or namespace), and the push credential in its repo (`PC_REGISTRY_TOKEN`) is scoped to that team's repository only. E07 implements it.

DOCR, as last known, has no per-repository credentials: a DigitalOcean registry token reaches every repository in the registry (*confirm at go-live*). If that is still true, E07 uses one of these instead and records which:

- **GHCR per team repo** (`ghcr.io/<org>/<repo>`), pushed with the workflow's own `GITHUB_TOKEN` (`packages: write`). That token is scoped to the one repository by GitHub, and no registry credential is stored at all. The cluster pulls with a read-only pull secret in each team namespace. Private package storage and transfer on GitHub Free are limited, so count them (*confirm at go-live*).
- **A per-team in-cluster build.** The workflow hands the source to a build Job in the team's namespace, and only the platform holds the DOCR push token.

The spike's local registry has no credentials. The spike shows digest pinning and the per-team repository path (`teams/<team>/web`), not credential scoping.

### URL and TLS

- A wildcard certificate covers **one** DNS label. The platform's `*.apps.<zone>` certificate therefore cannot serve `lumen.bn1.apps.<zone>`.
- For each event the orchestrator creates:
  - a cert-manager `Certificate` for `*.<event>.apps.<zone>`;
  - a `ListenerSet` `apps-<event>` in `pathcreators-gateway`, attached to the shared Gateway. Its HTTPS listener accepts routes only from namespaces labelled `pathcreators.io/team-routes=allowed` **and** `pathcreators.io/event=<event>`, so one event's teams cannot attach to another event's hostnames.
- The shared Gateway needs a one-time opt-in, `spec.allowedListeners.namespaces.from: Same`, so only the platform's own namespace can add listeners. The spike applied it with `kubectl`; the platform-gateway chart should carry it (see Go-live).
- The team's HTTPRoute `web` is created by the **orchestrator** with the fixed hostname `<team>.<event>.apps.<zone>`, pointing at Service `web:80`. The deploy identity cannot create routes, so a team can never claim another team's or the platform's hostname (verified: `forbidden`).
- Envoy Gateway v1.9.4 accepted and programmed the ListenerSet. `curl --cacert <local CA>` validates `lumen.bn1.apps.e02s3.pathcreators.localtest.me`. A route from an unlabelled namespace gets `Accepted=False / NotAllowedByListeners`. Plain HTTP redirects to HTTPS.

### Services cannot lead out of the namespace

The team owns Service `web`, the backend of its platform-owned route. Two Service features would let a team reach past its namespace:

- **`type: ExternalName`.** The shared Envoy, which may connect to every namespace, would proxy the team's public URL to any DNS name the team picks, such as another team's internal Service or a platform service.
- **`spec.externalIPs`.** A Service can capture traffic for arbitrary addresses cluster-wide (CVE-2020-8554).

ValidatingAdmissionPolicy `pathcreators-team-services` refuses both in team namespaces. It applies even to cluster-admin, so it is admission, not RBAC. `verify.sh` also probes whether Envoy Gateway follows an ExternalName backend, from a namespace outside the policy. **Envoy Gateway v1.9.4 does not:** the route gets `ResolvedRefs=False`, reason `UnsupportedValue`, and nothing is served. The policy stays anyway: it costs nothing, covers `externalIPs`, which the gateway doesn't involve, and stays correct if a later Envoy Gateway or another controller changes this behaviour.

### Per-team database

- One Postgres role and one database per team on the teams server (`cluster/team/provision-db.sql`, idempotent, password via stdin):
  - the role is a plain login role with `CONNECTION LIMIT`: 5 in the spike, **3 recommended at 50 teams** so that 150 fits the server's connection budget;
  - role settings `statement_timeout = 30s` and `idle_in_transaction_session_timeout = 60s`;
  - **the platform admin owns the database**. The team role gets `CONNECT` and `TEMPORARY` on it, and `USAGE` and `CREATE` on schema `public`, so it owns only the objects it creates. It cannot `ALTER DATABASE`, for example to lift the read-only setting;
  - `CONNECT` is revoked from `PUBLIC`.
- Once per server, `CONNECT` on the maintenance databases is revoked from `PUBLIC`. On DigitalOcean that includes `defaultdb`.
- **TLS with full verification.** The server accepts only TLS over the network (`hostssl`, with plain `host` rejected), like DO Managed Postgres. `database_url` carries `sslmode=verify-full&sslrootcert=/etc/team-db/ca.crt`, and the CA is delivered in the same Secret as `ca.crt`; the template mounts it. Locally the CA is the cluster's local CA, which signs the server certificate (cert-manager). The template's connection code passes the verifying context explicitly. A driver left on its default may "prefer" TLS without checking the certificate: pg8000 does that with no context, and so does libpq with `sslmode=prefer`. On DigitalOcean the orchestrator fetches the managed cluster's CA (`GET /v2/databases/{id}/ca`) and writes it into each `team-db`.
- Credentials reach the app as the namespace Secret `team-db` (`database_url`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSSLMODE`, `PGSSLROOTCERT`, `ca.crt`), through `secretKeyRef` and a volume.
- **Size limit (DATA-03)**, `cluster/db-size-check.sh`, run every few minutes by the orchestrator:

  | Size | Action |
  | --- | --- |
  | 80 % of the limit | flag "near the limit" on the console |
  | 100 % | `ALTER DATABASE … SET default_transaction_read_only = on`, then end open sessions. Writes fail with "cannot execute INSERT in a read-only transaction"; reads keep working |
  | 120 % | the role's connection limit drops to 0 |
  | back under 80 % (data deleted, or the limit raised) | unlocked |

  The 120 % stop exists because a team can still switch read-only off in its own session (`SET default_transaction_read_only = off`). Not owning the database stops `ALTER DATABASE`, not that. The spike demonstrates the bypass on purpose.

  **Recovery** without raising the limit, `cluster/db-maintenance.sh`, which E07 turns into console actions:

  1. `cleanup`: opens a window of 30 minutes by default. The database is unlocked and the size job leaves it alone, so the team can delete data.
  2. `compact`: the platform runs `VACUUM FULL` as the team role. Deleted rows don't shrink a database on their own. The admin may act as the role because it created it, so this also works on DigitalOcean, where `doadmin` is not a superuser (*confirm at go-live*).
  3. `end`: closes the window and runs the size check, which unlocks the database once it is under 80 %.

  The other way out is raising the limit (the namespace annotation `pathcreators.io/db-limit-mb`).

### Verified on the stand-in

From `evidence/05-verify.txt`, 71 passed and 0 failed. Highlights:

| Area | Checks |
| --- | --- |
| RBAC | The deploy identity reads and patches its own Deployment. It is `forbidden` to list pods in the other team, create there, read the platform namespace, list namespaces, read Secrets through the API, exec, delete the quota or a NetworkPolicy, create a Role or RoleBinding, or create an HTTPRoute claiming the other team's hostname. `can-i` says no to escalate, bind, impersonate and token requests. As documented, it can create a Deployment mounting its own namespace's Secret. No pod carries an API token |
| Services | ExternalName and externalIPs Services are refused for the deploy identity and for cluster-admin, including turning `web` into an ExternalName. Envoy Gateway itself refuses an ExternalName backend (`UnsupportedValue`) |
| Quota | LoadBalancer and NodePort Services refused; a 2Gi container refused (max 512Mi); a 3rd Deployment refused; scaling to 8 stops at 4 pods; an off-pool workload refused by the admission policy; a privileged pod refused by Pod Security |
| Network | A cannot reach B's Service or pod, or B A's; A cannot reach the platform Postgres or Redis, the Kubernetes API Service, the API server on the node, the kubelet, or `169.254.169.254`; A reaches the teams DB; a pod outside team namespaces cannot reach the teams DB. Controls: B reaches its own Service, and without team policies the node's API server and kubelet answer |
| Database | A connects with its injected Secret over TLS (`pg_stat_ssl` says so); plain-text connections are refused; connecting by IP fails the hostname check; A's credentials are refused on B's database and on `postgres`; a 6th connection is refused; the admin owns the database; read-only at the limit, reads still work, the team cannot `ALTER DATABASE` the lock away; stopped at 120 %; recovered by cleanup window, delete and compaction under the same limit |
| TLS | Both pages served over verified TLS, each reading its own DB, the visit counter persists; certificate `*.bn1.apps.<zone>` from the local CA; HTTP redirects to HTTPS; a route from an unlabelled namespace is refused |

### Cost per team (ESTIMATE)

`spikes/E02.S3/cost/estimate.py`, from DigitalOcean's **last known list prices (2025), confirm at go-live**. These are not quotes. The node count packs team pods by their requests, with 15 % headroom.

| Scenario (D-04 medium) | Teams pool | Teams DB | Per month | **Per team / month** | Per team / event week* |
| --- | --- | --- | --- | --- | --- |
| Typical: 1 pod per team plus a rollout surge | 3 × s-4vcpu-8gb ($144) | db-s-4vcpu-8gb ($120, about 197 connections) | $284 (incl. DOCR Professional $20) | **about $5.70** | about $1.40 |
| Ceiling: every team uses its full quota | 8 × s-4vcpu-8gb or 4 × s-8vcpu-16gb ($384) | same | $524 | **about $10.50** | about $2.60 |
| Two overlapping events, typical (100 teams) | 6 × s-4vcpu-8gb ($288) | same | $428 | **about $4.30** | about $1.10 |

\*If the teams pool and the teams DB exist only for the event week (created before, removed after a backup). The shared platform (system pool, platform DB, Valkey, load balancer) is about $105 a month, about $2.10 per team at 50 teams. Not included: GitHub Actions minutes beyond the free quota (ADR-004: budgeted, about $20 per event, last known list price, confirm at go-live), and bandwidth (droplet transfer allowances cover it).

**A-5 answer:** yes. One cluster with an autoscaling teams pool of 3 to 8 × s-4vcpu-8gb, and one db-s-4vcpu-8gb teams Postgres with a per-team connection limit of 3, host 50 teams within the per-team quota above. The current staging values (teams pool 1 to 3 × s-4vcpu-8gb) are enough for the pilot (≤ 10 teams).

### Consequences

**Good:**

- Each rule is enforced by the cluster and shown by a failing request: quota, placement, Service types, Pod Security, NetworkPolicy, RBAC, DB privileges and TLS.
- Credentials reach the team only as secrets and only for its own namespace and database. What a team member can extract from them (see Deploy identity) never reaches another team or the platform.
- Per-event ListenerSets keep the Terraform-owned Gateway untouched and isolate events from each other.
- The namespace template, SQL and size job are parameterised, so sizes are configuration (NFR-07).

**Bad:**

- **Registry credentials.** Scoping the push credential to one team needs GHCR or an in-cluster build if DOCR still can't scope tokens (see Registry). Either is work for E07.
- **The Kubernetes API must be reachable from GitHub-hosted runners**, which have no fixed IPs, so `control_plane_allowed_cidrs` stays off (infrastructure.md). The deploy token is narrow and expires, but the API endpoint is public. Self-hosted runners in the cluster would fix this, and also solve the Actions minutes issue (ADR-004).
- Size limits are enforced by a job, not by Postgres. A team can overshoot between runs, and can bypass read-only in its own session until the 120 % stop.
- Each event needs DNS for `*.<event>.apps.<zone>` (see Go-live) and one Let's Encrypt certificate.
- ListenerSet is new in Gateway API, and Envoy Gateway's support should be re-checked on upgrades. Fallback: option 3.
- NetworkPolicy is enforced by kube-router on k3s and by Cilium on DOKS. The policies are standard, but blocked connections show as "refused" on k3s and may time out on DOKS.

## Go-live

1. **Terraform** (already in `envs/staging|production/10-infra`): the teams Managed Postgres cluster and the teams node pool. Set the teams pool autoscaling to 3 to 8 × s-4vcpu-8gb for a medium event (currently 1 to 3 on staging), and size the teams DB at `db-s-4vcpu-8gb` for 50 teams (or `db-s-2vcpu-4gb` with connection limit 1 to 2 for the pilot).
2. **platform-gateway chart** (`infra/terraform/modules/cluster-addons/charts/platform-gateway`): add `allowedListeners: {namespaces: {from: Same}}` to the shared Gateway. The spike patched it with kubectl because the chart is outside its write scope.
3. **DNS** for each event: an `A` record `*.<event>.apps.<zone>` pointing to the gateway load balancer's IP, created by the orchestrator through the DigitalOcean DNS API. Don't rely on the `*.apps.<zone>` record. The DNS-01 challenge record `_acme-challenge.<event>.apps.<zone>` makes `<event>.apps.<zone>` exist, and while it does the wildcard stops matching that event's hostnames (*confirm at go-live*). The token needs scopes `domain:read` and `domain:update` (the same scopes as `.secrets/digitalocean_dns_token`, used by cert-manager).
4. **Let's Encrypt:** one wildcard certificate per event plus renewals, against the per-registered-domain limit of 50 certificates per week. That limit is shared with everything else under `faithtech.com` (*confirm at go-live*).
5. **Teams DB on DigitalOcean:**
   - the orchestrator connects as `doadmin` (private host, port **25060**, `sslmode=verify-full` with the cluster's CA);
   - it fetches the CA (`GET /v2/databases/{id}/ca`) into each `team-db` as `ca.crt`; `database_url` uses that host, port and `sslmode=verify-full`;
   - `doadmin` owns each team database and grants the team role `CONNECT`, `TEMPORARY` and `USAGE, CREATE` on `public`;
   - each team namespace's `allow-teams-db` policy becomes an `ipBlock` with the DB's private address and port 25060;
   - revoke `CONNECT` on `defaultdb` from `PUBLIC`.

   Check that `doadmin` may run `ALTER ROLE … CONNECTION LIMIT`, and `GRANT <team role> TO doadmin` for compaction (it has CREATEROLE; *confirm at go-live*).
6. **Orchestrator secrets** (names for the manifest, values never in git): the teams DB admin URL, `teams_database_admin_url`, from Terraform outputs into `pathcreators-infra`. If the per-team registry path ends up as the in-cluster build, add the platform's DOCR push token as `docr_push_token`. GHCR needs no stored push credential. These are new names for `config/secrets.manifest.yaml` (E07 owns that change).
7. **Egress:** add the cluster API endpoint's public address (`/32`, a Terraform output of `do-kubernetes`) to each team namespace's internet `except` list.
8. **Runners:** GitHub-hosted with a minutes budget for now (ADR-004). Self-hosted runners in the cluster stay an option at go-live; they would also allow `control_plane_allowed_cidrs`.

## Links

- Spike: [`spikes/E02.S3/`](../../spikes/E02.S3/README.md):
  - `cluster/spike.sh` (one command), `cluster/vm.sh` (the same in a VM on hosts whose inotify limit is used up);
  - `cluster/team/namespace.yaml`, `cluster/team/provision-db.sql`;
  - `cluster/names.sh`, `cluster/provision-event.sh`, `cluster/provision-team.sh`, `cluster/run-workflow.sh`, `cluster/db-size-check.sh`, `cluster/db-maintenance.sh`, `cluster/verify.sh`;
  - `cost/estimate.py`, `evidence/`.
- Gateway API ListenerSet (GEP-1713); Envoy Gateway v1.9; Kubernetes ValidatingAdmissionPolicy and Pod Security Admission; PostgreSQL `CONNECTION LIMIT` and `default_transaction_read_only`
- ADR-004 (repo, Actions secrets, limits), ADR-012 (shared Gateway)

## Amendment (2026-11-30): one Gateway per event, merged

The first real DigitalOcean staging showed that ListenerSets can't work on DOKS. DOKS installs the Gateway API CRDs itself, at v1.2.1, labelled `doks.digitalocean.com/managed=true`. The v1.2.1 Gateway schema has no `spec.allowedListeners`, so the field is pruned, and Envoy Gateway refuses every event's ListenerSet (`NotAllowed`). Upgrading the CRDs by hand worked for about five minutes, until DOKS put v1.2.1 back; every ListenerSet, including the ones already accepted, was then refused again.

So option 4 replaces option 1, with merging turned on:

- The platform-gateway chart's EnvoyProxy sets `mergeGateways: true`. Every Gateway of the `pathcreators` GatewayClass runs on the one Envoy fleet behind the one load balancer.
- Per event, the orchestrator creates a `Gateway` `apps-<event id>` in `pathcreators-gateway` (instead of the ListenerSet), next to the same wildcard `Certificate`. It has one HTTPS listener for `*.<event>.apps.<zone>`, admitting routes only from that event's team namespaces. Team routes attach to it.
- The ClientTrafficPolicy selects Gateways by the label `pathcreators.io/edge=shared` (the shared Gateway and every event's), so the PROXY protocol and TLS 1.2+ apply to the shared port-443 listener.
- The listeners admission policy now admits only Gateways of that class, named after their event, with exactly one HTTPS listener on 443 for the event's wildcard, its own certificate, no addresses or infrastructure, and the edge label. The orchestrator's Role covers `gateways` instead of `listenersets`.
- Only Gateway API v1 objects are used, which DOKS's managed v1.2.1 CRDs serve. Local staging (k3d) runs the same mode.

