# Launch checklist (E15.S3)

**Owner:** orchestrator · **Date:** 2026-11-30 · **Story:** [E15.S3 We launch](../plan/epics/E15-pilot-and-launch.md)

**Production is not live.** Under [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md)
there are no production accounts and no production domain, and agents may not create them. The
orchestrator therefore set what "done" means for E15.S3:

1. this checklist is complete, and every line is **READY** (with evidence) or
   **BLOCKED-ON-OWNER** (with the exact [go-live](go-live.md) row that unblocks it);
2. real DigitalOcean staging is live and verified, and stands in for production.

Both hold on the date above. Going from here to a production event is the
[Order to go live](go-live.md#order-to-go-live) in `go-live.md`.

**Status words.** **READY**: built, verified, and needs nothing from the owner. Where a READY
line says "staging", it was checked on the real DigitalOcean staging, not a stand-in.
**BLOCKED-ON-OWNER**: needs the owner's account, money, a vendor or a person (things agents
never do); the go-live row says exactly what to do.

## 0. The production stand-in: real DigitalOcean staging

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-0.1 | Web app and API live with a publicly trusted certificate | READY | `https://staging.pathcreators.estephanbe.com`: `/` 200, `/api/health` 200 `healthy`, database `connected`, schema `084cb9b140ee`; `scripts/smoke-test.sh` passes with TLS verified (2026-11-30 13:01). Let's Encrypt `YE1`, `*.staging…` and the apex, expires **2027-02-28** (cert-manager renews it) | G-44 |
| L-0.2 | AI gateway live | READY | `https://gateway.staging.pathcreators.estephanbe.com`: TLS verifies (same certificate); `POST /v1/messages` without a token answers 401 | G-44 |
| L-0.3 | Full smoke on staging | READY | 16 of 16 checks, including sign-in, a team environment, a Creator sign-in and a Claude request through the public gateway, team pods kept out of the platform DB and cache, and a team app on a per-event wildcard certificate: [staging-on-digitalocean.md, Results](../engineering/staging-on-digitalocean.md#results-2026-11-30) | G-44 |
| L-0.4 | The pilot's journey on staging | READY | Run `pilot-20261130-093159-do-staging` ([retro §6](../pilot/retro.md#6-digitalocean-staging)): every phase staging can run completed. M-8 fails there by design (no GitHub org) | G-8, G-45 |
| L-0.5 | DNS | READY | `staging.pathcreators.estephanbe.com` delegated from Cloudflare to DigitalOcean DNS; apex and `gateway.` resolve to 157.245.20.90 at 1.1.1.1 and 8.8.8.8 | G-44 |
| L-0.6 | Teardown is written and costed | READY | [Teardown](../engineering/staging-on-digitalocean.md#8-teardown-reverse-order-check-that-nothing-is-left-behind); about $174 a month at rest, billed hourly | G-44 |

## 1. Capacity

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-1.1 | Gateway sizing for a medium event (D-04: 50 teams × 6) | READY (in the chart) | 6 gateway replicas, 500m / 384 Mi, at least 2 Envoy proxies, circuit breakers at 20,000: `infra/helm/pathcreators/values-production.yaml`; [gateway-load-test.md, Go-live sizing](../engineering/gateway-load-test.md#go-live-sizing-d-04-medium-two-overlapping-events) | G-33 |
| L-1.2 | Load test evidence (E14.S2) | READY (local) | k6 at half scale on local staging: 0 dropped streams, +23 ms p95 added latency ([half-scale](../../infra/loadtest/results/half-scale/summary.md)). Full scale: 0 dropped, +130 ms p95, limited by the 512 MiB Postgres stand-in ([summary](../../infra/loadtest/results/summary.md)) | G-33 |
| L-1.3 | Full-scale load test on real infrastructure | BLOCKED-ON-OWNER | Needs a production-sized cluster and managed Postgres; staging is 2 small system nodes | G-33 |
| L-1.4 | Database connection budget (R-44) | READY (code); limit to check | 63 connections steady, 91 in a rolling restart, against an assumed managed limit of 97; statement and idle timeouts set: `scripts/tests/test_chart_db_budget.py`, `tests/db/test_db_timeouts.py`, [pre-pilot review R-44](../security/pre-pilot-review.md#final-dispositions) | G-39, G-43 (2) |
| L-1.5 | PgBouncer in front of production Postgres | BLOCKED-ON-OWNER | Needs the production database; with transaction mode, `statement_cache_size=0` | G-33, G-43 (2) |
| L-1.6 | Per-team quotas and spend caps | READY | Hard per-team spend cap, frozen prices, cap validation and the console's quota action (E13.S3, E12.S2): `tests/db/test_spend.py`, `tests/db/test_quota_demo.py`; used in the pilot (quota drill) | — |
| L-1.7 | Real upstream limits and prices, so the event page checks capacity | BLOCKED-ON-OWNER | Seeded list prices as of 2026-11-29; `upstreams.limits` empty until real keys exist | G-27, G-43 (8) |
| L-1.8 | Anthropic workspace spend limit | BLOCKED-ON-OWNER | Spends money | G-23 |
| L-1.9 | Cloud quotas and spend | BLOCKED-ON-OWNER | The staging account's droplet limit is 10 (staging uses 3 to 5). A medium event's teams pool is 3–8 × s-4vcpu-8gb plus the system pool: raise the limit in the production team and set a billing alert | G-2, G-9 |

## 2. Credentials

Every secret in [`config/secrets.manifest.yaml`](../../config/secrets.manifest.yaml) that
production needs, plus the release secrets that live in GitHub. "Generated" means a command
makes it and the owner only has to provide the place to put it (the production cluster).

| # | Secret | Who provides it | Status | Go-live |
| --- | --- | --- | --- | --- |
| L-2.1 | `database_url`, `database_migrations_url` | Terraform (production managed Postgres) | BLOCKED-ON-OWNER | G-2, G-7 |
| L-2.2 | `redis_url` (plus the Valkey CA, R-39) | Terraform (production managed Valkey) | BLOCKED-ON-OWNER | G-2, G-25, G-43 (4) |
| L-2.3 | `session_secret`, `magic_link_secret`, `builder_token_pepper`, `credentials_master_key` | Generated (`python -m pathcreators.devtools.secrets init`, then `scripts/k8s-secrets.sh apply --env production --strict`) | BLOCKED-ON-OWNER (needs the production cluster) | G-6, G-25, G-26 |
| L-2.4 | `credentials_master_key_previous` | Generated, only during a master-key rotation | READY (not needed at launch) | G-25, G-43 (5) |
| L-2.5 | `smtp_password` | Owner: transactional email provider | BLOCKED-ON-OWNER | G-5 |
| L-2.6 | `github_app_id`, `github_app_private_key`, `github_webhook_secret` | Owner: GitHub org and App | BLOCKED-ON-OWNER | G-8, G-8b, G-8c, G-34 |
| L-2.7 | `mobbin_api_key` | Owner: Mobbin plan (costs money) | BLOCKED-ON-OWNER (optional for a first event: design searches `0`) | G-20 |
| L-2.8 | `miro_access_token` | Owner: FaithTech's Miro admin | BLOCKED-ON-OWNER (optional in production) | G-21 |
| L-2.9 | `sentry_dsn` | Owner: Sentry project | BLOCKED-ON-OWNER | G-10 |
| L-2.10 | `teams_database_admin_url` and the teams DB CA file | Terraform (production teams Postgres) | BLOCKED-ON-OWNER | G-11, G-11b |
| L-2.11 | Anthropic keys (stored encrypted through **AI gateway → Keys**, not as files) | Owner: Anthropic Console | BLOCKED-ON-OWNER | G-23, G-25 |
| L-2.12 | `digitalocean_token`, `do_spaces_access_key_id`, `do_spaces_secret_access_key` (operator machine only) | Owner: the production DigitalOcean team | BLOCKED-ON-OWNER | G-2 |
| L-2.13 | `digitalocean_dns_token` (custom scope: domain read/update) | Owner: DigitalOcean control panel (the API can't mint it) | BLOCKED-ON-OWNER; staging still uses the full account token | G-3, G-44 (1) |
| L-2.14 | `alertmanager_slack_webhook_url` and/or the alert SMTP settings | Owner | BLOCKED-ON-OWNER | G-10 |
| L-2.15 | `CREATOR_SIGNING_PRIVATE_KEY`, `CREATOR_SIGNING_PRIVATE_KEY_PASSWORD` (GitHub `release` environment, not in the manifest) | Owner: generate the RSA-3072 key, keep it offline | BLOCKED-ON-OWNER | G-26, G-31 |
| L-2.16 | `DIGITALOCEAN_ACCESS_TOKEN`, `PC_*` and the environment secrets in GitHub Actions | Owner | BLOCKED-ON-OWNER | G-4 |
| L-2.17 | No secret in git | READY | `gitleaks git` over all 199 commits of `main`: no leaks (2026-11-30); the pre-commit hook runs gitleaks | — |

## 3. Signing and the Creator release

Creator's installers verify a signed `SHA256SUMS`. The scheme is **RSA-3072 (PKCS#1 v1.5,
SHA-256)**, chosen over minisign so every platform verifies with its own crypto
([code-signing.md](../vendor/code-signing.md)).

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-3.1 | Signed release pipeline, versioned channel, device matrix in containers | READY (dry run) | `just release-dry-run`, `just compat-smoke`; [cli/release/README.md](../../cli/release/README.md); E14.S4 | G-31 |
| L-3.2 | F-18: release builds refuse unversioned targets; production pins the release | READY (code) | `cli/internal/update/update_test.go::TestReleaseBuildRefusesAVersionThatIsntAReleaseNumber`, `tests/unit/test_device_units.py::test_production_pins_a_creator_release_number` | — |
| L-3.3 | Set `PATHCREATORS_CREATOR_RELEASE_VERSION` to the release tag (the API won't start in production without it) | BLOCKED-ON-OWNER (needs the first signed release) | | G-26, G-43 (1) |
| L-3.4 | The production signing key in the GitHub `release` environment with required reviewers; the public key embedded in release builds and plugin packages; fingerprint published outside the server | BLOCKED-ON-OWNER | | G-26, G-29, G-31 |
| L-3.5 | A Creator build for the server it serves (`CREATOR_DEFAULT_SERVER`), including a staging build for the real pilot's install evening | BLOCKED-ON-OWNER (needs the release pipeline) | Retro P-6 | G-26, G-45 |
| L-3.6 | Real-device matrix: macOS 13–15, Windows 10/11 on PowerShell 5.1 and 7, Ubuntu desktop | BLOCKED-ON-OWNER (needs real machines and a person) | [device-matrix.md](../engineering/device-matrix.md) | G-31 |
| L-3.7 | G-22 code-signing certificates | READY (decision: not needed for launch) | Checksum-verified install with a signed `SHA256SUMS`; certificates only if the pilot shows warnings on managed devices ([code-signing.md](../vendor/code-signing.md)) | G-22 |

## 4. Runbook

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-4.1 | Event-manager runbook: timeline, support playbook, outage procedure, close-out | READY | [docs/runbook/](../runbook/README.md) (E15.S1) | — |
| L-4.2 | Pilot retro's runbook fixes P-2 (quota changes in the console) and P-3 (the pilot runbook gate) | READY | [support-playbook: AI budget used up](../runbook/support-playbook.md#ai-budget-used-up), [Someone joins or leaves late](../runbook/support-playbook.md#someone-joins-or-leaves-late), [timeline: Rules for the whole event](../runbook/timeline.md#rules-for-the-whole-event) (this story) | — |
| L-4.3 | Pilot runbook gate (E14.S6): auto-approve off, the `remove-member` command, no migration `084cb9b140ee` mid-event, no leader removal after the start | READY | In the runbook (L-4.2); followed in the simulated pilot ([retro §2](../pilot/retro.md#2-journey-walk)); `tests/db/test_manager_removal.py` | G-43 (12) |
| L-4.4 | Rehearsal | READY (local stand-in) | [rehearsal-2026-11-29.md](../runbook/rehearsal-2026-11-29.md), plus five incidents in the simulated pilot ([retro §3](../pilot/retro.md#3-incidents)) | — |
| L-4.5 | Rehearsal on real staging with the event manager who will run the pilot, including a real deploy | BLOCKED-ON-OWNER (a person, and GitHub for deploys) | | G-35 |
| L-4.6 | Platform DB backups and the restore drill | READY (local); DO backups are automatic | [backup-restore.md](../engineering/backup-restore.md), `just db-restore-drill` | — |

## 5. On-call

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-5.1 | Alerts defined: SLO, gateway, upstream, provisioning, quota, staging drift; dashboards; uptime checks | READY | [observability.md, Alerts](../engineering/observability.md#alerts) (E14.S3); `infra/helm/pathcreators/files/alerts/`; `PathCreatorsStagingDbPublicIpDrift` loaded on staging | — |
| L-5.2 | Alerts to event managers by email and chat (E12.S3) | READY (Mailpit and a fake webhook) | `tests/db/test_alerts_demo.py`; seen in the pilot (`quota_80`, `quota_100`, `token_many_networks`) | G-5, G-30 |
| L-5.3 | Alertmanager receivers (email and/or Slack) and Sentry | BLOCKED-ON-OWNER | Staging's alerts notify nobody today. Production `20-cluster` refuses to apply without a receiver | G-10 |
| L-5.4 | Route `audience=event-managers` alerts to on-call only | BLOCKED-ON-OWNER (with G-10) | | G-30 |
| L-5.5 | Who is on call: a named person per event with cluster access and the runbook's platform side | BLOCKED-ON-OWNER | Runbook [Who does what](../runbook/README.md#who-does-what) | G-10 |
| L-5.6 | A sustained upstream outage reaches admins and on-call (retro P-7) | BLOCKED-ON-OWNER (needs receivers) | Covered by `tests/db/test_alerts_demo.py`; not seen in the pilot | G-10 |

## 6. Security

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-6.1 | Threat model and isolation suite (E14.S1) | READY | [threat-model.md](../security/threat-model.md); `just isolation` | — |
| L-6.2 | Pre-pilot adversarial review: every fix-before-pilot finding fixed with a failing-first test or accepted with a reason | READY | [pre-pilot-review.md, Final dispositions](../security/pre-pilot-review.md#final-dispositions); security batches 1 and 2 (`eab6808`, `d0fd469`) | — |
| L-6.3 | Isolation suite on DigitalOcean staging and in CI (R-54) | BLOCKED-ON-OWNER (CI needs a self-hosted runner after G-1/G-4). The staging smoke already checks team pods against the platform DB and cache | | G-37, G-43 (7) |
| L-6.4 | Platform DB and cache boundary before production: a separate VPC or cluster for team workloads (staging relies on NetworkPolicy, a public-IP deny list and a drift guard) | BLOCKED-ON-OWNER (new production resources) | [threat-model §8](../security/threat-model.md#8-go-live-items-that-carry-security-weight) | G-44 (2) |
| L-6.5 | Kubernetes API allowlist (`control_plane_allowed_cidrs`) | BLOCKED-ON-OWNER (needs fixed-IP deploys) | | G-4, G-44 (3) |
| L-6.6 | Real-platform checks: Redis CA (R-39), client IPs at Envoy (R-26), sign-in limits at the venue's NAT (R-14), `temp_file_limit` (R-04), real Claude Code on the release candidate (R-53) | BLOCKED-ON-OWNER | | G-39, G-43 |
| L-6.7 | GitHub plan and repo hardening (F-03, R-08, R-09): org base permission none, one App and org per environment | BLOCKED-ON-OWNER | | G-8, G-43 (10) |
| L-6.8 | Accepted residuals for the pilot: F-10, F-12, F-13, F-14, F-16, R-20 (a single-event manager can raise `max_teams`), R-36 (no key rotation during the pilot), the single Creator signing key | READY (accepted, recorded) | [pre-pilot-review.md, Final dispositions](../security/pre-pilot-review.md#final-dispositions) | — |

## 7. Accessibility

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-7.1 | WCAG 2.1 AA on the key flows: axe clean in both themes on desktop and phone; keyboard-only and accessibility-tree suites | READY | [audit-E11.S3.md](../accessibility/audit-E11.S3.md); `frontend/e2e/a11y-flows.spec.ts`, `keyboard.spec.ts`, `screen-reader.spec.ts` | — |
| L-7.2 | VoiceOver pass by a person on macOS Safari and iPhone (about 1 hour); judge F-10 and F-12 | BLOCKED-ON-OWNER (a person) | Script in the audit | G-42 |

## 8. Data and privacy

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-8.1 | Retention jobs, member export and delete with a pseudonymised audit (E14.S5) | READY | [privacy/README.md](../../backend/src/pathcreators/privacy/README.md); `tests/db/test_privacy.py`, `test_privacy_retention.py`, `test_privacy_audit_guard.py` | — |
| L-8.2 | Close policy: copies, repos and timers after an event (E13.S2) | READY (local) | `tests/db/test_team_close_demo.py`; M-9 in the pilot | — |
| L-8.3 | Close copies' folder on staging and production (`PATHCREATORS_TEAM_CLOSE_DUMP_DIR`) | BLOCKED-ON-OWNER (a volume or object storage) | Unset on staging: the worker logs `team_close.staging_cleanup_failed` | G-32, G-44 (4) |
| L-8.4 | Retention periods ("TBD with FaithTech", NFR-11) and the privacy notice's keep periods (apps 14 days, databases and repos 30) | BLOCKED-ON-OWNER (FaithTech decision) | Defaults in the privacy README | G-32 |

## 9. The pilot

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-9.1 | Simulated pilot: every exit criterion met, M-1 … M-9 on target (with the technicalities in the retro) | READY | [retro.md](../pilot/retro.md), `docs/pilot/results/pilot-20261130-095514.md` | — |
| L-9.2 | Retro fix list agreed; P-1 shipped | READY | [retro §4](../pilot/retro.md#4-fix-list) | — |
| L-9.3 | The real pilot with people: a recruited team, consent, observers, real laptops for M-2, M-9 on a real clock | BLOCKED-ON-OWNER | [plan §10](../pilot/plan.md), [retro §7](../pilot/retro.md#7-what-the-pilot-with-real-people-still-needs) | G-45 |

## 10. DNS and domain

| # | Item | Status | Evidence | Go-live |
| --- | --- | --- | --- | --- |
| L-10.1 | Staging domain with DNS-01 wildcard certificates | READY | `staging.pathcreators.estephanbe.com` (L-0.1, L-0.5) | G-44 |
| L-10.2 | Production domain (D-13 default `pathcreators.faithtech.com`) delegated to DigitalOcean, with the per-event `*.<event>.apps.<zone>` names | BLOCKED-ON-OWNER (FaithTech DNS) | | G-3 |
| L-10.3 | Scoped DNS-01 token on staging and production | BLOCKED-ON-OWNER | | G-3, G-44 (1) |
| L-10.4 | When the real staging domain arrives: swap `dns_zone`, then remove the three NS records in Cloudflare | BLOCKED-ON-OWNER | | G-44 (6) |

## Sign-off

**Orchestrator**

I checked every line above against the repository and the live staging endpoints on the date
below. Every line is READY with evidence or BLOCKED-ON-OWNER with its go-live row. Real
DigitalOcean staging is live and verified. **Production is not live**: it waits for the owner's
accounts, domain and people, in the order in [go-live.md](go-live.md#order-to-go-live).

| Name | Role | Date | Decision |
| --- | --- | --- | --- |
| Claude (orchestrator, ADR-011) | Orchestrator | 2026-11-30 | E15.S3 done-locally: checklist complete, staging verified as the production stand-in |

**Owner**

Sign when the BLOCKED-ON-OWNER lines your first production event needs are done.

| Name | Role | Date | Decision |
| --- | --- | --- | --- |
| | Owner | | |
