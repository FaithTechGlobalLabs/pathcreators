# E14 — Safe and reliable at event scale

| | |
| --- | --- |
| **Outcome** | PathCreators meets the security, reliability and observability NFRs under realistic load, and the installer is trusted on every supported OS. |
| **Why in this order** | Hardening the complete system before the pilot (M3), when real people and money are involved. |
| **Requirements** | NFR-01 … NFR-13, GW-06, INS-09, INS-11, D-12 |
| **Depends on** | E06 … E13 |
| **Size** | 6 stories · 10 tasks · 15 ideal days |
| **Sprints** | S6 |

## The running story

> A load test of 50 teams hammering the gateway shows fair sharing and under 100 ms overhead. The isolation suite proves no team can reach another. Dashboards and Sentry show the system's health. Signed installers run cleanly on macOS, Windows and Ubuntu. An adversarial review finds nothing unresolved.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E14.S1 — Teams can't reach each other

> **As a** FaithTech, **I want** proof that teams are isolated at every layer, **so that** one team's mistake or misuse never affects another.

**Sprint:** S6 · **Delivers:** NFR-01 … NFR-04 · **Estimate:** 3d

**Depends on:** E07.S6 · **Zones:** —

**Acceptance criteria**

- A threat model covers gateways, installer, GitHub App, cluster and DBs
- The isolation suite (cross-namespace, cross-DB, cross-repo, cross-team token) passes in CI against staging

**Demo:** Isolation suite run in the sprint demo.

**Tasks**

- [x] **E14.S1.T1** Threat model and security review · 1.5d · deps: —
- [x] **E14.S1.T2** Isolation test suite · 1.5d · deps: E14.S1.T1, E10.S2.T2

### E14.S2 — The gateway stays fast under event load

> **As a** builder, **I want** Claude to stay responsive when every team is building, **so that** the event doesn't stall.

**Sprint:** S6 · **Delivers:** GW-06, NFR-05, NFR-06 · **Estimate:** 3d

**Depends on:** E06.S4, E06.S7 · **Zones:** helm-platform, gateway-proxy

**Acceptance criteria**

- The gateway runs with ≥ 2 replicas, a PodDisruptionBudget and graceful stream draining
- Upstream failover holds under load
- A k6 load test at the D-04 scale shows fairness and ≤ 100 ms added latency

**Demo:** k6 report plus a rolling restart during load with no dropped streams.

**Tasks**

- [x] **E14.S2.T1** Gateway HA: replicas, PDB, readiness gates, graceful draining · 1d · deps: —
- [x] **E14.S2.T2** k6 load test + tuning · 2d · deps: E14.S2.T1

### E14.S3 — We see problems before teams do

> **As a** on-call engineer, **I want** metrics, dashboards, error tracking and uptime checks, **so that** I find issues before participants report them.

**Sprint:** S6 · **Delivers:** NFR-05, NFR-12 · **Estimate:** 2d

**Depends on:** E01.S2 · **Zones:** helm-platform, infra-tf

**Acceptance criteria**

- Prometheus metrics and Grafana dashboards (gateway, jobs, cluster), Sentry, uptime checks, SLO alerts

**Demo:** Kill a gateway pod and watch the dashboard and alert react.

**Tasks**

- [x] **E14.S3.T1** Metrics, dashboards, Sentry, uptime checks, SLO alerts · 2d · deps: —

### E14.S4 — Creator is trusted on every supported OS

> **As a** builder, **I want** Creator to install and run without security warnings on my laptop, **so that** I'm not scared off before I start.

**Sprint:** S6 · **Delivers:** INS-09, INS-11, NFR-09, D-12 · **Estimate:** 5d

**Depends on:** E02.S4, E06.S6 · **Zones:** ci

**Acceptance criteria**

- GoReleaser release with RSA-signed `SHA256SUMS` (the installers verify it); macOS notarisation and Windows signing run automatically when their secrets exist (optional at launch, docs/vendor/code-signing.md)
- Device matrix passed: macOS 13+, Windows 10/11, Ubuntu 22.04+ (no admin where possible)
- Scheduled compatibility check: Creator + plugin against the latest Claude Code release

**Demo:** The scripted one-liners install and verify on Linux and in a PowerShell container locally. A fresh Windows 11 / macOS VM run (no SmartScreen or Gatekeeper prompt for the scripted install) is a go-live check.

**Tasks**

- [x] **E14.S4.T1** Release pipeline with signing and notarisation · 2d · deps: E02.S4.T3
- [x] **E14.S4.T2** Device test matrix and fixes · 2d · deps: E14.S4.T1
- [x] **E14.S4.T3** Scheduled compatibility smoke test: Creator + plugin vs. the latest Claude Code release · 1d · deps: E14.S4.T1

### E14.S5 — Personal data is handled responsibly

> **As a** participant, **I want** my data kept only as long as needed, exportable and deletable, **so that** I can trust FaithTech with it.

**Sprint:** S6 · **Delivers:** NFR-11 · **Estimate:** 1d

**Depends on:** E05.S3 · **Zones:** —

**Acceptance criteria**

- Retention jobs for intake and usage
- Member data export and delete

**Demo:** Export and delete a test member's data.

**Tasks**

- [x] **E14.S5.T1** Retention jobs + export/delete · 1d · deps: —

### E14.S6 — Pre-pilot adversarial review

> **As a** FaithTech, **I want** an independent adversarial review before real users, **so that** we pilot with known risk.

**Sprint:** S6 · **Delivers:** M3 · **Estimate:** 1d

**Depends on:** E14.S1, E14.S2, E14.S3, E14.S4, E14.S5 · **Zones:** —

**Acceptance criteria**

- Security, performance, standards and test-coverage review completed
- Findings fixed or explicitly accepted

**Demo:** Review report with dispositions.

**Tasks**

- [x] **E14.S6.T1** Adversarial review and fixes · 1d · deps: —
