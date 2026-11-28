# E02 — Proven foundations (validation)

| | |
| --- | --- |
| **Outcome** | Every vendor and architecture assumption (A-1 … A-7) and the blocking decisions are answered in accepted ADRs before the real build depends on them. |
| **Why in this order** | The gateway, Mobbin, GitHub and cluster designs all rest on vendor answers that take time. They run alongside the skeleton. |
| **Requirements** | A-1 … A-7, D-01, D-02, D-03, D-07, D-08, D-14 |
| **Depends on** | E01.S1 |
| **Size** | 5 stories · 12 tasks · 15.5 ideal days |
| **Sprints** | S0, S1 |

## The running story

> By the end of Sprint 1, the team has seen Claude Code answer through a spike gateway, a Mobbin call made with one org account, a repo created and a user invited by a GitHub App, and a sample app live in a team namespace with its own database. Anthropic, Mobbin, Pathfinder and Miro have answered in writing, and the requirements doc reflects it.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E02.S1 — We know builders can use Claude through our gateway

> **As a** product owner, **I want** proof that Claude Code works through a PathCreators gateway on a permitted upstream, **so that** we commit to the core architecture with confidence.

**Sprint:** S0 · **Delivers:** A-1, A-2, A-8, A-9, D-01 · **Estimate:** 6.5d

**Depends on:** E01.S1.T1 · **Zones:** —

**Acceptance criteria**

- Anthropic has confirmed in writing which upstreams (D-01) may back a multi-user gateway: subscription seats, API key pool, cloud Claude
- Claude Code with `ANTHROPIC_BASE_URL` + a token helper streams responses, runs tools and survives a long session through the spike gateway
- Custom proxy vs. LiteLLM compared
- The provider pool is proven: an Anthropic API key pool, cloud-provider Claude, and one non-Claude provider through translation each run a scripted Claude Code build task. Capability results recorded.
- Claude Code can be branded by a wrapper through supported extension points (plugin, status line, output style, hooks, commands) within its terms
- ADR-001 (upstream mix), ADR-002 (gateway approach), ADR-008 (provider pool + translation) and ADR-009 (Creator branding approach) accepted

**Demo:** A laptop with no Anthropic login runs a branded spike launcher. Claude Code writes a file through the spike gateway, then again after the primary upstream is switched off.

**Tasks**

- [ ] **E02.S1.T1** Anthropic: confirm terms for a multi-user gateway, set up the Console org + PathCreators workspace + spend limit, ask about non-profit/event credits → ADR-001 · 1d · deps: —
  - Send the questions on day 1 of Sprint 0.
- [ ] **E02.S1.T2** Spike gateway + Claude Code: streaming, tool use, long sessions, error display; compare with LiteLLM → ADR-002 · 2d · deps: E02.S1.T1
- [ ] **E02.S1.T3** Provider pool spike: Anthropic API key pool, cloud-provider Claude, one non-Claude provider via translation; scripted Claude Code build task per provider; failover → ADR-008 · 2d · deps: E02.S1.T2
- [ ] **E02.S1.T4** Creator branding spike: a wrapper launches Claude Code with a plugin (skill, command, status line, output style, session hook); terms/attribution check → ADR-009 · 1.5d · deps: E02.S1.T2

### E02.S2 — We know Mobbin can be shared from one organisation account

> **As a** product owner, **I want** Mobbin's written agreement and a working call through a gateway, **so that** the design gateway (C-10) is safe to build.

**Sprint:** S0 · **Delivers:** A-3, D-02, C-10 · **Estimate:** 1.5d

**Depends on:** E01.S1.T1 · **Zones:** —

**Acceptance criteria**

- Mobbin has confirmed distribution of one org account via a FaithTech gateway, with limits and caching rules
- A spike fetches inspiration results with the org credential server-side
- ADR-003 accepted. If refused, the fallback from requirements §14 is chosen.

