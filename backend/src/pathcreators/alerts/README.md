# Event-manager alerts and token misuse flags (E12.S3)

OPS-04 ("alerts go to the event's managers") and NFR-04 (anomaly flagging for builder
tokens). The feature lives in this folder; the console panel is
`frontend/src/features/console/panels/alerts.tsx`.

## What fires

| Kind | When | About |
| --- | --- | --- |
| `provisioning_failed` | the console overview says `provisioning_failed` (a part gave up after its retries) | a team |
| `repo_failed` | the overview says `repo_problem` | a team |
| `quota_80` | the overview says `budget_high` (80 % of the closest AI limit: budget, spend cap, tokens, requests), or design usage is at 80 % | a team and service |
| `quota_100` | that usage is `reached` (AI paused) | a team and service |
| `upstream_near_limit` | an upstream's last minute of traffic is at 80 % of its `limits.requests_per_minute` / `tokens_per_minute` | the platform (one alert, not one per event) |
| `upstream_unhealthy` | the gateway's circuit breaker counts 3+ failures in a row (Redis) | the platform |
| `upstream_unhealthy`, subject `*` | every enabled upstream at once: a total AI outage | the platform, plus the managers and chat channel of every event with AI access open |
| `gateway_errors` | 20+ requests in 5 minutes and 10 %+ of them failed (5xx, upstream error, cut stream) | the event |
| `token_many_networks` | one builder token seen from 4+ networks in 10 minutes (IPv4 /24s, IPv6 /64s; an IPv4 and an IPv6 network seen in the same minute count as one dual-stack computer) | a sign-in |
| `token_burst` | one builder token sent 900+ requests (any outcome) in 5 minutes | a sign-in |

**Why 900 in 5 minutes.** Claude Code runs up to 10 subagents in parallel plus small side
calls, and honours `retry-after`. The team quota caps what that can get served: 12 requests at
once, 120 a minute with a burst of 60, so one token gets at most 60 + 120 × 5 = 660 served in 5
minutes, and only by taking the whole team's share. 900 needs a client hammering through
refusals or several computers on one token. Raise it with the team limits
(`settings.BURST_RATIONALE`).

