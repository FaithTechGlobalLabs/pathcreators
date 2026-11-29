# Observability: metrics, dashboards, errors, uptime and alerts

How on-call sees a problem before a team reports it (E14.S3, OPS-04, NFR-05, NFR-12). Everything here runs the same way on local staging (k3d) and DigitalOcean. Only sizes, retention and alert receivers differ.

| Piece | What it does | Where it is defined |
| --- | --- | --- |
| Prometheus + Alertmanager + Grafana | kube-prometheus-stack **93.3.0**, installed as a cluster add-on in the `monitoring` namespace | `infra/terraform/modules/cluster-addons/monitoring.tf` |
| Uptime checks | blackbox exporter **11.21.3** probes the web app, the API health and the gateway health through the public edge | `monitoring.tf` (exporter), `infra/helm/pathcreators/templates/monitoring.yaml` (Probes) |
| API metrics | request rate, latency and errors per route, on port 9100 | `backend/src/pathcreators/observability/metrics.py` |
| Edge metrics | Envoy request, error and latency stats per route | `cluster-addons/charts/observability/templates/envoy.yaml` |
| Cluster metrics | kube-state-metrics and node-exporter (from kube-prometheus-stack) | `monitoring.tf` |
| Dashboards | Platform API, Gateways, Jobs and provisioning, Cluster (folder *PathCreators* in Grafana) | `infra/helm/pathcreators/dashboards/*.json`, `cluster-addons/charts/observability/dashboards/cluster.json` |
| Alert rules | availability and latency SLOs, uptime, OPS-04 | `infra/helm/pathcreators/files/alerts/*.yaml`, unit tests in `infra/helm/pathcreators/tests/alerts.test.yaml` |
| Error tracking | Sentry SDK in the API and the web app, off unless `sentry_dsn` exists | `backend/src/pathcreators/observability/errors.py`, `frontend/src/features/error-reporting/` |

Nothing in `monitoring` is public. Use a port-forward:

```sh
export KUBECONFIG=$(scripts/local-staging.sh kubeconfig)        # or the DO cluster's
kubectl -n monitoring port-forward svc/grafana 3000:80            # http://127.0.0.1:3000
kubectl -n monitoring get secret pathcreators-grafana-admin \
  -o jsonpath='{.data.admin-password}' | base64 -d                # user: admin
kubectl -n monitoring port-forward svc/kps-prometheus 9090:9090
kubectl -n monitoring port-forward svc/kps-alertmanager 9093:9093
```

Terraform generates the Grafana admin password and keeps it in the Secret `monitoring/pathcreators-grafana-admin` (and in the Terraform state, which is private; see [infrastructure.md](./infrastructure.md)).

### Who may add monitoring objects

Prometheus reads ServiceMonitors, PodMonitors, Probes, PrometheusRules, ScrapeConfigs and AlertmanagerConfigs, and Grafana's sidecar reads dashboards, **only from namespaces labelled `pathcreators.io/monitoring=platform`**: `monitoring`, `envoy-gateway-system` and `pathcreators-system`, labelled by Terraform (the sidecar takes the list `monitoring_platform_namespaces`). Team namespaces (E07) must never carry the label, so a team cannot add scrape targets, alerts or dashboards.

### Network policy

