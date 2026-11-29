# E06 — Builders build with Claude on their own devices

| | |
| --- | --- |
| **Outcome** | A builder installs Creator with one command, and `creator` opens a FaithTech-branded Claude Code session on their own laptop. It runs through PathCreators on FaithTech's upstream provider pool, within the team's fair share and event window. |
| **Why in this order** | This is the core value of PathCreators and the riskiest technical path, so it comes as early as possible. |
| **Requirements** | GW-01 … GW-15, INS-01 … INS-03, INS-07, INS-08, INS-10, CRT-01 … CRT-03, CRT-05 … CRT-09, EVT-03, NFR-01, NFR-04 |
| **Depends on** | E05.S4, E02.S1, E01.S2 |
| **Size** | 7 stories · 32 tasks · 48 ideal days |
| **Sprints** | S2, S3, S4 |

## The running story

> Maya, a new builder on an approved team, copies one command from her team page. Creator opens her browser to approve the sign-in and sets up Claude Code. She types `creator`: a FaithTech banner shows her team and time left, and a branded Claude Code session opens in her repo, with her team's budget in the status line. Her first question streams back through the AI gateway, served by whichever upstream in FaithTech's pool the event's policy picks. If that upstream fails, the next one answers. When the event manager closes the window, Creator tells her politely that the event has ended. She can repair or uninstall everything at any time.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E06.S1 — A builder signs in from the terminal

> **As a** builder, **I want** to run one command and approve the sign-in in my browser, **so that** my laptop is linked to my team without passwords.

**Sprint:** S2 · **Delivers:** INS-01, INS-02, INS-09 (checksum), GW-01, TBX-02 · **Estimate:** 7d

**Depends on:** E05.S4 · **Zones:** be-device-auth, cli-core

**Acceptance criteria**

- The team page shows a per-OS install command (builders only)
- The one-liner (`sh` / PowerShell) downloads the CLI and verifies its checksum
- `creator login` runs the device flow, the browser approval page shows the team, and the token is stored in the OS keychain
- Builder tokens are hashed + peppered server-side, scoped to builder + team + event, and revocable

**Demo:** On macOS and Windows: paste the command, approve in the browser, `creator whoami` shows the team.

**Tasks**

- [x] **E06.S1.T1** BuilderToken model; device authorization endpoints (RFC 8628); browser approval page · 2.5d · deps: —
- [x] **E06.S1.T2** Creator `login` / `whoami` / `token`, keychain storage (go-keyring) · 2d · deps: E06.S1.T1
- [x] **E06.S1.T3** Bootstrap one-liners (`sh`, PowerShell) + download endpoint with checksums · 1.5d · deps: E06.S1.T2
- [x] **E06.S1.T4** Frontend: "Install / connect Claude Code" section on the team page, per OS · 1d · deps: E06.S1.T3

### E06.S2 — Claude Code works through PathCreators

> **As a** builder, **I want** Claude Code to just work after setup, **so that** I can build without an Anthropic account or payment.

**Sprint:** S2 · **Delivers:** GW-02 (identity checks), GW-03, GW-04, GW-10, GW-11, INS-03, NFR-01 · **Estimate:** 9.5d

**Depends on:** E01.S2, E02.S1 · **Zones:** be-credentials, gateway-core, gateway-proxy, gateway-providers

Plan change 2026-11-29: the gateway core starts in parallel. T2 waits on E06.S1.T1 + E05.S4.T1, and T4 on E06.S1.T2 (task-level deps).

**Acceptance criteria**

- The installer installs or verifies Claude Code and configures the gateway base URL + `apiKeyHelper` → `creator token`
- Requests stream through the gateway with tool use and long sessions intact
- Upstream credentials come from the encrypted store and never reach devices
- Prompt and response bodies are never logged (tested)
- Only allowed models are served

**Demo:** Maya asks Claude Code to scaffold a page. The response streams. Her config holds no Anthropic credential.

**Tasks**