Upstream health is read straight from the Redis hashes the gateway replicas share
(`evaluate.RedisHealthReader`). If Redis can't be read, health is *unknown*: the rule is
skipped and nothing clears (the gateway's own store would fall back to "all healthy").

Every threshold is a setting (`settings.py`). The team rules **reuse**
`console_overview/attention.py` through `event_overview`, so the console's "needs attention"
and the alerts never disagree.

## Once per crossing, re-armed, rate-limited, audited

`alerts.evaluate` runs on the worker every 60 s (`jobs.py` → `evaluate.py`). Per event, in one
transaction under an advisory lock:

- a condition that starts to hold **fires** (`alert_states.firing`, `fire_count` + 1);
- while it keeps holding, nothing more is sent;
- when it stops holding it is **cleared**, which re-arms it;
- a crossing is **sent** unless: 100 % is firing for the same team (`superseded`); the same
  alert was sent less than 30 minutes ago (`cooldown`, stops flapping); or the event already
  had 20 sends in the last hour (`event_limit`, counted from `alert_sends`). A held-back alert
  is asked again every run while it still fires and **sent as soon as the limit allows**; the
  console shows why it is waiting. Crossings are decided most urgent first (`rules.URGENCY`),
  so the limit's last slots go to the worst problems;
- when an event leaves evaluation (long over, or moved), whatever still fires for it clears;
- every fire, clear and delivery is in the audit log (`alert.fired`, `alert.cleared`,
  `alert.delivered`, plus `alert.webhook_set` / `alert.webhook_removed`), with ids and
  numbers only.

Sending is an `alert_sends` row plus an `alert.fired` domain event in the outbox. Two
subscribers deliver it (`subscribers.py`): `alerts-email` emails each manager of the event
(`help.service.managers_to_tell`: the event's own managers, else the managers of every event)
and `alerts-chat` posts to the event's chat webhook if one is set. Each recipient is recorded in
`alert_deliveries` the moment it is reached (its own transaction), so when some emails fail the
outbox retry reaches only the ones missed. Platform alerts (no event) go once to the
platform's managers (admins and managers of every event), by email only.

## The chat webhook

Per event, optional, Slack-compatible (Slack, Mattermost, Rocket.Chat, Teams workflows,
Discord `/slack`). The URL is a secret, so it is sealed in the org-credential store (kind
`other`, name `alert-webhook-<event id>`); `alert_channels` only points at it. The API and the
console are write-only: they say whether one is set, never the URL. Deployed environments
accept only `https` to a public host; local and test also accept `http` and loopback (only
loopback) for the fake receiver.

**SSRF** (`webhook_net.py`), at save time and again at every post: numeric hosts must be
canonical IPs (integer, hex and short forms are refused); the host is resolved and every
answer must be public (`is_global`: no private, loopback, link-local or cloud-metadata, CGNAT
100.64/10, multicast or reserved addresses); the post connects to the checked address, keeping
the real name in `Host` and in TLS (SNI and the certificate check), so a name can't be rebound
between the check and the connection. Redirects are not followed, environment proxies are not
used, and the test endpoint answers one generic message.

**Escaping and privacy.** Everything interpolated into a chat message is escaped as Slack
asks (`&`, `<`, `>`), so a team named `<!channel>` or `<https://evil|x>` shows as text. Chat
messages carry the team's and event's names and, for a misused sign-in, the builder's display
name: **those names leave PathCreators for the configured chat service**, under its retention.
No addresses, tokens or network hashes are ever sent.

## Token misuse: what the gateway records

Before this story the gateway kept **no client address**: usage records hold builder, team,
event and token ids only. Now `sightings.py` records, per AI request with a builder-shaped
token:

- the token as its existing keyed digest, resolved to the token id when written (unknown
  tokens are dropped);
- the client network, IPv4 cut to its /24 and IPv6 to its /64, as `network_ref` =
  HMAC-SHA-256 under a key derived from `builder_token_pepper` with HKDF (its own label),
  shortened to 128 bits, plus the family (4 or 6). Never the address;
- the minute and a request count.

Writes are batched every 5 s, never on the request path, chunked under Postgres's parameter
limit; a token hash that matches no token is remembered for 10 minutes and ignored (one lookup
per made-up token), and at most 32 networks per token are kept per batch. Rows are deleted
after 24 hours by
the `alerts.token_networks` retention policy (privacy hook, `personal_data.py`) and are in the
member's data export. They cascade with the token.

**Wiring.** `alerts/gateway_middleware.py` registers `install_token_sightings` through the
gateway's middleware extension point (`gateway/app.py`: every `<feature>/gateway_middleware.py`
with `install(app)` is installed by `create_app`), so the real gateway records sightings. The client
address is what uvicorn resolved from `X-Forwarded-For` for the trusted proxies only: the chart
sets `FORWARDED_ALLOW_IPS` for the gateway to the pod network (10.42.0.0/16 on k3s,
10.244.0.0/16 on DOKS), where only the Envoy proxies may connect from.

Console actions on a flag: **Pause AI** (E06.S4's suspend endpoint) and **Sign out this
computer** (`POST /api/alerts/events/{id}/tokens/{token}/revoke`, reason `admin`, audited;
the gateway refuses the token within its 10-second cache).

## How this relates to Prometheus and Alertmanager (don't double-page)

There are two alert paths, for two audiences:

| | Prometheus rules (`infra/helm/pathcreators/files/alerts/*.yaml`, E14.S3) | App alerts (this folder) |
| --- | --- | --- |
| Audience | **on-call** (platform team) | **the event's managers** (organisers) |
| Scope | platform-wide, per metric series | per event, per team, per sign-in |
| Channel | Alertmanager → on-call email/Slack (`oncall` receiver) | email to the managers + the event's own chat webhook |
| Purpose | is the platform healthy? page someone to fix it | what should I do at my event right now? |

The OPS-04 rules labelled `audience: event-managers` (`PathCreatorsTeamQuotaHigh`,
`…Exhausted`, `PathCreatorsProvisioningFailed`, `PathCreatorsUpstreamCapacityHigh`,
`PathCreatorsUpstreamErrors`, `PathCreatorsGatewayErrors`) were placeholders for "route to the
event's managers once the console can". The console now does that here, from the database,
with names and per-event routing Alertmanager doesn't have. So:

- **Alertmanager must not send `audience=event-managers` alerts to event managers.** Keep
  them on-call-only (or route them to a null receiver if on-call doesn't want them). The
  managers already get the app alert; sending both would page them twice.
- **The app never pages on-call.** It has no severity and no Alertmanager integration.
  Platform failures (gateway down, API down, edge 5xx, jobs failing) stay Prometheus-only;
  `PathCreatorsGatewayErrors` is `critical` for on-call, while `gateway_errors` here tells
  managers their builders are seeing errors.
- Thresholds differ on purpose: on-call alerts on 2 % gateway 5xx (early warning for the
  people who can fix it); managers get 10 % with a 20-request floor (only when builders
  notice).

Recommended follow-up (ops, not this story's write scope): in `files/alerts/ops.yaml` change
the comment "until then they go to on-call" to say the app delivers these to managers
(E12.S3) and Alertmanager routes `audience=event-managers` to on-call only.

## Local demo

`tests/db/test_alerts_demo.py`: a real Mailpit (testcontainers), a local fake Slack webhook
on a free port, Daniel's real builder token through the real gateway factory from three
addresses (the demo sets `PATHCREATORS_ALERTS_TOKEN_NETWORKS=3` to match the story), a team at 80 %, then the worker's `alerts.evaluate` and the outbox dispatch. Both
alerts arrive in both places. Run it with
`cd backend && uv run pytest tests/db/test_alerts_demo.py`.
