# E09 — Guided from idea to deployed app (FaithTech skill)

| | |
| --- | --- |
| **Outcome** | A versioned FaithTech skill installed by the CLI guides teams from idea to deployed app in the PathCreators environment, in FaithTech's voice and purpose. |
| **Why in this order** | It needs the real template and deploy path (E07) to give accurate guidance, and it must be proven before the pilot. |
| **Requirements** | SKL-01 … SKL-04, INS-04 |
| **Depends on** | E07, E03.S1 |
| **Size** | 2 stories · 6 tasks · 9 ideal days |
| **Sprints** | S4, S6 |

## The running story

> Maya types "I have an idea for a prayer-request app". The FaithTech skill walks her through the purpose, a plan, a first screen, a commit and a deploy, using the team repo layout and pipeline exactly as they are. An experienced builder on the same team gets a shorter path.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E09.S1 — A new builder is guided by the FaithTech skill

> **As a** new builder, **I want** Claude to guide me from idea to a deployed app, **so that** I can build something meaningful even if I've never built before.

**Sprint:** S4 · **Delivers:** SKL-01, SKL-02, SKL-04, INS-04 · **Estimate:** 7d

**Depends on:** E03.S1, E06.S6 · **Zones:** skill, creator-plugin

**Acceptance criteria**

- The skill covers idea → plan → design → build → commit → deploy, adapting to skill level
- Its environment guidance matches the template, pipeline and DB setup
- It is versioned. The event pins a version, which the installer installs.
- `doctor` checks that the skill is present

**Demo:** A new builder follows the skill from the idea prompt to a live change.

**Tasks**

- [x] **E09.S1.T1** Skill outline and pedagogy (new vs. experienced builders), agreed with FaithTech · 1.5d · deps: —
- [x] **E09.S1.T2** Write SKILL.md and supporting files · 3d · deps: E09.S1.T1
- [x] **E09.S1.T3** Environment-specific guidance aligned with the template, pipeline and DB · 1d · deps: E09.S1.T2, E07.S5
- [x] **E09.S1.T4** Versioning: skill bundled in the FaithTech plugin at the event's pinned version, installed by Creator, + `doctor` check · 1.5d · deps: E09.S1.T2

### E09.S2 — The skill is proven and approved

> **As a** FaithTech, **I want** the skill tested with real builders and approved, **so that** it reflects our purpose and actually works.

**Sprint:** S6 · **Delivers:** SKL-01, SKL-03 · **Estimate:** 2d

**Depends on:** E09.S1 · **Zones:** skill

**Acceptance criteria**

- Dry runs with one new and one experienced builder are completed and the skill revised
- FaithTech has signed off the content

**Demo:** Dry-run recordings and the sign-off.

**Tasks**

- [x] **E09.S2.T1** Dry runs with a new and an experienced builder; revise · 1.5d · deps: —
- [x] **E09.S2.T2** FaithTech content review and approval · 0.5d · deps: E09.S2.T1
