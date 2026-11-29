# E12 — Run the event from one screen

| | |
| --- | --- |
| **Outcome** | Event managers see every team's readiness and usage on one screen, act on any team, and hear about problems first. Admins manage models, prices and capacity. |
| **Why in this order** | Running many teams at once (M2) needs operations tooling on top of the single-team path. |
| **Requirements** | OPS-01 … OPS-04, GW-11, NFR-04 |
| **Depends on** | E05 … E07, E10 |
| **Size** | 4 stories · 7 tasks · 11 ideal days |
| **Sprints** | S5, S6 |

## The running story

> On event morning, the manager's overview shows 30 teams. Two are missing invites and one deploy is failing. They resend invites, retry a namespace and lift a quota from the same screen, and every action lands in the audit log. An alert arrives when a team hits 80% of its budget, and another flags a token used from many IPs at once.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E12.S1 — I see every team's readiness and usage

> **As a** event manager, **I want** one overview of all teams, **so that** I spot who needs help before build time.

**Sprint:** S5 · **Delivers:** OPS-01 · **Estimate:** 3d

**Depends on:** E05.S3, E06.S3, E07.S4 · **Zones:** fe-console-shell

**Acceptance criteria**

- The overview columns follow OPS-01 (members, intake, usernames, provisioning, repo, invites, onboarded builders, AI/design usage, last deploy, spend, help requests)
- Filters
- Loads in < 3 s for 50 teams

**Demo:** A seeded 50-team event loads in under 3 s, filtered to "needs attention".

**Tasks**

- [x] **E12.S1.T1** Overview API with aggregated per-team status (performance-tested at 50 teams) · 1.5d · deps: —
- [x] **E12.S1.T2** Frontend overview table with filters · 1.5d · deps: E12.S1.T1

### E12.S2 — I can act on any team

> **As a** event manager, **I want** every per-team action on hand, with confirmations and a full audit trail, **so that** I resolve issues without engineers.

**Sprint:** S5 · **Delivers:** OPS-02, OPS-03 · **Estimate:** 3d

**Depends on:** E04.S2, E12.S1 · **Zones:** fe-console-shell

**Acceptance criteria**

- Approve, provision/retry, create repo on the team's behalf, resend invites, suspend/restore, adjust quotas, close — with confirmations
- An audit log viewer filtered by event, team and actor

**Demo:** Lift a team's quota and suspend a builder, then find both in the audit log.

**Tasks**

- [~] **E12.S2.T1** Per-team action bar with confirmations (reusing story APIs) · 2d · deps: —
- [ ] **E12.S2.T2** Audit log viewer · 1d · deps: —

### E12.S3 — Problems reach me before teams notice

> **As a** event manager, **I want** alerts for failures, budgets and misuse, **so that** I act before the build stalls.

**Sprint:** S6 · **Delivers:** OPS-04, NFR-04 · **Estimate:** 2.5d

**Depends on:** E06.S3, E12.S1 · **Zones:** —

**Acceptance criteria**

- Alerts (email + optional chat webhook) for provisioning/repo failures, 80%/100% quota or cap, upstream near limit, gateway errors
- Token anomaly flags (one token from many IPs, bursts) on the console

**Demo:** Simulate a team at 80% and a token used from 3 IPs, and both alerts arrive.

**Tasks**

- [x] **E12.S3.T1** Alert rules + delivery (email, chat webhook) · 1.5d · deps: —
- [x] **E12.S3.T2** Builder-token anomaly detection + console flag · 1d · deps: —

### E12.S4 — Admins manage providers, models, prices and credentials

> **As a** FaithTech admin, **I want** to manage the upstream pool, routing policies, model allow-list, prices and credential rotation, **so that** capacity and cost settings are data, not deploys.

**Sprint:** S6 · **Delivers:** GW-11, GW-12, GW-13, NFR-01, NFR-07 · **Estimate:** 2.5d

**Depends on:** E06.S7 · **Zones:** be-credentials, be-pricing, gateway-providers

**Acceptance criteria**

- Admin screens for the upstream pool (add/disable providers and keys), routing policy per event, model allow-list/default, price tables, capacity settings
- Credential rotation (write-only)

**Demo:** Rotate the upstream credential mid-session. Builders don't notice.

**Tasks**

- [x] **E12.S4.T1** Admin screens: upstream pool, routing policies, models, prices, capacity, credential rotation · 2.5d · deps: —