- Prometheus, Alertmanager, Grafana and the blackbox exporter accept connections only from the `monitoring` namespace.
- kube-state-metrics, node-exporter and the Prometheus Operator accept only Prometheus. node-exporter runs on the pod network (not the host's) so the policy applies, and the operator runs without its admission webhook (the API server would otherwise need to reach it); rules are checked by promtool in CI instead.
- Prometheus may reach the API's metrics port (`pathcreators-from-prometheus`) and Envoy's stats port (`envoy-metrics-from-prometheus`), nothing else of the app.

## Metrics in the backend

Use the helpers in `pathcreators.observability.metrics`, not `prometheus_client` directly. They enforce the `pathcreators_` prefix and are safe to call twice.

```python
from pathcreators.observability.metrics import counter, declare_jobs, histogram, track_job

repos_created = counter("pathcreators_repos_created_total", "Team repos created.", ("event",))

declare_jobs("create_team_repo", "sync_members")   # at start-up: every series at 0

with track_job("create_team_repo"):        # pathcreators_job_runs_total{job_name,outcome}, _duration_seconds
    await create_repo(team)
```

- **Declare what you know at start-up** (`declare`, `declare_jobs`, `provisioning_metrics().declare_steps`). A counter that first appears already at 1 has no increase for `increase()` to see, so the first failure would not alert. The OPS-04 rules also catch a series that first appears already failed, as a backstop.
- **`job_name`, not `job`**: Prometheus owns `job` (the scrape job) and would rename ours to `exported_job`. Likewise the HTTP metrics use `component`, not `service`.

- **HTTP**: `install_observability(app, settings, component="api")` (one line in the app factory) adds `MetricsMiddleware`, starts Sentry and serves `/metrics` on `metrics_port`. The gateway (E06) calls it with `component="gateway"`. A worker without an ASGI app calls `init_sentry(...)` and `start_metrics_server(port)` instead. Then add the component to `monitoring.scrape` in the chart's `values.yaml`, so a ServiceMonitor and the NetworkPolicy hole are created for it.
- **Labels**: route *templates* only (`/api/events/{event_id}`). Unmatched paths share `<unmatched>`. Never put user ids, tokens or free text in a label.
- **Port**: `PATHCREATORS_METRICS_PORT` (the chart sets 9100). Only Prometheus may connect to it (NetworkPolicy `pathcreators-from-prometheus`). The public routes never reach it.

### The metric contract

The dashboards and alerts already query these names. The later stories that emit them only call the objects in `observability/catalog.py`. `infra/helm/pathcreators/tests/check-observability.sh` fails if a dashboard or rule queries a `pathcreators_*` name the backend does not define.

| Metric | Labels | Emitted by | Used in |
| --- | --- | --- | --- |
| `pathcreators_http_requests_total` | component, method, route, status | every ASGI service (now: api) | API dashboard, burn-rate alerts |
| `pathcreators_http_request_duration_seconds` | component, method, route | " | API dashboard, `PathCreatorsApiSlow` |
| `pathcreators_http_requests_in_flight` | component | " | API dashboard |
| `pathcreators_job_runs_total` | job_name, outcome (succeeded, failed) | `track_job` (E05.S3 worker) | Jobs dashboard, `PathCreatorsJobFailing` |
| `pathcreators_job_duration_seconds`, `pathcreators_job_last_success_timestamp_seconds` | job_name | `track_job` | Jobs dashboard |
| `pathcreators_job_queue_depth` | queue | job runner (E05.S3), every 15 s | Jobs dashboard |
| `pathcreators_gateway_requests_total` | gateway (ai, design), route, status_class (2xx, 4xx, 5xx, denied) | **E06**, **E10** (design: route is the tool, search_screens or search_flows) | Gateway dashboard, `PathCreatorsGatewayErrors` |
| `pathcreators_gateway_request_duration_seconds` | gateway, route | E06, E12 | Gateway dashboard |
| `pathcreators_gateway_time_to_first_token_seconds` | gateway | E06 (NFR-06) | Gateway dashboard, `PathCreatorsGatewayFirstTokenSlow` |
| `pathcreators_gateway_active_streams` | gateway | E06 | Gateway dashboard |
| `pathcreators_gateway_upstream_requests_total` | gateway, upstream, outcome (ok, error, throttled) | E06, E12 | `PathCreatorsUpstreamErrors` |
| `pathcreators_gateway_upstream_errors_total` | gateway, upstream, reason (timeout, connect, 5xx, 429, invalid_response; the design gateway adds 4xx, auth (Mobbin 401/403) and not_configured) | E06, **E10** | Gateway dashboard, `PathCreatorsUpstreamErrors` |
| `pathcreators_gateway_upstream_capacity_used_ratio` | upstream | E06 (pool, GW-*), E12 | Gateway dashboard, `PathCreatorsUpstreamCapacityHigh` |
| `pathcreators_gateway_tokens_total` | gateway, model, direction (input, output) | E06 | Gateway dashboard |
| `pathcreators_team_quota_used_ratio` | event, team, quota (ai_cost, design_requests) | **E06** (AI cost), **E10** (design_requests), **E13** (spend caps) | Gateway dashboard, `PathCreatorsTeamQuotaHigh` (≥ 0.8), `PathCreatorsTeamQuotaExhausted` (≥ 1.0) |
| `pathcreators_provisioning_runs_total` | step, outcome (succeeded, retried, failed) | E05/E07 | Jobs dashboard |
| `pathcreators_provisioning_failures_total` | step | E05/E07 (after the PROV-02 retries) | Jobs dashboard, `PathCreatorsProvisioningFailed` |

Envoy series used today (kept by the PodMonitor's relabelling): `envoy_cluster_upstream_rq_total`, `envoy_cluster_upstream_rq_xx`, `envoy_cluster_upstream_rq_time_bucket`, `envoy_cluster_upstream_cx_connect_fail`, `envoy_cluster_upstream_rq_timeout`, `envoy_cluster_upstream_rq_retry`, `envoy_cluster_membership_healthy`, `envoy_http_downstream_rq_xx`, `envoy_http_downstream_cx_active`. Routes appear as `envoy_cluster_name="httproute/<namespace>/<route>/rule/<n>"`.

## Dashboards

Dashboards are JSON files in git. Grafana's sidecar loads every ConfigMap labelled `grafana_dashboard: "1"` in any namespace, so nobody edits dashboards in the UI (they are read-only there). To change one, edit the JSON (or export from Grafana after a local experiment), then run `infra/helm/pathcreators/tests/check-observability.sh`.

- **PathCreators / Platform API**: availability over the range, request rate, 5xx ratio, p95; traffic and errors by route; latency percentiles; pods; the uptime probes.
- **PathCreators / Gateways**: the edge view from Envoy (live now: request classes, upstream latency, connect failures, healthy backends, the gateway probe), then **placeholder panels** for E06/E12 (`pathcreators_gateway_*`) and team quotas (`pathcreators_team_quota_used_ratio`). Those panels show "No data" until the gateway emits the metrics; their names are the contract above.
- **PathCreators / Jobs and provisioning**: job runs, failures, duration, queue depth, time since last success; provisioning steps and failures. The worker (E05.S3) emits the job series for every job it runs, declared at 0 at start-up, on its metrics port (scraped: `monitoring.scrape` includes `worker`).
- **PathCreators / Cluster**: nodes ready, platform pods not ready, restarts, firing alerts; CPU and memory by node pool; deployments available vs desired; edge traffic; probes and certificate expiry.

kube-prometheus-stack's own *Kubernetes / …* and *Node Exporter / …* dashboards are installed too, for detail.

## Uptime checks

Three Probes (job `probe/pathcreators-system/pathcreators-uptime`) every 30 s (15 s locally):

| target | URL | passes when |
| --- | --- | --- |
| `web` | `https://<zone>/` | 200 |
| `api` | `https://<zone>/api/health` | 200 and `"status":"healthy"` (the database answers) |
| `gateway` | `https://gateway.<zone>/healthz` | 200 |

They go through the real edge (DNS → load balancer → Envoy → route → pod), so they catch certificate, route and NetworkPolicy breakage as well as dead pods. On k3d `*.localtest.me` means 127.0.0.1, so `envs/local` adds a CoreDNS override (`kube-system/coredns-custom`) that resolves the zone to the Envoy Service inside the cluster; on k3d the probes skip certificate verification (local CA). On DigitalOcean they verify the Let's Encrypt certificates and also feed `PathCreatorsCertificateExpiringSoon`.

## Alerts

Severity `critical` pages on-call; `warning` and `info` notify. `audience: event-managers` marks the OPS-04 alerts that should reach the event's managers. Until the console can route per event (E13) they go to on-call too.

| Alert | Fires when | Severity |
| --- | --- | --- |
| `PathCreatorsEndpointDown` | an uptime probe fails for 1 min | critical |
| `PathCreatorsApiDown` | no API pod answers Prometheus for 1 min | critical |
| `PathCreatorsApiErrorBudgetFastBurn` | 5xx ratio > 14.4 × 0.1% over 1 h and 5 min (99.9% SLO), with at least 0.1 req/s | critical |
| `PathCreatorsApiErrorBudgetSlowBurn` | 5xx ratio > 6 × 0.1% over 6 h and 30 min | warning |
| `PathCreatorsApiSlow` | > 5% of API requests take over 1 s, for 10 min | warning |
| `PathCreatorsDeploymentDegraded` | a platform deployment has fewer ready pods than desired for 5 min | warning |
| `PathCreatorsGatewayNotRedundant` | the AI gateway has < 2 ready pods for 2 min (NFR-05) | critical |
| `PathCreatorsCertificateExpiringSoon` | a probed certificate expires within 14 days | warning |
| `PathCreatorsGatewayEdgeErrors` | > 5% 5xx between Envoy and a platform route for 5 min (live now) | critical |
| `PathCreatorsEdgeUpstreamUnreachable` | Envoy keeps failing to connect to a platform route (live now) | warning |
| `PathCreatorsGatewayFirstTokenSlow` | gateway p95 time to first token > 2 s (E06 metric) | warning |
| `PathCreatorsGatewayErrors` | the gateway answers > 2% 5xx (E06 metric; OPS-04 gateway errors) | critical |
| `PathCreatorsUpstreamErrors` | > 5% of upstream calls fail (E06/E12 metric; OPS-04) | warning |
| `PathCreatorsUpstreamCapacityHigh` | an upstream account is > 80% of its limit for 5 min (OPS-04) | warning |
| `PathCreatorsProvisioningFailed` | a provisioning step gave up after its retries (E05/E07 metric; OPS-04) | warning |
| `PathCreatorsTeamQuotaHigh` / `…Exhausted` | a team reaches 80% / 100% of a quota or spend cap (E06/E13 metric; OPS-04, D-06) | info / warning |
| `PathCreatorsJobFailing` | a job fails 3 times in 15 min (E05.S3 metric) | warning |

The SLO ratios count user traffic only: `/healthz` and `/readyz` (kubelet and probe traffic) are left out. Rule and dashboard files name the default release (`pathcreators-system`, `pathcreators`) so promtool can test them as written; the chart rewrites those names for the actual namespace and release.

kube-prometheus-stack's default rules (node, pod, PVC, Kubernetes) are on as well, minus the control-plane ones that DOKS and k3s do not expose. `Watchdog` always fires to prove the pipeline works; it is routed to a null receiver.

Alertmanager has one receiver, `oncall`:

- **Local staging**: a webhook to the ops stub (`http://ops-stub.monitoring.svc:8080/alertmanager`), which records what it gets (`GET /events?kind=alert`).
- **DigitalOcean**: email and/or Slack, from the `alert_*` variables of `envs/<env>/20-cluster` (see Go live). The credentials are files in the Secret `monitoring/alertmanager-receivers`, never in the Alertmanager config. With neither set, alerts are visible in Alertmanager and Grafana but notify nobody; production's `20-cluster` refuses to apply that way.

Test rule changes with `infra/helm/pathcreators/tests/check-observability.sh` (promtool `check rules` and `test rules` in Docker, plus the dashboard checks).

## Error tracking (Sentry)

- **Off by default.** The API starts Sentry only when `sentry_dsn` is set: the secret file (`.secrets/sentry_dsn` locally; in staging and production the `pathcreators-app` Secret, synced by CD from `PC_SENTRY_DSN`). On local staging Terraform sets `PATHCREATORS_SENTRY_DSN` in the `pathcreators-environment` ConfigMap to the ops stub, so errors are always reported there.
- **What is sent:** the exception, stack trace (no local variables), environment, release (the image tag), `component` (api, gateway, worker) and `request_id` (the same id as in the logs and the `X-Request-ID` header). User identity, cookies, request bodies and sensitive-looking headers and query parameters are not sent (NFR-11).
- **The web app** asks `GET /api/observability/client-config`. When Sentry is on, it lazy-loads `@sentry/browser` and sends to `POST /api/observability/sentry-tunnel` on our own origin. The API replaces the envelope's DSN with the real one and forwards it to that project only. The browser gets a placeholder DSN and never sees the real one, and no CSP or ad-blocker exception is needed. Production builds only.
- **The tunnel is not an open relay:** it forwards to our project only; allows 30 envelopes per minute per IP and 600 per minute in total (`sentry_tunnel_limit_per_ip`, `_global`, on the sign-in Redis limiter, which fails closed in staging and production: 503); forwards at most 8 at a time (`sentry_tunnel_concurrency`; more wait 2 s, then 503); and forwards only `event`, `client_report` and `session` items. Bodies over 512 KiB get 413.
- **Browser scrubbing:** `beforeSend` and `beforeBreadcrumb` drop URL fragments (sign-in links carry their token there), filter sensitive query parameters (token, code, key, secret, password, session, auth, email, next) and replace email addresses, in messages, exception values, URLs and breadcrumbs.
- **Debug endpoint:** `POST /api/observability/debug/error` raises on purpose. It exists only with `observability.debugEndpoints: true` (local staging values); the chart and the API refuse it in production.

## Local demo

On local staging with the app deployed:

```sh
just observability-demo           # errors, alerts, gateway
just observability-demo errors    # API + browser errors reach the Sentry stand-in
just observability-demo alerts    # kill the API pod → alert at the receiver → resolved
just observability-demo gateway   # kill one gateway pod → NotRedundant fires, dashboard 2 → 1
```

`errors` raises through the debug endpoint and posts a browser-style envelope to the public tunnel, then checks both arrive at the ops stub (`GET /events?kind=sentry`). `alerts` deletes the API pod and keeps deleting it as it returns (a crash-looping API), waits for `PathCreatorsEndpointDown` / `PathCreatorsApiDown` at the webhook receiver, then stops and waits for the resolved notification. A single kill of a one-replica API is a few seconds of downtime, which is below the 1-minute `for:` on purpose (no page for a blip); the Platform API dashboard still shows the dip. `gateway` prints the Gateways dashboard's "Gateway pods" and "Healthy backends" PromQL results (2 and 2), deletes one gateway pod while a temporary ResourceQuota leaves no room for its replacement (a full node), prints them again (1 and 1), waits for `PathCreatorsGatewayNotRedundant` at the receiver, then removes the quota and waits for the resolved notification.

Local sizes: retention 12 h (1 GB cap), no volume, Prometheus 256 Mi request / 1 Gi limit, one replica of everything. Monitoring adds about 1 GB of memory to the cluster.

## Go live

1. **Sentry.** Create a Sentry organisation and one project per environment (platform: Python; the web app reports through the API tunnel into the same project, tagged `component`). Save each DSN as the GitHub environment secret `PC_SENTRY_DSN` of `staging` and `production`; CD writes it into `pathcreators-app` as `sentry_dsn` (it is required there: a deploy without it fails, like the other app secrets). Set `observability.sentry.tracesSampleRate` above 0 only if you want performance traces.
2. **Alert receivers** (`envs/<env>/20-cluster`, then `terraform apply`):
   - Email: `-var alert_email_to=<on-call mailbox> -var alert_email_from=<sender> -var alert_smtp_smarthost=<host:587> -var alert_smtp_username=<user>` and `TF_VAR_alert_smtp_password=$(cat .secrets/smtp_password)`.
   - Slack: create an incoming webhook, save it as `.secrets/alertmanager_slack_webhook_url`, then `-var alert_slack_channel=#<channel>` and `TF_VAR_alert_slack_webhook_url=$(cat .secrets/alertmanager_slack_webhook_url)`.
   - Both land in the Secret `monitoring/alertmanager-receivers`. Production refuses to apply with neither.
3. **Grafana admin**: Secret `monitoring/pathcreators-grafana-admin` (keys `admin-user`, `admin-password`), generated by Terraform. Rotate by tainting `module.platform.module.addons.random_password.grafana_admin[0]` and re-applying. Grafana stays private (port-forward); exposing it needs SSO first.
4. **Event managers** (OPS-04 "alerts go to the event's managers"): route `audience=event-managers` alerts to the console's notifications once E13 provides them.
5. **Sign-in email (E04.S1)**: set `email.smtp.host`, `port` and `username` in `values-staging.yaml` and `values-production.yaml`, and `PC_SMTP_PASSWORD`. Until then the API refuses to start in those environments, so CD fails rather than losing mail.
