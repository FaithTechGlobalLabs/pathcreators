# Team app deploys (E07.S4)

Every push to `main` in a team repository deploys the app to `https://<team>.<event>.apps.<zone>`
with a valid certificate, and the team page shows each deploy (GIT-07, GIT-08, HOST-02,
ADR-005, ADR-014).

## The pieces

| Piece | Where | What it does |
| --- | --- | --- |
| Web address | `orchestrator/reconcilers/web_address.py`, `deployments/routes.py` | The `web_address` part (after `namespace`). It claims the team's hostname (`team_environments.app_host`, unique per event: a numbered team label on a collision), sets up the event's wildcard `Certificate` and its own `Gateway` (merged onto the shared Envoy) in the shared Gateway's namespace (once per event) and the team's HTTPRoute `web`, waits until the Gateway serves it, then records `app_url` |
| Deploy workflow | `templates/team-repo/.github/workflows/deploy.yml` | Report start, secret scan (gitleaks, the pushed commits, gitleaks' own rules), build, push, deploy by digest with the namespace's deploy kubeconfig, report the end |
| Status callback | `api/deployments.py` `POST /api/deployments/report`, `deployments/oidc.py` | Verifies the run's GitHub Actions OIDC token (the deploy workflow on `main`, a push or Run workflow; each token once) and records the deploy against the team that owns the repository |
| Records | `deployments/models.py` (`deployments`), `deployments/service.py` | One row per run attempt: commit, started and finished times, status, a link to the log |
| Team page | `api/deployments.py` `GET /api/deployments/teams/{id}`, `frontend/src/features/team-page/sections/deployments.tsx` | The address, Live / Deploying / Failed, and recent deploys |

The Helm chart `infra/helm/team-namespace` renders the same objects: `mode=event` for the
per-event listener, and `route.host` and `route.listener` in `mode=team` for the route.
`tests/unit/test_deployments_routes.py` keeps the chart and the code equal.

## Hostnames

`<team>.<event slug>.apps.<zone>`. The event slug is unique across events (`events.slug`,
made by the database from the name, numbered on a collision, fixed once a team has an
address or AI access opens). The team label is the team name as a DNS label, numbered within
the event on a collision (`lumen`, `lumen-2`…), claimed in the database so two teams claiming
at once can't both get one.

## Who may do what

- The **orchestrator** creates the route through its `team-admin` binding, and the per-event
  `Gateway` and `Certificate` through the `…orchestrator-listeners` Role (get, create,
  patch) in the Gateway's namespace. Two admission policies keyed on its ServiceAccount fence
  that in: the scope policy allows only those two kinds there, and the listeners policy
  (parameters: ConfigMap `…orchestrator-listeners` next to the Gateway) only per-event ones:
  named `<listener prefix><event id>` (never the platform's certificates), for exactly
  `*.<event slug>.<apps domain>`, stored in `<name>-tls`, on the shared Gateway, admitting only
  that event's team namespaces, from an allowed ClusterIssuer.
- The **deploy identity** (`PC_KUBECONFIG`) can't create or change routes or listeners. A team
  can never claim another address.
- The **callback** trusts only GitHub-signed claims. The body carries only the status, and a
  token works once (ADR-014).

## Settings (`PATHCREATORS_DEPLOYMENTS_*`)

| Setting | Default | Meaning |
| --- | --- | --- |
| `deployments_oidc_issuer` | `https://token.actions.githubusercontent.com` | Who signs run tokens |
| `deployments_oidc_jwks_url` | `<issuer>/.well-known/jwks` | The issuer's keys |
| `deployments_oidc_audience` | `pathcreators-deploy` | Must match `deploy/report.sh` |
| `deployments_oidc_keys_cache_seconds` | 3600 | Key cache lifetime |
| `deployments_oidc_keys_min_refresh_seconds` | 60 | Least time between key fetches for unknown key ids |
| `deployments_branch` | `main` | Only runs on this branch report |
| `deployments_github_web_url` | `https://github.com` | For log links |
| `deployments_stale_after_minutes` | 20 | A deploy that never reports its end shows as stopped |
| `deployments_recent_limit` | 10 | Deploys listed on the team page |
| `deployments_cluster_issuer` | `letsencrypt` | `pathcreators-local-ca` on local staging; one of `team_namespace_listener_issuers` |
| `deployments_listener_wait_seconds` | 30 | How long one attempt waits for the Gateway to serve the address before retrying |
| `deployments_workflow_path` | `.github/workflows/deploy.yml` | The only workflow that may report |
| `deployments_events` | `push`, `workflow_dispatch` | The run triggers that may report |
| `deployments_oidc_keys_failure_backoff_seconds` | 5 (max 300) | Back-off after a failed key fetch, doubling |
| `deployments_apps_public_port` | unset | The port in team URLs when the Gateway isn't on 443 (local staging: 59023) |

These are read from elsewhere:

- `TeamNamespaceSettings`: `team_namespace_listener_namespace` (`pathcreators-gateway`),
  `team_namespace_gateway_class` (`pathcreators`), `team_namespace_listener_prefix` (`apps-`),
  `team_namespace_apps_domain` (`apps.<zone>`), `team_namespace_listener_issuers`. The listeners
  policy is rendered from the same values (chart `listeners.*`), so they must match what the
  cluster-mode chart was installed with.
- `github_org`: when set, only that org's repositories may report.

Each event's Gateway is of the shared GatewayClass, whose EnvoyProxy merges every Gateway onto
the one Envoy fleet and load balancer (`mergeGateways` in the platform-gateway chart), and it
carries `pathcreators.io/edge=shared` so the platform's ClientTrafficPolicy (PROXY protocol,
TLS 1.2+) covers it. Only Gateway API v1 objects: DOKS keeps its managed Gateway API CRDs at
v1.2.1, which has no ListenerSet. If the Gateway isn't accepted, the part fails and says so.

## Tests

- `tests/db/deploy/test_push_to_live.py`: **the story demo** on the local staging cluster
  (needs `PATHCREATORS_TEST_KUBECONFIG`). The template's workflow runs step by step against
  the cluster. The change goes live over HTTPS with a certificate from the local CA, the page
  goes Deploying → Live, a committed token is stopped by the scan, and the orchestrator is
  refused everything next to the Gateway that isn't a per-event listener.
- `tests/db/test_deployments.py`: callback and team page on a real database.
- `tests/db/test_web_addresses.py`: event slugs and team hostnames, including concurrent claims.
- `tests/unit/test_deployments_oidc.py`, `tests/unit/test_deployments_routes.py`,
  `tests/unit/orchestrator/test_web_address.py`, `tests/unit/test_template_deploy.py`.