- [x] **E06.S2.T1** Encrypted org-credential store (envelope encryption, AES-GCM) + write-only admin API/screen · 2d · deps: —
- [x] **E06.S2.T2** Gateway service: separate entrypoint, Redis, access-check pipeline (token → builder → team approved) · 2d · deps: E06.S1.T1, E05.S4.T1
- [x] **E06.S2.T3** Gateway proxy with a provider-adapter interface; first adapter: Anthropic API key pool (SSE passthrough, header handling, model allow-list/mapping); tested with a stub access check until T2 · 3d · deps: E06.S2.T1
- [x] **E06.S2.T4** `creator setup`: install/verify Claude Code and write its settings (base URL, `apiKeyHelper` → `creator token`) · 2d · deps: E06.S2.T3, E06.S1.T2
- [x] **E06.S2.T5** No-content-logging guarantee with tests · 0.5d · deps: E06.S2.T3

### E06.S3 — Each team uses its fair share

> **As a** FaithTech admin, **I want** usage metered and capped per team, with fair sharing, **so that** no team starves another and costs stay predictable.

**Sprint:** S3 · **Delivers:** GW-05, GW-06, GW-09, GW-02 (quota), PROV-01c, D-06 · **Estimate:** 6.5d

**Depends on:** E06.S2 · **Zones:** gateway-core, gateway-proxy, gateway-metering, be-pricing

**Acceptance criteria**

- Usage (cost unit, D-06) is recorded per builder/team/event, including streamed final usage, and visible within 5 min
- Approval creates the team's AI quota from event defaults
- Per-team quota + token-bucket rate limits. Load is spread across upstream credentials.
- An over-quota request returns "team quota reached" inside Claude Code
- The team page and `creator status` show % of budget used

**Demo:** Set a tiny quota, run a few prompts, and watch the bar fill until Claude reports that the quota is reached.

**Tasks**

- [x] **E06.S3.T1** Usage metering from (streamed) responses + model price table · 2d · deps: —
- [x] **E06.S3.T2** Quota reconciler on `team.approved` (event defaults) · 0.5d · deps: —
- [x] **E06.S3.T3** Per-team quotas, token-bucket rate limits, upstream load spreading · 2d · deps: E06.S3.T1
- [x] **E06.S3.T4** Error mapping into messages Claude Code shows (quota, suspended, closed) · 1d · deps: E06.S3.T3
- [x] **E06.S3.T5** Quota API + team page bar + `creator status` · 1d · deps: E06.S3.T3

### E06.S4 — Access follows the event window

> **As a** event manager, **I want** Claude access to open and close with the event, and to suspend anyone instantly, **so that** access is distributed only when intended.

**Sprint:** S3 · **Delivers:** GW-02 (window), GW-07, GW-08, EVT-03 · **Estimate:** 2.5d

**Depends on:** E06.S3 · **Zones:** gateway-core, domain-events, fe-events

**Acceptance criteria**

- Requests outside the window fail with "event closed"
- Close-early and extend apply within 1 min (cache invalidation)
- Suspend/restore of a builder or team applies within 1 min and is audited

**Demo:** Close the window early and watch Maya's next prompt fail politely. Extend it and she continues.

**Tasks**

- [x] **E06.S4.T1** Window checks in the access pipeline with event-driven cache invalidation · 1d · deps: —
- [x] **E06.S4.T2** Close-early / extend window API + controls on the event screen · 0.5d · deps: E06.S4.T1
- [x] **E06.S4.T3** Suspend/restore API + buttons (builder, team) · 1d · deps: E06.S4.T1

### E06.S5 — My setup is safe, repeatable and reversible

> **As a** builder, **I want** to see what the installer changes, repair it, check it and remove it, **so that** I can trust what runs on my own laptop.

**Sprint:** S3 · **Delivers:** INS-07, INS-08, INS-10, NFR-03 · **Estimate:** 4d

**Depends on:** E06.S2 · **Zones:** cli-core

**Acceptance criteria**

- The installer lists planned changes before applying them
- Re-running repairs without duplicating anything
- `doctor` checks sign-in, gateway, quota and Claude config
- `uninstall` / `sign-out` remove all PathCreators config and tokens (Claude Code is kept unless chosen)

**Demo:** Break the config, run `doctor` (it reports the problem), run the installer again (fixed), then `uninstall` (clean).

**Tasks**

- [x] **E06.S5.T1** Plan/preview of changes; `sign-out` and `uninstall` · 1.5d · deps: —
- [x] **E06.S5.T2** Idempotent re-run / repair mode · 1d · deps: E06.S5.T1
- [x] **E06.S5.T3** `doctor` command (extended by later stories for repo and MCP checks) · 1.5d · deps: E06.S5.T2

