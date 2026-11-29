# E11 — One place to start and get help

| | |
| --- | --- |
| **Outcome** | Every participant's team page says exactly what to do next, explains each tool's purpose, and gets them help fast. |
| **Why in this order** | By now every capability exists. This epic turns the team page into a guided journey, ahead of event-scale work. |
| **Requirements** | TBX-01 … TBX-05, NFR-08, NFR-10 |
| **Depends on** | E06, E07, E08 |
| **Size** | 3 stories · 6 tasks · 7 ideal days |
| **Sprints** | S5, S6 |

## The running story

> A participant opens the team page and sees a checklist: intake ✓, GitHub username ✓, repository ✓, invite pending, installer not run. Each item links to the fix. A plain-language quick-start explains what each tool is for and why. When Maya gets stuck, **Get help** sends her `doctor` report to the event manager's inbox.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E11.S1 — My team page tells me what to do next

> **As a** participant, **I want** one page with a checklist and a plain-language quick-start, **so that** I always know my next step.

**Sprint:** S5 · **Delivers:** TBX-01, TBX-03, TBX-05 · **Estimate:** 4d

**Depends on:** E07.S3, E07.S4, E08.S1 · **Zones:** fe-team-page-shell

**Acceptance criteria**

- One page with members/roles, environment status, repo, invites, app URL, Miro, inspiration, quotas, quick-start
- A live readiness checklist (intake, usernames, repo, invites, installer)
- The quick-start explains each tool's purpose for someone who has never built, written to the voice guide

**Demo:** A brand-new participant follows the checklist unaided in a usability test.

**Tasks**

- [ ] **E11.S1.T1** Team page consolidation and layout across all sections · 1.5d · deps: —
- [ ] **E11.S1.T2** Readiness checklist with live status · 1d · deps: E11.S1.T1
- [ ] **E11.S1.T3** Quick-start content (purpose of each tool) to the voice guide · 1.5d · deps: —

### E11.S2 — I can get help when I'm stuck

> **As a** builder, **I want** to ask for help with my diagnostics attached, **so that** staff can fix my problem quickly.

**Sprint:** S5 · **Delivers:** TBX-04, INS-10 · **Estimate:** 2d

**Depends on:** E06.S5 · **Zones:** fe-console-shell

**Acceptance criteria**

- **Get help** sends the team context and, optionally, the `doctor` report
- The event manager has an inbox with assignment and status

**Demo:** `creator doctor --send` → the request appears in the console inbox.

**Tasks**

- [x] **E11.S2.T1** Help request API + Get help UI + `doctor --send` · 1d · deps: —
- [x] **E11.S2.T2** Console help inbox (assign, status) · 1d · deps: E11.S2.T1

### E11.S3 — Everyone can use it

> **As a** participant with accessibility needs, **I want** PathCreators to work with keyboard and screen reader, **so that** I'm not excluded.

**Sprint:** S6 · **Delivers:** NFR-10 · **Estimate:** 1d

**Depends on:** E11.S1, E11.S2 · **Zones:** fe-shell, fe-components, fe-team-page-shell, fe-intake, fe-events, fe-console-shell

**Acceptance criteria**

- axe shows no violations
- Manual keyboard and screen-reader pass on key flows (sign-in, join, intake, team page)

**Demo:** Complete the intake by keyboard only with VoiceOver.

**Tasks**

- [ ] **E11.S3.T1** Accessibility audit and fixes on key flows · 1d · deps: —
