# E05 — Teams arrive prepared

| | |
| --- | --- |
| **Outcome** | Organisers know every team's skill mix, devices and GitHub usernames before the event, and approve teams. Approval kicks off provisioning. |
| **Why in this order** | GitHub usernames gate repo creation (E07), and approval gates tokens and environments (E06, E07). |
| **Requirements** | INT-01 … INT-05, D-11, G-3, M-4 |
| **Depends on** | E04 |
| **Size** | 4 stories · 10 tasks · 10 ideal days |
| **Sprints** | S2 |

## The running story

> Each member fills a short intake with their skill level, roles, device and, for builders, a validated GitHub username. Members who haven't finished get reminders. The event manager sees the whole picture on one summary screen and approves the team, which emits the "team approved" event that later stories react to.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E05.S1 — I complete my intake

> **As a** participant, **I want** a short intake about my skills, roles, device and needs, **so that** organisers can prepare for me.

**Sprint:** S2 · **Delivers:** INT-01, INT-03 · **Estimate:** 3d

**Depends on:** E04.S3 · **Zones:** domain-intake, fe-intake

**Acceptance criteria**

- Skill level, roles, device/OS and needs are saved per member and editable until the event starts
- The leader adds the project summary
- Unsupported OS choices (D-12) are flagged to the member

**Demo:** A member completes the wizard on a phone.

**Tasks**

- [x] **E05.S1.T1** Intake model + API (member intake, team project summary) · 1d · deps: —
- [x] **E05.S1.T2** Frontend: intake wizard (multi-step, save-as-you-go) · 2d · deps: E05.S1.T1

### E05.S2 — I give my GitHub username

> **As a** builder, **I want** to add my GitHub username, with help if I don't have an account, **so that** I can be invited to my team's repository.

**Sprint:** S2 · **Delivers:** INT-02, M-4 · **Estimate:** 1.5d

**Depends on:** E05.S1 · **Zones:** domain-intake, fe-intake, int-github

**Acceptance criteria**

- Required for builders, optional for participants
- Validated against GitHub. The stable user ID is stored, so renames are handled.
- An invalid username blocks the step with a clear message
- A "create a free account" link and a short "why we need this"

**Demo:** Enter a non-existent username (error), then a real one (saved, with avatar shown).

**Tasks**

- [~] **E05.S2.T1** GitHub username validation via the GitHub API; store username + user ID; rename handling · 1d · deps: —
- [ ] **E05.S2.T2** Frontend: GitHub step in the wizard with help copy from the voice guide · 0.5d · deps: E05.S2.T1

### E05.S3 — The event manager knows who is coming

> **As a** event manager, **I want** a summary of every team's intake and automatic reminders, **so that** I can prepare support and chase gaps.

**Sprint:** S2 · **Delivers:** INT-04, INT-05 · **Estimate:** 4d

**Depends on:** E05.S2 · **Zones:** be-jobs, fe-console-shell, be-outbox

**Acceptance criteria**

- The summary per event and team shows skill mix, builders vs. participants, device/OS mix, missing GitHub usernames and incomplete intakes
- Reminders go out at T-7 / T-2 days (configurable), calling out missing usernames
- Background jobs retry on failure

**Demo:** The summary screen flags a team missing a username. Trigger the reminder job and see the email in Mailpit.

**Tasks**

- [ ] **E05.S3.T1** Background jobs: Procrastinate worker entrypoint, retries with backoff, periodic tasks · 1d · deps: —
- [ ] **E05.S3.T2** Intake summary API · 0.5d · deps: —
- [ ] **E05.S3.T3** Frontend: event intake summary (the first console screen) · 1.5d · deps: E05.S3.T2
- [ ] **E05.S3.T4** Reminder job (T-7 / T-2, configurable) · 1d · deps: E05.S3.T1

### E05.S4 — The event manager approves teams

> **As a** event manager, **I want** to approve or reject teams, or let them auto-approve, **so that** only real teams get resources.

**Sprint:** S2 · **Delivers:** D-11, phase 4 · **Estimate:** 1.5d

**Depends on:** E04.S3 · **Zones:** domain-teams, fe-events

**Acceptance criteria**

- Manual approve/reject with a reason
- Per-event auto-approve setting up to max teams
- Approval emits a `team.approved` domain event (consumed by E06/E07)
- Audited

**Demo:** Approve a team and see the `team.approved` event in the job log.

**Tasks**

- [x] **E05.S4.T1** Approval API (manual + auto-approve setting) emitting `team.approved` · 1d · deps: —
- [x] **E05.S4.T2** Frontend: approve/reject on the event's team list · 0.5d · deps: E05.S4.T1