**Demo:** A spike script returns Mobbin results for "onboarding screens" with the credential held server-side.

**Tasks**

- [ ] **E02.S2.T1** Mobbin: written confirmation of org-account distribution, API/MCP availability, limits, caching → ADR-003 · 1d · deps: —
  - Send on day 1 of Sprint 0.
- [ ] **E02.S2.T2** Spike: call Mobbin with the org account from a minimal server-side MCP tool · 0.5d · deps: E02.S2.T1

### E02.S3 — We know a team can get a repo and a live app

> **As a** product owner, **I want** proof of the repo → pipeline → namespace → database path, **so that** the shipping epic (E07) is built on known ground.

**Sprint:** S1 · **Delivers:** A-4, A-5, D-07, D-08, D-14 · **Estimate:** 4.5d

**Depends on:** E01.S2 · **Zones:** —

**Acceptance criteria**

- A GitHub App creates a repo from a template in a sandbox org and invites an outside collaborator by username. The accept webhook arrives. Private-repo collaborator limits are known.
- A sample app deploys via GitHub Actions into a quota-limited, network-isolated namespace with wildcard TLS and its own Postgres DB
- Cost per team is estimated
- ADR-004 (GitHub) and ADR-005 (cluster + DB) accepted

**Demo:** Open `hello.<team>.<event>.apps…` and see a page that reads from its own database.

**Tasks**

- [ ] **E02.S3.T1** GitHub App spike: template repo creation, invite by username, accept webhook, collaborator limits → ADR-004 · 1.5d · deps: —
- [ ] **E02.S3.T2** Cluster + DB spike: namespace with quota + network policy, GitHub Actions deploy, wildcard TLS, per-team DB, cost per team → ADR-005 · 3d · deps: E02.S3.T1

### E02.S4 — We know how users sign in, brainstorm, and trust the installer

> **As a** product owner, **I want** answers from Pathfinder and Miro, and code-signing in motion, **so that** sign-in, boards and installer trust aren't surprises later.

**Sprint:** S0 · **Delivers:** A-6, A-7, D-03 · **Estimate:** 2.5d

**Depends on:** E01.S1.T1 · **Zones:** —

**Acceptance criteria**

- The Pathfinder team has confirmed an OIDC/OAuth option (or the fallback is chosen) → ADR-006
- Miro board-per-team via API and editing without accounts confirmed (or the fallback is chosen) → ADR-007
- Apple Developer and Windows code-signing certificates ordered

**Demo:** ADR-006 and ADR-007 reviewed in the sprint demo.

**Tasks**

- [ ] **E02.S4.T1** Pathfinder auth discovery with the Pathfinder team: OIDC/OAuth, user identifiers, navigation linking → ADR-006 · 1d · deps: —
  - Fallback if there's no OIDC: PathCreators email magic-link accounts, linked to Pathfinder later.
- [ ] **E02.S4.T2** Miro: board-per-team via API from a template, editing without accounts, plan/cost → ADR-007 · 1d · deps: —
- [ ] **E02.S4.T3** Order the Apple Developer (notarisation) and Windows code-signing certificates · 0.5d · deps: —
  - Lead time can be weeks.

### E02.S5 — Go / no-go on the architecture (M0)

> **As a** FaithTech product owner, **I want** a single decision point with all spike results, **so that** the build proceeds on agreed foundations.

**Sprint:** S1 · **Delivers:** M0 · **Estimate:** 0.5d

**Depends on:** E02.S1, E02.S2, E02.S3, E02.S4 · **Zones:** docs-requirements

**Acceptance criteria**

- ADR-001 … ADR-007 accepted
- requirements-v2 decisions, assumptions and risks updated
- Go/no-go recorded

**Demo:** M0 review meeting.

**Tasks**

- [ ] **E02.S5.T1** M0 review: go/no-go, update requirements-v2 (decisions, assumptions, risks) · 0.5d · deps: —
