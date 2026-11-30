# E15 — Pilot and launch

| | |
| --- | --- |
| **Outcome** | Event staff run an event from the runbook, a real team completes the full journey, and launch is signed off. |
| **Why in this order** | The whole running story, proven with real people. |
| **Requirements** | M-1 … M-9, W9, W10 |
| **Depends on** | All epics |
| **Size** | 3 stories · 6 tasks · 8.5 ideal days |
| **Sprints** | S6, S7 |

## The running story

> A mixed-skill pilot team registers, prepares, builds with Claude, ships an app, and closes. The event manager runs it from the runbook. The pilot metrics are measured, fixes are shipped, and PathCreators launches at its first event.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E15.S1 — Event staff can run an event from the runbook

> **As a** event manager, **I want** a runbook for the whole event, **so that** I can run an event without the engineers.

**Sprint:** S6 · **Delivers:** W9 · **Estimate:** 2d

**Depends on:** E12.S3, E13.S2 · **Zones:** docs-runbook

**Acceptance criteria**

- The runbook covers setup, readiness checks, invite chasing, the support playbook, the gateway-outage procedure and close-out
- Rehearsed once on staging

**Demo:** A staging rehearsal led by the event manager.

**Tasks**

- [x] **E15.S1.T1** Write the runbook · 1.5d · deps: —
- [x] **E15.S1.T2** Staging rehearsal · 0.5d · deps: E15.S1.T1

### E15.S2 — A real team completes the full journey

> **As a** FaithTech, **I want** one real team through registration → close, **so that** we launch on evidence.

**Sprint:** S7 · **Delivers:** W10, M-1 … M-9 · **Estimate:** 5.5d

**Depends on:** E09.S2, E12.S4 · **Zones:** —

**Acceptance criteria**

- Pilot plan with a mixed-skill team, schedule and observers
- Pilot run end to end with the metrics M-1 … M-9 recorded
- Retro held. Fixes shipped or deferred by agreement.

**Demo:** Pilot metrics review.

**Tasks**

- [x] **E15.S2.T1** Pilot plan: recruit a team, schedule, measures, observers · 0.5d · deps: —
- [~] **E15.S2.T2** Run the pilot · 2d · deps: E15.S2.T1, E11.S3.T1, E14.S6.T1, E15.S1.T2
- [~] **E15.S2.T3** Retro, fix list, ship fixes · 3d · deps: E15.S2.T2

### E15.S3 — We launch

> **As a** FaithTech, **I want** a signed-off launch, **so that** the first real event runs on PathCreators.

**Sprint:** S7 · **Delivers:** M4 · **Estimate:** 1d

**Depends on:** E15.S2 · **Zones:** —

**Acceptance criteria**

- Launch checklist (capacity, credentials, signing, runbook, on-call) signed off
- Production live

**Demo:** Go-live.

**Tasks**

- [ ] **E15.S3.T1** Launch readiness checklist and go-live · 1d · deps: —