### E06.S6 — Builders work in Creator, the branded terminal

> **As a** builder, **I want** to type `creator` and land in a FaithTech-branded Claude Code session that knows my team, **so that** it feels like one tool made for me, not a pile of settings.

**Sprint:** S3 · **Delivers:** CRT-01, CRT-02, CRT-03, CRT-05 … CRT-09 · **Estimate:** 7.5d

**Depends on:** E02.S1, E06.S3, E06.S5 · **Zones:** cli-core, creator-plugin

**Acceptance criteria**

- `creator` shows the banner (team, event, window left, quota left) and launches Claude Code in the team repo within 5 s
- Pre-flight on every launch (sign-in, window, quota, gateway, pinned plugin/skill versions, repo) fixes what it can and explains the rest
- Status line inside Claude Code: team · % budget · time left (cached, ≤ 1 request/min)
- The FaithTech plugin ships the output style (FaithTech voice, adjusted by skill level) and session hooks (welcome, purpose reminder)
- `/status` and `/help-me` work inside the session
- `creator update` keeps Creator current. The plugin follows the event's pinned version.
- Plain `claude` still uses the gateway and skill
- "Runs Claude Code" attribution (ADR-009; Anthropic asks for "runs", not "powered by"). Only supported extension points are used.

**Demo:** Maya types `creator`: banner, status line, a FaithTech welcome. `/status` shows the team budget. Plain `claude` also works.

**Tasks**

- [x] **E06.S6.T1** `creator` launcher: banner, pre-flight checks with auto-fix, launch Claude Code in the team repo · 2d · deps: —
- [x] **E06.S6.T2** FaithTech Claude Code plugin: packaging + versioning, output style, session hooks (welcome, purpose reminder) · 2d · deps: —
- [x] **E06.S6.T3** Status line command (team · budget · window), backed by a cached PathCreators API · 1d · deps: E06.S6.T2
- [x] **E06.S6.T4** Plugin commands `/status` and `/help-me` · 1d · deps: E06.S6.T2
- [x] **E06.S6.T5** `creator update`, event version pinning, plain-`claude` parity check · 1d · deps: E06.S6.T1, E06.S6.T2
- [x] **E06.S6.T6** Attribution and terms checklist (CRT-07), privacy note for session metadata (CRT-09) · 0.5d · deps: E06.S6.T1

### E06.S7 — Each request goes to the best available provider

> **As a** FaithTech admin, **I want** the gateway to draw on a pool of upstreams with routing and failover, **so that** capacity, cost and resilience don't depend on one account.

**Sprint:** S4 · **Delivers:** GW-12, GW-13, GW-14, GW-15, C-12, D-01 · **Estimate:** 11d

**Depends on:** E02.S1, E06.S3 · **Zones:** gateway-proxy, gateway-providers, gateway-metering, be-pricing

**Acceptance criteria**

- Upstreams (Anthropic API key pool, cloud Claude, other providers; no subscription seats, ADR-010) and per-event routing policies are data, editable without a deploy
- Load spreads across healthy upstreams in a tier. Failover to the next tier is invisible to the builder.
- Non-Claude providers are served through translation and only when their capability test passes
- Usage and cost are recorded per upstream

**Demo:** Run a session, disable the primary upstream mid-session, and the next answer comes from the fallback. The console shows which upstream served each request.

**Tasks**

- [x] **E06.S7.T1** Upstream + RoutingPolicy model and admin API (write-only credentials) · 1.5d · deps: —
- [x] **E06.S7.T2** Router: tiers, load spreading, health checks, retry-with-failover · 2.5d · deps: E06.S7.T1
- [x] **E06.S7.T3** Cloud-provider Claude adapter (Bedrock / Vertex) · 1.5d · deps: E06.S7.T2
- [x] **E06.S7.T4** Translation adapter for other providers (Anthropic Messages ⇄ provider API, streaming, tool use) + capability tagging · 3d · deps: E06.S7.T2
- [x] **E06.S7.T5** Per-upstream metering and price tables · 1d · deps: E06.S7.T2
- [x] **E06.S7.T6** Fault-injection and capability test suite (scripted Claude Code task per provider) · 1.5d · deps: E06.S7.T3, E06.S7.T4
