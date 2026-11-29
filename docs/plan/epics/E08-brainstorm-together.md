# E08 — Brainstorm together (Miro)

| | |
| --- | --- |
| **Outcome** | Each team has its own Miro board on its team page, editable without a Miro account. |
| **Why in this order** | Small and independent. It lands with the single-team path, so pilots can brainstorm from day one. |
| **Requirements** | BRN-01, BRN-02, D-03, A-6 |
| **Depends on** | E07.S1, E02.S4 (ADR-007) |
| **Size** | 1 stories · 2 tasks · 2.5 ideal days |
| **Sprints** | S4 |

## The running story

> When the team is approved, a board is created from the FaithTech template (or a frame on the shared board, per ADR-007) and embedded on the team page. Participants who never touch a terminal start mapping ideas straight away.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E08.S1 — Each team has its own board

> **As a** participant, **I want** a brainstorming board for my team, one click from the team page, **so that** we can shape ideas together before and while we build.

**Sprint:** S4 · **Delivers:** BRN-01, BRN-02 · **Estimate:** 2.5d

**Depends on:** E02.S4, E07.S1 · **Zones:** —

**Acceptance criteria**

- A board per team (or a frame per team, per ADR-007) is created on approval from a FaithTech template
- It is embedded on the team page and editable without a Miro account (A-6)
- Teams can't see each other's boards

**Demo:** Approve a team, open its page and add a sticky note.

**Tasks**

- [~] **E08.S1.T1** Miro integration per ADR-007: board-per-team reconciler from a template, sharing settings · 2d · deps: —
- [ ] **E08.S1.T2** Embed the board on the team page · 0.5d · deps: E08.S1.T1
