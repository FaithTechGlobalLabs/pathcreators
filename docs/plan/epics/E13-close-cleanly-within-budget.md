# E13 — Close the event cleanly, within budget

| | |
| --- | --- |
| **Outcome** | When the event ends, access stops at the gateways, every repo/app/DB follows the close policy, and no team ever exceeds its cap. |
| **Why in this order** | Closing is what lets capacity be redistributed to the next event (G-4). Budget guards must exist before real money is spent at the pilot. |
| **Requirements** | CLS-01 … CLS-04, COST-01 … COST-03, D-10, M-7, M-9 |
| **Depends on** | E06, E07 |
| **Size** | 3 stories · 6 tasks · 8 ideal days |
| **Sprints** | S5, S6 |

## The running story

> At 22:00 the window closes. Claude and Mobbin requests stop and builder tokens are revoked. Teams got reminders at T-24 h and T-1 h. Repos are archived with a transfer offer, apps stay live for 14 days for judging, and DB dumps are offered before the drop. The close report shows every team handled, with no failures.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E13.S1 — Access ends when the event ends

> **As a** FaithTech admin, **I want** all event access to end automatically at close, **so that** nothing lingers on anyone's laptop or our bill.

**Sprint:** S5 · **Delivers:** CLS-01, CLS-03, CLS-04 · **Estimate:** 1.5d

**Depends on:** E04.S3, E06.S4 · **Zones:** gateway-core

**Acceptance criteria**

- The close job cuts AI + design access and revokes builder tokens
- Reminders at T-24 h and T-1 h explain how to keep your work

**Demo:** Close a staging event: prompts fail with "event closed", and the reminders are in Mailpit.

**Tasks**

- [ ] **E13.S1.T1** Close job: gateway cut-off (AI + design), token revocation · 1d · deps: —
- [ ] **E13.S1.T2** Close reminders (T-24 h, T-1 h) · 0.5d · deps: —

### E13.S2 — Team work is kept or retired per policy

> **As a** team leader, **I want** our repo, app and data handled clearly after the event, **so that** we keep what matters and nothing is lost by surprise.

**Sprint:** S6 · **Delivers:** CLS-02, D-10, M-9 · **Estimate:** 4d

**Depends on:** E07.S5, E07.S6, E13.S1 · **Zones:** orchestrator-core, int-github

**Acceptance criteria**

- Policy engine: repo archived with a 30-day transfer offer, app kept 14 days then removed, DB dump offered then dropped after 30 days (all configurable)
- The close report lists per-team outcomes and failures

**Demo:** Close an event, transfer one repo, download a DB dump, and see the clean close report.

**Tasks**

- [ ] **E13.S2.T1** Close policy engine (repo, app, DB timers and actions) · 3d · deps: —
- [ ] **E13.S2.T2** Close report · 1d · deps: E13.S2.T1

### E13.S3 — No team exceeds its budget

> **As a** FaithTech admin, **I want** spend caps validated up front and estimated live, **so that** costs stay predictable.

**Sprint:** S5 · **Delivers:** COST-01 … COST-03, M-7 · **Estimate:** 2.5d

**Depends on:** E06.S3, E07.S1 · **Zones:** domain-events, fe-events

**Acceptance criteria**

- Event setup rejects a fixed per-team cost above the cap (quota, pod size, DB size, CI)
- Teams can't create billable resources beyond what's provisioned
- Spend estimates per team and event (AI, design, hosting, DB, CI) on the console

**Demo:** Try to save an event whose per-team cost exceeds the cap (rejected). View the spend breakdown.

**Tasks**

- [ ] **E13.S3.T1** Cost model + event-setup validation · 1d · deps: —
- [ ] **E13.S3.T2** Spend estimates per team/event on the console · 1.5d · deps: E13.S3.T1
