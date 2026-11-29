# E10 — Design inspiration & team context in Claude

| | |
| --- | --- |
| **Outcome** | Builders pull Mobbin inspiration through FaithTech's single org account, and Claude knows their team's app, deploys and logs. |
| **Why in this order** | It builds on the gateway core (E06) and the shipping path (E07). The context tools need real deploys and logs. |
| **Requirements** | DES-01 … DES-07, INT-06, GIT-09, HOST-05, INS-05, NFR-13 |
| **Depends on** | E06, E07, E02.S2 (ADR-003) |
| **Size** | 4 stories · 11 tasks · 15.5 ideal days |
| **Sprints** | S5, S7 |

## The running story

> Maya asks Claude for examples of good onboarding screens. Claude queries Mobbin through the design gateway with her builder token, and the team's design quota ticks. When a deploy fails, Claude reads the failing build and recent app logs through the PathCreators MCP and helps fix it.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E10.S1 — I ask Claude for design inspiration

> **As a** builder, **I want** Claude to show me real design inspiration, **so that** our app looks good without me being a designer.

**Sprint:** S5 · **Delivers:** DES-01 … DES-05, DES-07, INS-05, NFR-13 · **Estimate:** 7d

**Depends on:** E02.S2, E06.S3, E06.S5 · **Zones:** gateway-core, gateway-metering

**Acceptance criteria**

- A hosted MCP endpoint (design gateway) authenticates with the builder token and calls Mobbin with the org account
- Design quotas, window checks and metering follow the AI gateway rules
- Licence guardrails (aggregate limits, no disallowed caching) are configured
- The installer registers the MCP. `doctor` checks it.

**Demo:** Ask Claude for checkout-screen inspiration and see the results. Exhaust the design quota and see a clear message.

**Tasks**

- [x] **E10.S1.T1** MCP server (official SDK, Streamable HTTP) in the gateway with builder-token auth · 1.5d · deps: —
- [x] **E10.S1.T2** Mobbin tools via the org account (ADR-003) · 3d · deps: E10.S1.T1
- [x] **E10.S1.T3** Design quotas, window checks, metering · 1d · deps: E10.S1.T2
- [x] **E10.S1.T4** Licence guardrails (aggregate limits, caching rules) · 0.5d · deps: E10.S1.T2
- [x] **E10.S1.T5** Creator registers MCP servers (`claude mcp add-json` with a header helper, so the token is never stored in plain text) + `doctor` check · 1d · deps: E10.S1.T1

### E10.S2 — Claude knows my team's environment

> **As a** builder, **I want** Claude to see our app URL, deploy status and logs, **so that** it can help me fix what's broken.

**Sprint:** S5 · **Delivers:** INT-06, GIT-09, HOST-05 · **Estimate:** 3.5d

**Depends on:** E07.S4, E10.S1 · **Zones:** int-k8s, int-github

**Acceptance criteria**

- PathCreators MCP tools: team profile (from intake), app URL, latest deploy status with failure output, recent app logs
- Recent logs and failed build output are also visible on the team page

**Demo:** Break the build, then ask Claude "why did my deploy fail?" and it answers from the real logs.

**Tasks**

- [~] **E10.S2.T1** Log and build-output retrieval (cluster + GitHub) with per-team scoping · 1d · deps: —
- [~] **E10.S2.T2** PathCreators MCP tools: profile, app URL, deploy status, logs · 2.5d · deps: E10.S2.T1

### E10.S3 — Participants browse inspiration on the team page (Should)

> **As a** participant, **I want** to browse inspiration without a terminal, **so that** designers and storytellers can contribute too.

**Sprint:** S7 · **Delivers:** DES-06 · **Estimate:** 2d

**Depends on:** E10.S1, E11.S1 · **Zones:** —

**Acceptance criteria**

- The team page has a search view through the design gateway, if the licence allows (D-02)

**Demo:** A participant searches "donation flow" on the team page.

**Tasks**

- [x] **E10.S3.T1** Team-page inspiration search through the design gateway · 2d · deps: —

### E10.S4 — Creator commands for inspiration and shipping

> **As a** builder, **I want** `/inspire` and a plain "put it live" request right inside my Creator session, **so that** finding a design and getting it live each take one step.

**Sprint:** S5 · **Delivers:** CRT-04, CRT-03 (deploy status) · **Estimate:** 3d

**Depends on:** E06.S6, E07.S4, E10.S1 · **Zones:** creator-plugin

**Acceptance criteria**

- `/inspire <topic>` pulls examples through the design gateway and suggests how to apply them
- Asking Claude to put a change live ("commit and push my changes"; no `/ship` command, CRT-04) commits, pushes and follows the deploy until it is live, or explains the failure using the PathCreators MCP. The FaithTech skill's shipping guidance uses the deploy-status tool.
- The status line adds the last deploy status and app URL

**Demo:** `/inspire onboarding`, apply a suggestion, say "put it live", and watch the status line turn green with the live URL.

**Tasks**

- [~] **E10.S4.T1** `/inspire` command (design gateway) · 1d · deps: —
- [~] **E10.S4.T2** Put-it-live flow in the skill (commit, push, follow deploy via the PathCreators MCP, explain failures; no `/ship` command) · 1.5d · deps: —
- [~] **E10.S4.T3** Status line: last deploy + app URL · 0.5d · deps: —
