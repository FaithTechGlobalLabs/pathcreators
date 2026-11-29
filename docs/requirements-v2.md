# PathCreators (FaithTech Toolbox) — Requirements v2

| | |
| --- | --- |
| **Version** | 2.5 |
| **Date** | 2026-11-28 |
| **Source** | [`base-requirements.md`](./base-requirements.md) (brainstorming PRD, @Kristaps, Hackathon team). The base doc is unchanged. |
| **Status** | Architecture accepted at M0 ([ADR-013](./adr/ADR-013-m0-go-no-go.md)). Remaining open details follow the recommendations in §12. |
| **Audience** | Engineering, ops and event staff building and running PathCreators |

> **Changes in 2.5 (M0, 2026-11-29, [ADR-013](./adr/ADR-013-m0-go-no-go.md)):** M0 is **GO**. Assumption outcomes are recorded in §13. The ingress is Envoy Gateway (Gateway API, ADR-012). Teams get repos in a dedicated FaithTech org on GitHub Free (ADR-004). Team isolation is set by ADR-005. EVT-02's capacity maths is clarified.
>
> **Changes in 2.4 (owner decisions, 2026-11-28, [ADR-010](./adr/ADR-010-internal-use-upstreams-and-accounts.md)):**
> - **Internal use only.** PathCreators serves the owner's own people and is not distributed. On that basis the owner approved: an upstream pool of **Anthropic API keys plus other LLM server providers** (no Claude subscription seats, ever), and the **shared Mobbin account** behind the design gateway. The vendor emails are optional, not blocking.
> - **Own accounts.** PathCreators has its own accounts and sign-in (email magic link with a one-time code, [ADR-006](./adr/ADR-006-own-sign-in.md)) behind an identity-provider interface. It does not depend on Pathfinder auth. A-7 is reduced to navigation linking.
>
> **Changes in 2.3:**
> - **Upstream provider pool.** The AI gateway is no longer tied to one Claude subscription. Behind it sits a **pool of upstreams**: an **Anthropic API key pool**, Claude through cloud providers (Bedrock / Vertex), and **other LLM providers** (through a translation layer). A per-event routing policy and failover choose between them (C-12, GW-12 … GW-15, D-01).
> - **Creator, the branded builder terminal app.** Builders run `creator`, a FaithTech-branded wrapper around Claude Code. It sets up the device, then launches Claude Code with FaithTech's banner, status line, commands, skill, MCP servers and tone. It never modifies Claude Code (C-13, `CRT-*`). D-05 is resolved.
>
> **Changes in 2.2:**
> - **Mobbin uses the same distribution model as Claude.** FaithTech holds one Mobbin account for the whole organisation. PathCreators exposes it to teams through a **design gateway** (a hosted MCP endpoint), with per-team limits and an access window, just like the AI gateway.
> - **Repo creation is a team step.** The team clicks **Create repository** on the PathCreators web page. PathCreators creates the repo in the FaithTech GitHub org and invites every team member. To make this possible, the **intake collects each member's GitHub username**.
> - **Open decisions now carry a recommendation.** D-02 (Mobbin) and D-09 (git access) are resolved by the points above.
>
> **Changes in 2.1:**
> - The product is named **PathCreators**, a sub-service of Pathfinder.
> - **AI access is tunnelled to builders' own devices.** The server-side shared session is removed.
> - **Claude access is distributed, not allocated.**
> - **Roles split** into participant (web interface) and builder (also uses Claude Code).
> - **Hosting moves to Kubernetes**, with one pod per team.
> - **Now in scope:** one database per team, GitHub with CI/CD, and an installer on participants' devices.
>
> [Appendix A](#appendix-a--traceability-to-the-base-doc) maps every base-doc item to v2.

---

## Contents

1. [Summary](#1-summary)
2. [Problem and goals](#2-problem-and-goals)
3. [Users and roles](#3-users-and-roles)
4. [Scope](#4-scope)
5. [Solution overview](#5-solution-overview)
6. [End-to-end lifecycle](#6-end-to-end-lifecycle)
7. [Functional requirements](#7-functional-requirements)
8. [Non-functional requirements](#8-non-functional-requirements)
9. [Data model (logical)](#9-data-model-logical)
10. [External integrations](#10-external-integrations)
11. [Delivery plan and workstreams](#11-delivery-plan-and-workstreams)
12. [Open decisions](#12-open-decisions)
13. [Assumptions to validate](#13-assumptions-to-validate)
14. [Risks](#14-risks)
15. [Glossary](#15-glossary)
- [Appendix A — Traceability to the base doc](#appendix-a--traceability-to-the-base-doc)

---

## 1. Summary

**PathCreators** is a new service in the Pathfinder ecosystem (Pathfinder: https://pathfinder.faithtech.com). It gives every team at a FaithTech build a ready-to-use set of tools:

1. **An AI pair-builder.** This is not an AI agent building on a server. PathCreators **tunnels AI access to the team**: each builder runs **Creator**, PathCreators' branded terminal app wrapping Claude Code with the FaithTech skill, on their own device. Their requests go through PathCreators to FaithTech's **pool of AI providers**: an Anthropic API key pool, cloud-provider Claude, or another LLM provider. Builders work, run and commit on their own machines, with no Claude account or payment of their own.
2. **A place to ship.** The team creates its repository in FaithTech's GitHub organisation from the PathCreators web page, and every member is invited automatically. A CI/CD pipeline deploys to the team's own pod on a FaithTech Kubernetes cluster, with a public URL and its own database on a shared database server.
3. **Design inspiration.** Mobbin, from one FaithTech account shared across the organisation and distributed to teams through PathCreators, the same way as Claude.
4. **A brainstorming board.** Miro.

**We are not building new end-user tools.** Claude Code, GitHub, Mobbin and Miro already exist. Creator is a branded wrapper that configures and launches Claude Code, not a replacement for it. Technically, though, PathCreators is a separate platform: the access and distribution layer that registers teams, hands them their tools, meters their use, and closes everything down after the event. It is a new tool *inside the Pathfinder ecosystem*, not a new product competing with the tools it hands out.

## 2. Problem and goals

### 2.1 Problem

People who give up their time to build for God's kingdom lose momentum. There is no single, ready-to-use set of tools set up for them, with clear guidance on how and why to use them.

What makes it worse:

- **Uneven readiness.** Some participants know their tools well, and some have never built anything.
- **Setup friction.** Every tool has its own download, register, pay and activate loop. Repeated across tools and teams, this eats the time meant for building.
- **No preparation data.** Organisers don't know who is coming or what each team needs.

### 2.2 Goals

| ID | Goal |
| --- | --- |
| G-1 | Every builder goes from "joined a team" to "building with Claude on my own device" in minutes, with one installer and no tool accounts or payments (a free GitHub account is the only exception). |
| G-2 | Every team can ship: commit, deploy and reach its app on a public URL, with a database, without setting up any infrastructure. |
| G-3 | Organisers know each team's skill level and needs before the event. |
| G-4 | **Shared accounts are distributed, not handed over.** PathCreators is the layer between teams and FaithTech's organisation accounts (Claude, Mobbin). It shares that capacity across teams by quota and event window. Access starts and ends at this layer, so nothing has to be "reclaimed" from teams (reclaiming is a business notion; technically it's distribution). |
| G-5 | Cost per team is predictable and capped. |

Guiding picture from the base doc: **Thought (Holy Spirit) → Build (Holy Spirit + tool).** PathCreators removes everything between the idea and the build.

Every tool in the Toolbox must pass three tests: **Access** (a team is in within minutes), **Cost** (affordable per team) and **Usability / Purpose** (it serves what the team is building).

### 2.3 Success metrics

| ID | Metric | Target |
| --- | --- | --- |
| M-1 | Builders who can use Claude through PathCreators before build time starts | 100% of registered builders who ran the installer |
| M-2 | Time from starting the installer to a working Claude Code session | ≤ 10 min on a supported device (placeholder) |
| M-3 | Participants who had to register for, or pay for, any tool other than Pathfinder/PathCreators and a free GitHub account | 0 |
| M-4 | Teams with a completed intake, including GitHub usernames for builders, before the event | 100% |
| M-5 | Requests accepted from a team (AI or design gateway) outside its event window or above its quota | 0 |
| M-6 | Upstream capacity used vs. available during the event (distribution efficiency) | Tracked. Target set after the pilot. |
| M-7 | Teams exceeding their spend cap | 0 |
| M-8 | Teams with a repository created and every member who gave a GitHub username invited before build time starts (participants without a GitHub account are not counted; orchestrator decision, E15.S2) | 100% |
| M-9 | Team hosting resources (repos, pods, databases) handled per the close policy (D-10) | 100%, within 24 h of close |

## 3. Users and roles

The key distinction: a **participant** uses the PathCreators **web interface**. A **builder** is a participant who **also uses Claude Code** on their own device. Every builder is a participant, but not every participant is a builder: designers, storytellers and domain experts may only use the web interface, Miro and Mobbin.

| Role | Who | What they need from the system |
| --- | --- | --- |
| **Participant** | Anyone registered on a team | The web interface: team page, intake, Miro, Mobbin, the team's repo and live app, quick-start guidance. |
| **Builder** | A participant who uses Claude Code | A GitHub username on file, a one-step installer, Claude Code connected to PathCreators, the team's repo cloned and ready to commit. |
| ↳ *New builder* | Has never built software | A clear starting point. The FaithTech skill guides them from idea to deployed app. |
| ↳ *Experienced builder* | Knows their tools | Fast access with no friction, and the freedom to use their own editor and workflow. |
| **Team leader** | One participant per team | Registers the team, invites members, marks who is a builder, creates the team repository, owns the project summary. |
| **Event manager** | FaithTech staff running an event | Sets up the event, approves teams, monitors readiness and usage, supports teams, closes the event. |
| **FaithTech admin** | Platform owner | Manages the organisation accounts (Claude, Mobbin, GitHub org), the cluster, the database server, budgets and the skill content. |

## 4. Scope

### 4.1 In scope (v1)

- **PathCreators web app** (linked from Pathfinder, with its own accounts and sign-in): events, team registration, intake (including GitHub usernames), team page, repo creation, event manager console.
- **Distribution gateways**: the layer between teams and FaithTech's organisation accounts.
  - **AI gateway**: builders' Claude Code ↔ FaithTech's **upstream provider pool** (Anthropic API key pool, cloud-provider Claude, other LLM providers), with routing and failover.
  - **Design gateway**: builders' Claude Code (via MCP) ↔ FaithTech's single Mobbin account.
  - Both handle authentication, per-team quotas, event windows, metering and cut-off.
- **Creator, the builder terminal app** (runs on participants' own devices): one binary (`creator`) that sets up the device (installs and configures Claude Code, the FaithTech skill and plugin, MCP servers, the team repo clone) and launches **branded Claude Code sessions** (banner, status line, FaithTech commands, tone).
- **Git hosting and CI/CD**: the team creates one repository in the FaithTech GitHub organisation from the web page. It is created from a template and every member is invited automatically, with a pipeline that deploys to the team's pod.
- **Hosting**: a Kubernetes cluster where each team's code runs in its own pod, with a public URL.
- **Database**: a shared database server with one isolated database per team.
- **Brainstorming**: Miro for each team.
- **Cost control**: per-team spend caps and quotas.
- **The FaithTech skill**: idea → build → deploy guidance.

### 4.2 Out of scope (v1)

- Building new end-user tools, or our own LLM (later stage).
- Staging or multiple environments per team. Each team gets one environment (later stage).
- Detailed per-tool guides. A short quick-start is in scope.
- Team-managed infrastructure. Teams don't create or configure cloud resources themselves.
- Per-team or per-member Mobbin accounts.
- Forking or modifying Claude Code. Creator only configures and launches the official Claude Code.

## 5. Solution overview

### 5.1 Core decisions

| # | Decision | Status |
| --- | --- | --- |
| C-1 | Reuse existing end-user tools. Build **PathCreators**, a separate platform in the Pathfinder ecosystem, as the access and distribution layer. | Decided |
| C-2 | **Claude runs on builders' devices.** PathCreators tunnels AI access through an **AI gateway** to FaithTech's upstream provider pool (C-12). No AI agent runs on FaithTech servers on a team's behalf. | Decided |
| C-3 | **Distribution, not allocation.** Teams don't receive seats or accounts. They receive a quota of shared organisation capacity, valid during their event window and enforced at a gateway. | Decided |
| C-4 | **Installer on participants' devices.** A script downloaded from PathCreators installs and configures everything a builder needs. | Decided |
| C-5 | **Hosting on Kubernetes.** Each team gets its own pod (and namespace) on a FaithTech cluster. The cluster is on DigitalOcean, following the earlier hosting decision (to confirm, D-07). | Direction decided, details later |
| C-6 | **One database per team** on a shared FaithTech database server. | Direction decided, details later (D-08) |
| C-7 | **GitHub (FaithTech org)** for git hosting and CI/CD. Builders commit on their own devices and push to the team repo, and the pipeline deploys to the team's pod. | Decided |
| C-8 | **Fully automated** team provisioning and close-down wherever the vendor offers an API. | Decided |
| C-9 | FaithTech pays for all tools, with a **hard spend cap per team**. | Decided (amount TBD, D-06) |
| C-10 | **Mobbin: one account for the whole organisation**, distributed to teams through PathCreators' **design gateway** (same model as the AI gateway). | Decided (owner, internal use, ADR-010) |
| C-11 | **Team-triggered repo creation with personal GitHub accounts.** Members give their GitHub username in the intake. The team creates its repo from the web page, and PathCreators creates it in the FaithTech org and invites every member. | Decided |
| C-12 | **Upstream provider pool.** The AI gateway serves requests from a pool of upstreams behind one interface. Upstream types: an Anthropic API key pool, cloud-provider Claude (Bedrock, Vertex), and other LLM providers through translation. Claude subscription seats are excluded (ADR-010). Each event has a routing policy (primary, fallback order, allowed models). Builders never see which upstream served them. | Decided (ADR-010) |
| C-13 | **Creator, a branded wrapper of Claude Code.** Builders use `creator`, a FaithTech-branded terminal app. It sets up the device, then launches the official Claude Code with FaithTech configuration delivered through Claude Code's supported extension points (plugin, settings, status line, output style, hooks, MCP). No fork, no binary changes. | Decided (A-8 to validate) |

### 5.2 Architecture

```mermaid
flowchart LR
    subgraph Device["Builder's own device"]
        CR["Creator (branded terminal app)<br/>launches Claude Code<br/>+ FaithTech plugin, skill, MCP"]
        REPO["Local clone of team repo"]
    end

    subgraph Browser["Any participant's browser"]
        WEB["PathCreators web app"]
    end

    subgraph PC["PathCreators (Pathfinder ecosystem)"]
        APP["Web app + API<br/>events, teams, intake,<br/>repo creation, console"]
        subgraph DIST["Distribution gateways"]
            GW["AI gateway"]
            DGW["Design gateway<br/>(hosted Mobbin MCP)"]
        end
        ORCH["Provisioning orchestrator"]
        DB[("PathCreators DB")]
        VAULT[("Secrets store<br/>org credentials, vendor keys")]
    end

    subgraph GH["GitHub (FaithTech org)"]
        TR["Team repo"]
        CI["CI/CD pipeline"]
    end

    subgraph K8S["Kubernetes cluster (FaithTech)"]
        POD["Team pod<br/>(own namespace)"]
    end

    DBS[("Database server<br/>1 DB per team")]
    subgraph POOL["Upstream provider pool (FaithTech)"]
        UP1[("Cloud-provider Claude")]
        UP2[("Anthropic API key pool")]
        UP3[("Cloud Claude<br/>Bedrock / Vertex")]
        UP4[("Other LLM providers<br/>via translation")]
    end
    MOB[("Mobbin<br/>FaithTech org account")]
    MIRO[("Miro")]

    CR -->|"model requests<br/>(builder token)"| GW -->|"routing policy<br/>+ failover"| POOL
    CR -->|"MCP<br/>(builder token)"| DGW --> MOB
    REPO -->|"git push<br/>(own GitHub account)"| TR --> CI -->|deploy| POD
    POD --> DBS
    WEB --> APP
    WEB -->|"Create repository"| APP
    WEB --> MIRO
    WEB -->|team app URL| POD
    ORCH -->|"create repo + invite members"| TR
    ORCH --> K8S
    ORCH --> DBS
    APP --> DB
    GW --> DB
    DGW --> DB
    GW --> VAULT
    DGW --> VAULT
```

### 5.3 Components

| Component | Responsibility | Build or buy |
| --- | --- | --- |
| **PathCreators web app + API** | Events, registration, intake (incl. GitHub usernames), team page, **Create repository** action, event manager console, audit log. Own accounts with email magic-link sign-in (ADR-006). | Build |
| **AI gateway** | Accepts Claude Code model requests carrying a builder token. Checks team, event window and quota, picks an upstream from the pool by the event's routing policy, streams responses back, records usage and cost per upstream. Cuts access at close. | Build (thin proxy) or adapt an existing LLM gateway |
| **Upstream provider pool + router** | Provider adapters behind one interface: Anthropic API key pool (several keys/workspaces), cloud-provider Claude, other LLM providers (request/response translation from the Anthropic Messages format). Health checks, rate-limit awareness, failover order, per-provider price tables. | Build adapters, or reuse a gateway library for translation (spike E02.S1) |
| **Design gateway** | A hosted MCP endpoint that Claude Code connects to with the builder token. It checks team, window and quota, calls Mobbin with FaithTech's single organisation account, and records usage. Cuts access at close. Shares auth, quota and metering code with the AI gateway. | Build |
| **Organisation credentials** | FaithTech's upstream credentials (API keys, cloud-provider credentials, other providers' keys) and the one Mobbin account. They never leave the server side. | Buy |
| **Creator (builder terminal app)** | One cross-platform binary, `creator`. `creator setup` installs and configures Claude Code, signs the builder in, installs the FaithTech plugin (skill, commands, status line, output style, hooks) and MCPs, checks the GitHub invite, clones the repo. `creator` (no arguments) runs a pre-flight check and launches a branded Claude Code session in the team repo. Also `doctor`, `status`, `update`, `uninstall`. | Build (Go launcher + Claude Code plugin) |
| **FaithTech Claude Code plugin** | The branding and FaithTech behaviour inside Claude Code, using only supported extension points: skill, slash commands (`/inspire`, `/ship`, `/status`, `/help-me`), status line (team · quota · window · last deploy), output style (FaithTech voice), session hooks (welcome, purpose reminder), MCP server config. Versioned and pinned per event. | Build |
| **Provisioning orchestrator** | On approval: namespace, deploy target, database and gateway quotas. On **Create repository**: repo from template in the FaithTech org, pipeline wired to the namespace, all members invited. Keeps repo access in sync with team membership. Reverses all of this at close. | Build (background worker) |
| **Kubernetes cluster** | Runs each team's app in its own namespace with resource limits and ingress. | Buy (managed K8s) + configure |
| **Database server** | Hosts one database per team with separate credentials. | Buy (managed DB) + configure |
| **GitHub org + CI/CD** | Team repos, pipelines (e.g. GitHub Actions) that build and deploy to the team's pod. | Buy + configure (repo template, workflow, GitHub App for the orchestrator) |
| **PathCreators MCP server** | Gives Claude team context on the builder's device: app URL, deploy status, recent logs, how to use the team DB. Could be served from the same endpoint as the design gateway. | Build (Should) |
| **FaithTech skill** | Guides teams from idea to build to deploy in Claude Code. | Build (content) |
| **Miro** | Brainstorming board. | Buy |

## 6. End-to-end lifecycle

### 6.1 Phases

| Phase | When | What happens | Actor |
| --- | --- | --- | --- |
| **1. Event setup** | Weeks before | Event created with dates, build start, max teams, quotas and spend cap per team. Upstream capacity (Claude, Mobbin) is checked against the expected load. | Event manager, FaithTech admin |
| **2. Registration** | Before event | Team leader registers the team and invites members. Each member is marked as participant or builder. | Team leader, members |
| **3. Intake** | Before event | Each member completes the intake, including their **GitHub username** (required for builders, optional for other participants). The leader adds what the team plans to build. | Members, leader |
| **4. Approval** | Before event | Event manager approves the team (or it's automatic, see D-11). | Event manager |
| **5. Team provisioning** | On approval | The orchestrator creates the namespace + deploy target, the database + credentials, and the gateway quotas. | System |
| **6. Repo creation** | After approval, once GitHub usernames are in | The team leader clicks **Create repository** on the team page. PathCreators creates the repo from the template in the FaithTech org, wires the pipeline to the team namespace, and invites every member by GitHub username. Members accept the GitHub invitation. The team environment reaches **Ready**. | Team leader, system, members |
| **7. Builder onboarding** | Before or at event start | Each builder downloads and runs the installer from the team page. It signs them in, configures Claude Code and the MCPs, checks the GitHub invite is accepted, and clones the repo. | Builders |
| **8. Build** | During event | Builders work locally with Claude Code. AI and design requests go through the gateways within the team's quotas. They commit and push, and CI/CD deploys to the team pod. Participants follow along in the web app, Miro and the repo. | Team |
| **9. Close** | Event end | Both gateways stop accepting the team's tokens. Repo, pod and database follow the close policy (D-10). | System, event manager |

### 6.2 Team environment states

```mermaid
stateDiagram-v2
    [*] --> Approved: team approved
    Approved --> Provisioning: orchestrator starts
    Provisioning --> AwaitingRepo: namespace + DB + quotas created
    Provisioning --> Failed: any step fails
    AwaitingRepo --> CreatingRepo: leader clicks "Create repository"
    CreatingRepo --> Ready: repo created, pipeline wired, members invited
    CreatingRepo --> Failed: GitHub step fails
    Failed --> Provisioning: retry (auto or manual)
    Ready --> Active: event window opens
    Active --> Closed: event window ends (gateway access off)
    Closed --> Archived: close policy applied (D-10)
    Archived --> [*]
    Provisioning --> Removing: team withdrawn or rejected before the event
    AwaitingRepo --> Removing: team withdrawn or rejected before the event
    Ready --> Removing: team withdrawn or rejected before the event
    Failed --> Removing: team withdrawn or rejected before the event
    Removing --> Provisioning: team approved again
    Removing --> [*]: database and namespace removed
```

**Removing** (added at E07.S1): if a team is withdrawn or rejected before the event starts, its environment is removed straight away through the domain-event outbox. A re-approval provisions it again. After the event starts, the close policy (E13) applies instead.

### 6.3 Repo creation sequence

```mermaid
sequenceDiagram
    participant L as Team leader (web)
    participant W as PathCreators web/API
    participant O as Orchestrator
    participant G as GitHub (FaithTech org)
    participant M as Team members

    Note over W: Precondition: team approved, namespace + DB ready,<br/>GitHub usernames collected in intake (validated)
    L->>W: click "Create repository" (choose repo name)
    W->>O: create repo for team
    O->>G: create repo from template in FaithTech org
    O->>G: add deploy workflow secrets (namespace deploy identity, DB secret refs)
    O->>G: invite each member by GitHub username (write access)
    G-->>M: GitHub invitation email / notification
    O->>W: repo URL + invite status per member
    W-->>L: team page shows repo + who has / hasn't accepted
    M->>G: accept invitation
    G-->>O: membership webhook (accepted)
    O->>W: update invite status
```

### 6.4 Builder onboarding sequence

```mermaid
sequenceDiagram
    participant B as Builder (device)
    participant I as Creator (creator setup)
    participant W as PathCreators web/API
    participant G as GitHub (FaithTech org)

    B->>W: open team page, copy the install command
    B->>I: install Creator, run `creator setup`
    I->>W: start device sign-in (PathCreators account)
    B->>W: approve sign-in in browser
    W-->>I: builder token (scoped to this builder + team)
    I->>I: install/verify Claude Code, point it at the AI gateway with the builder token
    I->>I: install the FaithTech plugin (skill, commands, status line, output style, hooks) + MCP servers
    I->>W: get repo URL + my invite status
    alt invite not yet accepted
        I-->>B: "Accept your GitHub invitation" (link), wait / re-check
    end
    I->>I: ensure git can sign in to GitHub as the builder (existing login, or browser sign-in)
    I->>G: clone team repo
    I->>W: report "builder ready"
    B->>I: `creator` → pre-flight check → branded Claude Code session in the team repo
```

### 6.5 Request path (distribution)

The same pattern applies to both gateways. AI requests go to Claude. Design (MCP) requests go to Mobbin.

```mermaid
sequenceDiagram
    participant C as Claude Code (device)
    participant G as Gateway (AI or design)
    participant U as Org account (Claude / Mobbin)

    C->>G: request + builder token
    G->>G: token valid? team active? inside event window? quota left?
    alt allowed
        G->>U: forward with FaithTech org credential
        U-->>G: response (streamed for AI)
        G-->>C: response
        G->>G: record usage against team
    else not allowed
        G-->>C: clear error (e.g. "event closed" / "team quota reached")
    end
```

## 7. Functional requirements

Requirement IDs are stable and should be referenced in tickets. **Must** = v1 launch blocker. **Should** = v1 if possible. **Could** = later.

### 7.1 Events — `EVT`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| EVT-01 | Must | An event manager can create an event with name, dates, build start, event window (when gateway access opens and closes), max teams, per-team quotas (AI, design) and spend cap. | The event appears in PathCreators. Fields are editable until the window opens. |
| EVT-02 | Must | The system estimates the event's expected load against upstream capacity for Claude and Mobbin, and warns if either is exceeded. Quotas are per team, so budget load is teams × per-team quota over the window, and concurrency load is teams × builders per team against concurrent capacity. Overlapping events (D-04) are summed. | The warning shows on event save and on the console. |
| EVT-03 | Must | An event manager can close an event early or extend its window. | Both gateways follow the change within 1 minute. |

### 7.2 Teams and registration — `REG`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| REG-01 | Must | A signed-in PathCreators user can register a team for an event in PathCreators and becomes its **team leader**. | The team is created as *Pending*. |
| REG-02 | Must | The leader invites members by email or join link. Members join with their PathCreators account (email sign-in). An email invite works only for the address it was sent to; a join link works for anyone signed in until it is regenerated, disabled or expires. Teams change membership until the event starts; only approved teams give the builder role. | The member appears on the team. Max team size is enforced (value TBD). |
| REG-03 | Must | Each member is marked as **participant** or **builder**. Members can change their own flag until the event starts. The leader can change anyone's. | Only builders can download the installer and receive a builder token. |
| REG-04 | Must | A participant can belong to only one team per event. | A second join is rejected with a clear message. |
| REG-05 | Must | The leader can transfer leadership. | The new leader is recorded. |
| REG-06 | Should | The leader can withdraw the team before the event. | Provisioned resources are removed per the close policy. |

### 7.3 Pre-event intake — `INT`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| INT-01 | Must | Each member completes a short intake: skill level (*never built / some experience / experienced*), roles (design, front end, back end, content, other), device and OS they will bring (builders), and support needs. | Saved per member and editable until the event starts. |
| INT-02 | Must | **GitHub username step.** Builders must give their GitHub username. Other participants may. People without an account get a link to create a free one and a short "why we need this". | The username is checked against GitHub (the account exists). An invalid username blocks saving the step with a clear message. |
| INT-03 | Must | The leader describes what the team plans to build. | Saved on the team. |
| INT-04 | Must | The event manager sees an intake summary per team and event: skill mix, builders vs. participants, device/OS mix, missing GitHub usernames, incomplete intakes. | Missing usernames, unsupported OS choices and incomplete intakes are flagged. |
| INT-05 | Should | Reminders go out for incomplete intakes, with missing GitHub usernames called out. | Sent at T-7 and T-2 days (configurable). |
| INT-06 | Could | The team profile from the intake is made available to the FaithTech skill so guidance adapts to the team's skill mix. | The skill can read a team profile via the PathCreators MCP. |

### 7.4 AI gateway — `GW`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| GW-01 | Must | The gateway accepts Claude Code model requests authenticated with a **builder token** and rejects any other request. | No valid token → 401. |
| GW-02 | Must | Each request is checked against: the builder is active on the team, the team is approved, the time is inside the event window, and the team's AI quota isn't used up. | Each failed check returns a clear, specific message that Claude Code shows to the builder. |
| GW-03 | Must | Allowed requests are forwarded to an upstream Claude credential from FaithTech's pool, with streaming preserved. | Claude Code behaves the same as with a direct connection (streaming, tool use, long sessions). |
| GW-04 | Must | **Upstream credentials never leave the server side.** Builders' devices only ever hold builder tokens. | Inspecting a builder's device config shows no upstream credential. |
| GW-05 | Must | Usage (in the unit chosen in D-06) is recorded per builder, per team and per event. | Usage is visible on the console within 5 minutes. |
| GW-06 | Must | **Fair distribution.** One team can't starve others. The gateway applies per-team rate limits and quotas, and spreads load across upstream credentials. | Load test: one team at max rate doesn't push other teams' latency above the NFR target. |
| GW-07 | Must | At window close (or early close), the gateway stops accepting that event's builder tokens. | Requests after close fail with "event closed". This needs no action on builders' devices. |
| GW-08 | Must | An event manager can suspend or restore a single builder or a whole team immediately. | Takes effect within 1 minute, on both gateways. |
| GW-09 | Should | Builders and leaders see their team's remaining quota in the web app and on request from the CLI. | Shown on the team page. |
| GW-10 | Must | By default the gateway does **not** store prompt or response content, only metadata (who, when, size, model, outcome). | Verified in code review. Any content logging is opt-in and documented. |
| GW-11 | Should | The gateway controls which models teams can use (e.g. a default model and an allowed list). | Requests for disallowed models are refused or mapped to the default. |
| GW-12 | Must | **Upstream provider pool.** Upstreams are registered as data: type (*Anthropic API key / cloud Claude / other provider*), endpoint, credential reference, models offered, capacity and rate limits, price table, status. Several keys or accounts of the same type form a pool. | An admin can add, disable or remove an upstream without a deploy. Credentials stay write-only. |
| GW-13 | Must | **Routing policy per event:** primary upstream(s), fallback order, allowed models and model mapping (e.g. requested model → served model per upstream). Load is spread across healthy upstreams in the same tier. | Changing the policy takes effect within 1 min. Usage records show which upstream served each request. |
| GW-14 | Must | **Failover.** If an upstream errors, rate-limits or is unhealthy, the request is retried on the next upstream in the policy, without the builder noticing (except a short delay). | Fault-injection test: disabling the primary keeps sessions working on the fallback. |
| GW-15 | Should | **Other LLM providers via translation.** Requests in Anthropic Messages format (incl. streaming and tool use) are translated to the provider's API and back. Each provider/model is tagged with a capability level (tool use, streaming, context size) and only offered where it meets Claude Code's needs. | A Claude Code session completes a scripted build task (edit files, run commands) on each enabled non-Claude provider. Unsuitable models are blocked. |

### 7.5 Design gateway (Mobbin) — `DES`

Mobbin follows the same distribution model as Claude. FaithTech holds **one Mobbin account for the whole organisation**, and PathCreators distributes access to teams.

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| DES-01 | Must | FaithTech's single Mobbin organisation account is stored only server-side (secrets store). No team or member gets Mobbin credentials. | Inspecting a builder's device config shows no Mobbin credential. |
| DES-02 | Must | PathCreators exposes a **hosted MCP endpoint** (the design gateway) that Claude Code connects to with the builder token. It calls Mobbin with the organisation account. | Claude can search Mobbin inspiration from the builder's session. Depends on A-3. |
| DES-03 | Must | The same checks as the AI gateway apply: builder active, team approved, inside the event window, design quota left. | Each failed check returns a clear message, shown in Claude Code. |
| DES-04 | Must | Design gateway usage is recorded per builder, team and event, and kept within Mobbin's licence limits for the organisation account. | Usage is visible on the console. Aggregate use stays under the licence limits (A-3). |
| DES-05 | Must | Access ends at window close and follows suspend/restore (GW-07, GW-08). | Requests after close fail with "event closed". |
| DES-06 | Should | Non-builder participants can browse inspiration from the team page through the same gateway (no Mobbin login), if the licence allows (D-02). | Participants can search and view results from the web app. |
| DES-07 | Must | Mobbin results are not stored by PathCreators beyond what is needed to serve the request, unless the licence permits caching. | Verified in code review against licence terms. |

### 7.6 Creator: device setup — `INS`

This is the "script downloaded from the platform" from the brainstorm, now part of **Creator** (`creator setup`). It runs on **participants' own devices**.

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| INS-01 | Must | Builders download the installer from their team page. One command (or one download) starts it. | It works on every supported OS (D-12). |
| INS-02 | Must | The installer signs the builder in with their PathCreators account through a browser device flow and receives a **builder token** scoped to that builder and team. | No passwords are typed into the terminal. The token is stored in the OS credential store where available. |
| INS-03 | Must | The installer installs the official Claude Code, or verifies an existing install. It configures it to send model requests to the AI gateway with the builder token, and installs the FaithTech plugin. | `creator` (and plain `claude`) starts and answers without asking for an Anthropic login. |
| INS-04 | Must | The installer installs the **FaithTech skill** (the version pinned for the event). | The skill is listed and usable. |
| INS-05 | Must | The installer configures the **MCP servers**: the design gateway (Mobbin) and the PathCreators MCP (if built), both authenticated with the builder token. | The servers show as connected in Claude Code. |
| INS-06 | Must | The installer checks the team repo exists and the builder's GitHub invitation is accepted. If not, it tells them exactly what to do (link to the invite, or "ask your leader to create the repository"). Once accepted, it makes sure git can sign in as the builder (existing GitHub login on the device, or a browser sign-in) and clones the repo. | `git push` to the team repo works as the builder's own GitHub account. |
| INS-07 | Must | It is **transparent and reversible**. Before installing, it lists what it will install and change. A `sign-out` / `uninstall` command removes its config and tokens. | Running uninstall leaves no PathCreators token or config. Claude Code and the local repo clone are kept unless the builder chooses otherwise. |
| INS-08 | Must | It is **idempotent**. Re-running it repairs or updates the setup without duplicating anything. | A re-run on a healthy setup reports healthy and changes nothing. |
| INS-09 | Must | It is distributed with integrity checks (signed or checksummed, served over HTTPS from PathCreators). | Tampered downloads fail verification. |
| INS-10 | Should | A `doctor` command checks: signed in, gateways reachable, quotas left, skill present, MCPs connected, GitHub invite accepted, repo remote OK. It can send the report with a help request. | Output is readable by a new builder and attached to TBX-04 help requests. |
| INS-11 | Should | The installer works without admin/root rights where the OS allows it. | Verified on each supported OS. |

### 7.6b Creator: branded builder sessions — `CRT`

Creator is a **branded wrapper of Claude Code**. It never forks or patches Claude Code. Everything below goes through Claude Code's supported extension points: plugin, settings, status line, output style, hooks, slash commands, MCP.

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| CRT-01 | Must | `creator` with no arguments opens a **branded session**: a FaithTech/PathCreators banner, the team and event, the window remaining and quota left. It then launches Claude Code in the team repo with the FaithTech configuration. | Running `creator` in any terminal (incl. IDE terminals) shows the banner and lands in a working Claude Code session within 5 s. |
| CRT-02 | Must | **Pre-flight check** on every launch: signed in, inside the event window, quota left, gateway reachable, plugin/skill at the event's pinned version, repo cloned. Fixes what it can (e.g. plugin update) and explains the rest in plain language. | Each failure shows one clear next step. A closed window shows "event closed" with what happens to the work. |
| CRT-03 | Must | **Status line** inside Claude Code: team · % of AI budget used · time left in the window · last deploy status. | It updates during the session. It uses data from PathCreators (cached, ≤ 1 request/min). |
| CRT-04 | Must | **FaithTech commands** inside the session: `/inspire` (design gateway, delivered with E10), putting a change live as a plain request handled by the FaithTech skill ("commit and push my changes"; no `/ship` command, orchestrator decision at E09.S2), `/team-status` (team, quota, deploy, app URL; Claude Code's own `/status` can't be overridden by a plugin), `/help-me` (sends a help request with the doctor report). | Each command works for a new builder without extra explanation. |
| CRT-05 | Must | **FaithTech voice and purpose:** an output style and session hooks give the welcome, the purpose reminder ("who is this for, why does it matter?") and beginner-friendly explanations, adjustable by skill level from the intake. | Reviewed with the skill content (SKL-03). A new and an experienced builder see different defaults. |
| CRT-06 | Must | **Updates:** `creator update` updates Creator itself. The plugin and skill follow the version the event pins. Claude Code updates through its official channel. | Version drift is detected by the pre-flight and fixed by `creator update`. |
| CRT-07 | Must | **Attribution and compliance:** branding says "runs Claude Code" (Anthropic asks for "runs", not "powered by"; ADR-009). It doesn't imply Anthropic endorsement or hide that Claude Code runs underneath, and it stays within Claude Code's licence and usage terms. | Checked against Anthropic's terms and branding guidance before launch (A-8). |
| CRT-08 | Should | **Plain `claude` still works** for experienced builders who prefer it, with the same gateway, skill and MCP config. Creator is the recommended path, not a lock-in. | Running `claude` directly in the repo uses the gateway and the FaithTech skill. |
| CRT-09 | Should | Creator records only session metadata (start/stop, version, pre-flight results) for support, never prompts or code. | Verified in code review. Shown in the privacy notice. |

### 7.7 Team provisioning — `PROV`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| PROV-01 | Must | When a team is approved, the orchestrator provisions: (a) its K8s namespace and deploy identity, (b) its database and credentials, (c) its gateway quotas. The repository is created separately, by the team (GIT-01). | The team environment reaches **AwaitingRepo**, with each part shown separately on the console. |
| PROV-02 | Must | Provisioning is idempotent and retries failed steps automatically (max N), then alerts the event manager. | Re-running never creates duplicates. Failures show the last error. |
| PROV-03 | Must | The event manager can trigger provisioning, retry, or re-provision a single part (e.g. just the database). | Console actions, logged in the audit log. |
| PROV-04 | Must | One team's failure never blocks other teams. | Verified in the multi-team test. |

### 7.8 Git hosting and CI/CD — `GIT`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| GIT-01 | Must | **Team-triggered repo creation.** Once the team is approved and its namespace and database are ready, the team leader sees **Create repository** on the team page, with a name suggestion. On confirm, PathCreators creates the repo in the FaithTech GitHub org from the starter template (skill-friendly structure, Dockerfile, deploy workflow, README). | The repo exists in the org with the template content. One repo per team: the button disappears once the repo is created. |
| GIT-02 | Must | **Precondition:** every builder on the team has a validated GitHub username (INT-02). If some are missing, the page lists who, and the leader can create the repo anyway. Missing members are invited automatically as soon as they add their username (GIT-04). | The button shows the missing usernames. Creating with gaps works and back-fills invites. |
| GIT-03 | Must | On creation, PathCreators **invites every team member** with a GitHub username to the repo with write access (as collaborators, D-14), and wires the deploy workflow to the team namespace. | Each member receives a GitHub invitation. A push from any member deploys. |
| GIT-04 | Must | **Membership sync.** Repo access follows team membership: a member who joins or adds a username later is invited, and a member who leaves the team is removed. | The change reaches GitHub within 5 minutes. |
| GIT-05 | Must | The team page and console show each member's invite status (*not invited / pending / accepted*), with a "resend invite" action. | Status updates from GitHub webhooks or polling. |
| GIT-06 | Must | Only team members (and FaithTech admins) can access the team repo. | Access test passes. Visibility follows D-14. |
| GIT-07 | Must | A push to the default branch builds the app and deploys it to the team's pod. | Deploy completes in ≤ 10 min (placeholder). Status is visible on the team page. |
| GIT-08 | Must | Deploy credentials and DB connection details are injected by the pipeline and cluster as secrets. They are never committed to the repo. | Secret scanning on the template repo. Template docs show the env var names only. |
| GIT-09 | Should | Failed builds or deploys are shown on the team page and available to Claude through the PathCreators MCP, so Claude can help fix them. | A failing build shows a readable error in both places. |

### 7.9 Hosting (Kubernetes) — `HOST`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| HOST-01 | Must | Each team's app runs in its own pod in its own namespace on the FaithTech cluster. | One namespace per team, labelled with event and team. |
| HOST-02 | Must | Each team has a public URL with valid TLS (e.g. `<team>.<event>.<faithtech-domain>`, scheme TBD). | It resolves and serves valid certificates after the first deploy. |
| HOST-03 | Must | Namespaces are isolated: resource quotas and limits per namespace, and network policies blocking traffic between team namespaces. | A pod in team A cannot reach team B's pod or database. |
| HOST-04 | Must | Teams can't create cluster resources directly. Only the pipeline deploys, within the namespace's limits. | No team holds a kubeconfig. Deploy identity is limited to its namespace. |
| HOST-05 | Should | Recent app logs are visible on the team page and through the PathCreators MCP. | The last N lines are available within 1 minute. |

> Details (pod vs. deployment per team, ingress, autoscaling, image registry) are to be worked out in W3. See D-07.

### 7.10 Database — `DATA`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| DATA-01 | Must | Each team gets its own database on the shared database server, with its own credentials. | Team A's credentials can't read team B's database. |
| DATA-02 | Must | The connection details are available to the team's pod (as secrets). Builders get a safe path for local development (D-08). | The app in the pod connects. Builders can follow the documented local path. |
| DATA-03 | Must | Per-team size limits. | Writes beyond the limit fail with a clear error. The console flags teams near the limit. |
| DATA-04 | Should | The database is backed up during the event. | A team's database can be restored to a point within the event. |

### 7.11 Brainstorming — `BRN`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| BRN-01 | Must | Every team has a Miro board reachable from its team page, built on the board already embedded in the FaithTech website. | Members open it in one click, without a Miro account (to confirm, A-6). |
| BRN-02 | Should | Each team's board space is separate from other teams'. | Depends on D-03. |

### 7.12 Team page (participant web interface) — `TBX`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| TBX-01 | Must | Each team has one page showing: members and roles, environment status, the repo (or **Create repository** before it exists), GitHub invite status, the app URL and deploy status, Miro, design inspiration (Mobbin via the gateway), quotas remaining, and the quick-start. | All links work. Status is live. |
| TBX-02 | Must | Builders see **Install / connect Claude Code** with the installer and short instructions per OS. | A new builder can follow it unaided (pilot). |
| TBX-03 | Must | The quick-start explains in plain language what each tool is for and *why* to use it (purpose), aimed at someone who has never built. | Reviewed by a new builder in the pilot. |
| TBX-04 | Must | **Get help** notifies the event manager with team context, optionally with the installer's `doctor` report. | The request appears on the console. |
| TBX-05 | Must | Before the event window opens, the page shows what is coming and when, and what the team still has to do (intake, GitHub usernames, create repo, accept invites, run installer). | A checklist with each item's status. |

### 7.13 Event manager console — `OPS`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| OPS-01 | Must | One screen per event listing every team with: members (builders vs. participants), intake completeness, missing GitHub usernames, provisioning status per part, repo created, invites accepted, builders onboarded, AI and design usage vs. quota, last deploy, spend vs. cap, open help requests. | Loads in < 3 s for the max event size. |
| OPS-02 | Must | Per-team actions: approve, provision/retry, create repo on the team's behalf, resend invites, suspend/restore gateway access (team or builder), adjust quotas, close. | Each action is logged. Destructive actions need confirmation. |
| OPS-03 | Must | An audit log records who did what, when and to what, including system actions. | Filterable by event and team. |
| OPS-04 | Should | Alerts for: provisioning or repo-creation failure, a team at 80% and 100% of a quota or spend cap, upstream capacity near its limit (Claude or Mobbin), gateway errors. | Alerts go to the event's managers. |

### 7.14 Event close — `CLS`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| CLS-01 | Must | At window close, AI and design access end at the gateways (GW-07, DES-05). Nothing needs to be done on builders' devices. | Verified in the pilot. |
| CLS-02 | Must | Repos, pods and databases are handled per the close policy (D-10). | A close report per event lists each team's outcome and any failures. |
| CLS-03 | Must | Builder tokens for the event are revoked. Repo write access changes per the close policy. | Model and MCP requests fail after close. Repo access matches the policy. |
| CLS-04 | Should | Builders are told how to keep their work (local clone, repo transfer, DB export) before close. | Reminder at T-24 h and T-1 h. |

### 7.15 Cost control — `COST`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| COST-01 | Must | Each event has a per-team spend cap (D-06). AI quota, design quota, pod resources, DB size and CI minutes are set so a team can't exceed it. | Validation on event setup. |
| COST-02 | Must | Teams can't create billable resources beyond what PathCreators provisions for them. | Follows from HOST-04, GIT-06 and DATA-01. |
| COST-03 | Should | The console shows estimated spend per team and event: AI, design, hosting, database, CI. | Updated at least daily. |

### 7.16 FaithTech skill — `SKL`

| ID | Pri | Requirement | Acceptance criteria |
| --- | --- | --- | --- |
| SKL-01 | Must | A Claude Code skill guides a team from **idea → plan → design → build → commit → deploy**, adapting to beginners. | A new builder in the pilot ships a deployed app using the skill's guidance. |
| SKL-02 | Must | The skill knows the PathCreators environment: repo layout, how deploys happen (push to the default branch), how to use the team database, where to see logs, how to pull inspiration through the design gateway. | Its instructions match the template repo, pipeline and MCP setup. |
| SKL-03 | Must | The skill reflects FaithTech's purpose: building redemptively, keeping the team's "why" in view. | Content reviewed and approved by FaithTech. |
| SKL-04 | Must | The skill is versioned. Each event pins a version that the installer installs. | The installer installs the pinned version. |

## 8. Non-functional requirements

| ID | Area | Requirement |
| --- | --- | --- |
| NFR-01 | **Security: credentials** | Organisation credentials (Claude upstream, Mobbin account), cloud, GitHub App and DB admin credentials live only server-side (secrets store). Devices hold only builder tokens (revocable, expire at event close, stored in the OS credential store where available) and the builder's own GitHub login. |
| NFR-02 | **Security: isolation** | Teams are isolated from each other at every layer: gateways (per-team tokens and quotas), git (per-repo membership), cluster (namespace + network policy + quotas), database (per-team DB and credentials). |
| NFR-03 | **Security: installer** | The installer is signed or checksummed, served over HTTPS, open to inspection, does only what it lists, and is fully reversible (INS-07). |
| NFR-04 | **Security: gateways** | TLS only. Rate-limited. Builder tokens are tied to builder + team + event. Suspicious use (e.g. one token from many IPs at once) is flagged on the console. |
| NFR-05 | **Availability** | The AI gateway is the single path to Claude during an event, so it targets ≥ 99.9% availability during event windows, with no single instance as a point of failure. The design gateway targets the same, but its outage must not affect the AI gateway. |
| NFR-06 | **Performance** | The AI gateway adds ≤ 100 ms (placeholder) before the first streamed token, compared with a direct connection. |
| NFR-07 | **Capacity** | The design supports the event size agreed in D-04 with no code changes. Sizes, quotas and limits are configuration. |
| NFR-08 | **Usability** | A builder who has never built goes from team page to a working Claude Code session without needing to understand terminals beyond copy-pasting one command. |
| NFR-09 | **Device support** | Supported OSes and minimum versions are agreed in D-12 and shown on the team page. Intake flags unsupported devices before the event. |
| NFR-10 | **Accessibility** | PathCreators web pages meet WCAG 2.1 AA. |
| NFR-11 | **Privacy** | Intake data, including GitHub usernames, is used only for event preparation and repo access. The gateways store metadata, not content (GW-10). Retention periods TBD with FaithTech. |
| NFR-12 | **Observability** | Every state change and admin action is in the audit log. Gateway, pipeline and cluster health are visible on the console. |
| NFR-13 | **Licence compliance** | Distribution of organisation accounts (Claude, Mobbin) stays inside each vendor's terms. Limits that come from the terms are enforced as gateway configuration, not by convention. |

## 9. Data model (logical)

Only PathCreators-specific entities are shown. Users are PathCreators accounts (ADR-006: User, Session, SignInRequest, RoleGrant).

```mermaid
erDiagram
    EVENT ||--o{ TEAM : has
    TEAM ||--|{ MEMBERSHIP : has
    USER ||--o{ MEMBERSHIP : joins
    MEMBERSHIP ||--o| INTAKE : completes
    MEMBERSHIP ||--o{ BUILDER_TOKEN : "issued (builders)"
    MEMBERSHIP ||--o| REPO_INVITE : receives
    TEAM ||--o| TEAM_ENVIRONMENT : gets
    TEAM ||--o{ QUOTA : has
    BUILDER_TOKEN ||--o{ USAGE_RECORD : generates
    ORG_CREDENTIAL ||--o{ USAGE_RECORD : serves
    TEAM ||--o{ DEPLOYMENT : runs
    TEAM ||--o{ HELP_REQUEST : raises
    EVENT ||--o{ AUDIT_EVENT : logs
```

| Entity | Key fields |
| --- | --- |
| **Event** | id, name, start, end, build_start, window_open, window_close, max_teams, max_team_size, default_quotas, spend_cap, skill_version, close_policy, status |
| **Team** | id, event_id, name, leader_user_id, project_summary, status (*Pending / Approved / Withdrawn*) |
| **Membership** | team_id, user_id, role (*leader / member*), is_builder, joined_at |
| **Intake** | membership_id, skill_level, roles[], device_os, **github_username**, github_user_id (resolved, stable across renames), needs, updated_at |
| **RepoInvite** | membership_id, github_user_id, status (*not invited / pending / accepted / removed*), invited_at, accepted_at |
| **BuilderToken** | id, membership_id, device_label, issued_at, expires_at, revoked_at, last_seen_at |
| **Quota** | team_id, service (*ai / design*), unit (D-06), limit, used, rate_limit |
| **OrgCredential** | id, service (*ai / mobbin*), secret_ref, status, capacity / licence limits |
| **Upstream** | id, type (*anthropic_api / cloud_claude / other_provider*), endpoint, credential_id, models[], capability_level, rate_limits, price_table, tier, health, status |
| **RoutingPolicy** | event_id, tiers (ordered upstream groups), allowed_models, model_map, failover rules |
| **UsageRecord** | at, service, builder_token_id, team_id, org_credential_id, model_or_tool, units, outcome |
| **TeamEnvironment** | team_id, namespace, database_name, db_secret_ref, repo_url, repo_created_by, repo_created_at, app_url, state (§6.2), last_error |
| **Deployment** | team_id, commit_sha, started_at, finished_at, status, log_ref |
| **HelpRequest** | team_id, raised_by, message, doctor_report, status, handled_by |
| **AuditEvent** | at, actor (user / system), action, target_type, target_id, details |

## 10. External integrations

| Service | Used for | How it's automated | Credential held by | Status |
| --- | --- | --- | --- | --- |
| **Pathfinder** | Ecosystem home | Navigation links between Pathfinder and PathCreators. PathCreators has its own accounts (ADR-006); it does not use Pathfinder sign-in. | — | Linking to agree with the Pathfinder team (A-7, optional) |
| **Claude (Anthropic)** | Claude Code on devices (launched by Creator). Model access behind the AI gateway (Anthropic API key pool). | Claude Code points at the gateway (custom base URL + builder token). The gateway forwards with an upstream from the pool. | AI gateway only | Decided by the owner for internal use (D-01, ADR-010) |
| **Cloud-provider Claude (Bedrock / Vertex)** | Optional upstream tier (capacity, credits, failover) | Gateway provider adapter | AI gateway only | Option (D-01) |
| **Other LLM providers** | Optional upstream tier (cost, open models, failover) | Gateway translation adapter (Anthropic Messages ⇄ provider API) | AI gateway only | Option, capability-gated (D-01, A-9) |
| **Mobbin** | Design inspiration, through the design gateway | The design gateway calls Mobbin (API/MCP) with FaithTech's single organisation account | Design gateway only | Decided (C-10). Licence and API to validate (A-3). |
| **GitHub (FaithTech org)** | Team repos, CI/CD | A FaithTech GitHub App used by the orchestrator: validate usernames, create repos from template, invite/remove collaborators, set workflow secrets, receive webhooks | Orchestrator (app key). Builders use their own GitHub accounts. | Decided (C-11) |
| **Kubernetes cluster** | Team pods | Orchestrator creates namespaces, quotas, network policies and deploy identities. The pipeline deploys. | Orchestrator, pipeline (namespace-scoped) | Direction decided (D-07) |
| **Database server** | One DB per team | Orchestrator creates DB + user per team | Orchestrator (admin), pod (team user) | Direction decided (D-08) |
| **DigitalOcean** | Infrastructure for the cluster and DB (assumed) | DO API / Terraform | FaithTech admin | To confirm (D-07) |
| **Miro** | Brainstorming board | Reuse the embedded board. Board per team via the Miro API if D-03 chooses that. | TBD | Open (D-03) |

## 11. Delivery plan and workstreams

| WS | Workstream | Deliverables | Requirements | Depends on |
| --- | --- | --- | --- | --- |
| W1 | **Distribution gateways** | Upstream decision and validation. Shared gateway core (builder auth, quotas, windows, metering, suspend). AI gateway (streaming proxy). Design gateway (hosted Mobbin MCP). Load test. | GW-*, DES-* | D-01, D-06, A-3 |
| W2 | **Creator terminal app** | `creator` for supported OSes: device setup (sign-in, Claude Code config, plugin + MCP install, GitHub invite check, repo clone, doctor, uninstall) and branded sessions (banner, pre-flight, status line, commands, voice) | INS-*, CRT-* | W1, D-12, D-15 |
| W3 | **Hosting + database platform** | Cluster setup, namespace template (quotas, network policies, ingress, TLS), database server, per-team DB provisioning | HOST-*, DATA-* | D-07, D-08 |
| W4 | **Git + CI/CD** | GitHub org + GitHub App, starter template repo, deploy workflow, repo-creation and membership-sync logic | GIT-* | W3, D-14 |
| W5 | **Orchestrator** | Team provisioning, repo creation and close jobs, state machine, retries, close report | PROV-*, CLS-*, COST-* | W1, W3, W4 |
| W6 | **PathCreators web app** | Event setup, registration, intake (incl. GitHub username step), team page with Create repository and checklist, console, audit log, own email sign-in (ADR-006) | EVT-*, REG-*, INT-*, TBX-*, OPS-* | — |
| W7 | **FaithTech skill + PathCreators MCP** | Skill content and versioning, MCP server for team context | SKL-*, GIT-09, HOST-05 | W4 |
| W8 | **Brainstorming access** | Miro board model and embedding | BRN-* | D-03 |
| W9 | **Event manager runbook** | Setup, monitoring, support, invite chasing, close-out procedures | OPS-* | W5, W6 |
| W10 | **Pilot** | One real team through the full lifecycle (§6), with fixes | All Musts | W1–W9 |

### Suggested milestones

1. **M0, spike (validate before building):**
   - Claude Code on a laptop talking to Claude through a minimal gateway with a per-builder token.
   - A minimal design-gateway MCP calling Mobbin with one org account.
   - A template repo created via the GitHub App, with a member invited by username, pushing and deploying to a namespace on a test cluster with a per-team database.

   This answers A-1 to A-5.
2. **M1, single-team path:** installer + both gateways + provisioning + repo creation working end to end for one team, created by hand in the web app.
3. **M2, event path:** registration, intake, console, many teams in parallel, quotas, membership sync, close.
4. **M3, pilot:** a full run with a real team (W10), then fixes.
5. **M4, launch** at the first event.

## 12. Open decisions

Listed in the order they block work. Each needs an owner and an answer. The recommendation is the author's starting position for discussion, not a decision.

| ID | Decision | Options | Recommendation | Blocks |
| --- | --- | --- | --- | --- |
| D-01 | **Upstream provider mix.** Which upstreams go in the pool, in which tier, and are they allowed? Options sit side by side behind the gateway (C-12). Claude subscription seats are out (ADR-010). API keys are the documented gateway path. Non-Claude models may handle Claude Code's tool use less well (A-9). | Anthropic API key pool / Enterprise agreement / cloud-provider Claude (Bedrock, Vertex) / other LLM providers (via translation) | **Tier 1: Anthropic API key pool** (one FaithTech org, a PathCreators workspace with spend limits, several keys for rate-limit headroom). **Tier 2: cloud-provider Claude** as failover and for any cloud credits. **Subscription seats: removed** (owner decision, ADR-010; not an option). **Other providers: off by default.** Enable per event only for models that pass the GW-15 capability test (useful for cost or open-model events). Ask Anthropic about non-profit or event credits. | W1, M0 |
| D-02 | **Mobbin distribution details:** which Mobbin plan, and whether non-builder participants also get web browsing through the gateway. | Org plan + MCP for builders only / org plan + MCP for builders + a search view on the team page for everyone | **Builders via MCP first (v1 Must). Add the team-page search view (DES-06) only if Mobbin's terms allow serving results to non-account holders.** Get the distribution model confirmed by Mobbin in writing before M0, as it's the main risk to C-10. | W1, DES-* |
| D-03 | **Miro model.** | Board per team / one shared board with a frame per team | **Board per team**, auto-created from a FaithTech template board via the Miro API, shared as "anyone with the link can edit" and embedded on the team page. Teams don't overwrite each other, and the board can be handed over at close. Fallback: shared board with frames if per-team boards need paid seats. | W8, BRN-02 |
| D-04 | **Scale target:** teams per event, team size, builders per team, events per year, overlapping events? | Small (≤10 teams) / medium (10–50) / large (50+) | **Design for medium (up to 50 teams × 6 members, about 300 builders, 2 overlapping events). Pilot with small.** Keep every size as configuration (NFR-07) so large is a capacity purchase, not a rebuild. | NFR-07, upstream capacity, cluster sizing |
| D-06 | **Quota unit and spend cap.** What a team's quota is measured in, its size per team, the spend cap amount, and the budget line. | Tokens / requests / cost | **Measure AI quota in cost** (tokens × model price), because the cap is in money. Show it to teams as "% of your AI budget used". Design quota is measured in requests. Set the amount after the pilot measures real usage. Until then use a placeholder budget per team with 80% and 100% alerts. | GW-05, COST-01 |
| D-07 | **Cluster details.** Provider, pod vs. deployment per team, ingress and domain scheme, image registry, resource sizes. | — | **DigitalOcean Kubernetes (DOKS).** One namespace per team holding one Deployment (so pods restart and redeploy cleanly) + Service + Ingress. A wildcard DNS record with cert-manager for TLS. DigitalOcean Container Registry. Fixed small resource limits per namespace. | W3 |
| D-08 | **Database details.** Engine, managed vs. self-hosted, size limits, and how builders reach their DB from their devices. | Direct access with IP allow-list / through a PathCreators tunnel / local DB for development, team DB only from the pod | **Managed PostgreSQL on DigitalOcean**, one database + role per team, small size limit. **Builders don't connect to the team DB from devices in v1.** The template ships a local Postgres (container) for development, migrations run in the pipeline, and the PathCreators MCP can later offer read-only inspection. Fewer exposed credentials, and the same flow for beginners and experts. | W3, DATA-02 |
| D-10 | **Close policy.** What happens to each team's repo, app and database after the event. | Repo: transfer to the team / archive in org. App: keep live N days / remove. DB: export / drop. | **Repo:** archive in the FaithTech org and offer a transfer to the leader's GitHub account for 30 days. **App:** keep live 14 days (useful for demos and judging), then remove. **DB:** offer a dump download on the team page, drop after 30 days. Members keep their local clones regardless. | CLS-02 |
| D-11 | **Team approval:** manual by the event manager, or automatic on registration up to max teams? | Manual / automatic | **Manual for the pilot and first event** (to catch bad data early), **then automatic up to max teams**, with the event manager able to reject. | Phase 4 |
| D-12 | **Supported devices:** OSes and versions, and the fallback for builders without a suitable laptop. | — | **macOS 13+, Windows 10/11, Ubuntu 22.04+.** The installer installs prerequisites such as git. Chromebooks and tablets are unsupported for builders, who can join as participants or pair with a teammate. Ask about devices in the intake so organisers can arrange loaners. | W2, NFR-09 |
| D-13 | **PathCreators identity:** URL/domain and how it appears inside Pathfinder. | Section of Pathfinder / sub-domain / separate app | **Sub-domain (e.g. `pathcreators.faithtech.com`) linked from Pathfinder's navigation, with PathCreators' own sign-in (ADR-006).** It keeps PathCreators deployable on its own while users feel they're in one ecosystem. | W6 |
| D-15 | **Creator name and command.** | "Creator" / `creator` (working name) / another name | **Keep "Creator" with the `creator` command**, shown as "PathCreators Creator · runs Claude Code". Run a trademark and command-name collision check before launch. | W2 |
| D-14 | **Repo membership type and visibility.** How members are added to the FaithTech org, and whether repos are public. | Org members vs. outside collaborators. Private vs. public. | **Outside collaborators with write access on the team repo only** (not org members), so they get no visibility into other repos and need no paid org seats. **Private during the event**, with an option for the team to make it public at close. Check the GitHub org plan's limits on private-repo collaborators (A-4). | W4, GIT-03, GIT-06 |

### Resolved decisions

| ID | Decision | Resolution |
| --- | --- | --- |
| D-02 (core) | Mobbin access model | **One Mobbin account for the whole organisation, distributed through the design gateway** (C-10). The remaining details are in D-02 above. |
| D-09 | Git access model | **Personal GitHub accounts.** Usernames are collected in the intake, and members are invited automatically when the team creates its repo (C-11). |
| D-05 | Which Claude Code builders get | **Creator, a FaithTech-branded wrapper** that launches the official Claude Code with FaithTech configuration through supported extension points (C-13). Plain `claude` keeps working (CRT-08). |

## 13. Assumptions to validate

Each needs a yes/no from the M0 spike or a vendor check before work commits.

| ID | Assumption | How to validate |
| --- | --- | --- |
| A-1 | Claude Code can be pointed at a custom gateway (base URL + bearer token) with no Anthropic login on the device, with full streaming and tool use. | Claude Code docs (LLM gateway configuration) + spike |
| A-2 | The chosen upstream (D-01) may legally back a multi-user gateway. Per Anthropic's terms checked on 2026-11-28, sharing subscription credentials is prohibited for individual plans, and the Team plan docs assume one person per seat. **Owner decision (ADR-010):** PathCreators is internal-only for the owner's own people and not distributed; it uses API credentials and provider-pool upstreams, never subscription seats. Anthropic confirmation is optional. | Closed by owner decision |
| A-3 | **Mobbin allows one organisation account to be distributed to many users through a FaithTech-run gateway, and exposes an API or MCP the gateway can call.** Limits (requests, seats, caching) are known. **Owner decision (ADR-010):** internal use, so the shared account proceeds; Mobbin confirmation is optional. | Spike (API/MCP and limits) |
| A-4 | A FaithTech GitHub App can validate usernames, create repos from a template, invite and remove outside collaborators, and receive invite-accepted webhooks. The org plan allows enough private-repo collaborators for the D-04 scale. | GitHub docs + spike |
| A-5 | One managed cluster and one database server can host the D-04 event size within the per-team cap. | Sizing estimate + spike |
| A-6 | The embedded Miro board (or per-team boards) can be opened and edited by members without their own Miro accounts. | Pilot |
| A-7 | PathCreators appears inside the Pathfinder ecosystem (navigation links). Sign-in no longer depends on Pathfinder: PathCreators has its own accounts (ADR-006). | Pathfinder team (optional) |
| A-8 | Claude Code can be fully branded and configured through supported extension points (plugin with skills/commands/hooks, status line, output style, settings, MCP), launched by a wrapper, within its licence and terms. | Claude Code docs + spike (E02.S1) + terms check |
| A-9 | Non-Claude models served through translation can run Claude Code sessions acceptably (tool use, streaming, long context) for at least one useful provider/model. | Spike with a scripted build task (E02.S1) |

**M0 outcomes (2026-11-29, ADR-013):**
- **A-1:** yes, against mock upstreams.
- **A-2 and A-3:** closed by owner decision (ADR-010).
- **A-4:** yes, against a fake GitHub (ADR-004).
- **A-5:** yes on k3d, with isolation verified (ADR-005).
- **A-6:** open until go-live, behind a switch (ADR-007).
- **A-7:** a navigation link only.
- **A-8:** yes (ADR-009).
- **A-9:** plausible, and gated per event by GW-15 (ADR-008).

Risks that remain until go-live are listed in `docs/ops/go-live.md`.

## 14. Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Upstream Claude model not permitted or too costly (D-01, A-2) | Core model blocked or over budget | Resolve D-01 first. Build the gateway so the upstream is pluggable (API key pool, cloud provider, other providers). Owner accepted the terms risk for internal use (ADR-010). |
| Mobbin's licence doesn't permit distribution from one org account (A-3) | C-10 blocked | Owner accepted the risk for internal use (ADR-010); written confirmation optional. Fallback: drop the MCP and link teams to Mobbin's free tier, or negotiate a non-profit/event licence. |
| AI gateway outage during an event | All builders lose Claude at once | NFR-05 redundancy, health alerts, a tested failover procedure in the runbook. |
| Builders arrive without a GitHub account or never accept the invitation | Can't push, so the team can't deploy | GitHub username step in the intake (INT-02), reminders (INT-05), invite status on the team page and console (GIT-05), installer check (INS-06), runbook step to chase invites before the event. |
| Device diversity (OS, permissions, corporate laptops) breaks the installer | Builders can't start | D-12 support matrix, intake device question, `doctor` command, onboarding before event day, loaner fallback. |
| A builder token is shared outside the team | Unauthorised use of FaithTech capacity | Per-builder tokens, anomaly flagging (NFR-04), instant suspend (GW-08), expiry at close. |
| One team consumes disproportionate capacity | Other teams slowed | Per-team quotas and rate limits on both gateways (GW-06, DES-03), console alerts. |
| Cross-team access through cluster or DB misconfiguration | Security incident | NFR-02 isolation tests in the pilot, network policies, per-team DB credentials. |
| Participants lose work at close | Bad experience, lost output | Work lives on their devices and in git by design. Close policy D-10 and reminders (CLS-04). |
| Unknown Pathfinder constraints (auth, hosting, stack) | Schedule slip | A-7 early. PathCreators is a separate service with a thin integration point. |
| Non-Claude providers break Claude Code workflows (tool use, edits) | Poor builder experience on that tier | Capability gating (GW-15), off by default, used only as a tested fallback or opt-in tier. |
| A Claude Code update changes an extension point Creator relies on | Branded features break | Use only documented extension points. Pin the plugin per event. The pre-flight detects version issues. Smoke-test Creator against new Claude Code releases. |
| Branding is read as Anthropic endorsement or breaks terms | Legal / relationship risk | CRT-07 attribution, terms check before launch (A-8). |

## 15. Glossary

| Term | Meaning |
| --- | --- |
| **Pathfinder** | FaithTech's platform (pathfinder.faithtech.com). PathCreators is a sub-service of it. |
| **PathCreators** | The platform this project builds: the access and distribution layer that gives teams their tools. |
| **Toolbox** | The set of tools every team gets through PathCreators. |
| **Participant** | Anyone on a team, using the PathCreators web interface. |
| **Builder** | A participant who also uses Claude Code on their own device. |
| **Distribution gateway** | A PathCreators service between teams and one of FaithTech's organisation accounts. It enforces who, when and how much. There are two: the AI gateway and the design gateway. |
| **AI gateway** | The distribution gateway between builders' Claude Code and FaithTech's Claude upstream. |
| **Design gateway** | The distribution gateway (a hosted MCP endpoint) between builders' Claude Code and FaithTech's single Mobbin account. |
| **Organisation credential / upstream** | FaithTech's Claude or Mobbin credential behind a gateway. It never leaves the server side. |
| **Builder token** | The revocable credential the installer stores on a builder's device, tied to builder + team + event. It is used by both gateways. |
| **Distribution** | Sharing organisation capacity across teams by quota and time window, instead of allocating seats or accounts to teams. |
| **Installer (`creator setup`)** | The setup part of Creator: it sets up Claude Code, the plugin, the skill, MCPs and the team repo on a builder's device. |
| **Team environment** | A team's namespace/pod, database, quotas and repository, created by the orchestrator (the repo on the team's request). |
| **Orchestrator** | The PathCreators background process that provisions team environments, creates repos, syncs membership and closes everything down. |
| **FaithTech skill** | The Claude Code skill that guides teams from idea to deploy. |
| **MCP** | Model Context Protocol: how Claude Code connects to external tools such as the design gateway or the PathCreators MCP. |
| **Creator** | PathCreators' branded builder terminal app (`creator`). It sets up the device and launches Claude Code with FaithTech's plugin, status line, commands and voice. |
| **FaithTech plugin** | The Claude Code plugin Creator installs: skill, slash commands, status line, output style, hooks, MCP config. |
| **Upstream provider pool** | The set of AI upstreams behind the AI gateway (API key pool, cloud Claude, other providers), chosen per request by the event's routing policy. |

---

## Appendix A — Traceability to the base doc

| Base doc item | Where it lives in v2 | Change |
| --- | --- | --- |
| §1 Summary | §1 | Named PathCreators. The AI is tunnelled to builders' devices. Hosting, DB and git added. Mobbin distributed. |
| §2 Problem statement | §2.1 | Condensed, meaning unchanged |
| §3 Who it's for | §3 | Participant vs. builder split. Team leader and FaithTech admin added. |
| §4 Desired outcome + three tests | §2.2–2.3 | Turned into goals and measurable metrics. Reclaiming reframed as distribution (G-4). |
| §5 Toolbox table: LLM | C-2, C-3, GW-*, INS-*, SKL-* | Claude Code on devices through the AI gateway |
| §5 Toolbox table: Hosting | C-5, HOST-*, GIT-*, D-07 | Kubernetes pod per team, deployed by CI/CD from GitHub. No cloud credentials on devices. |
| §5 Toolbox table: Design ("Mobbin plus its MCP") | C-10, DES-*, D-02, A-3 | **One org account, distributed through the design gateway** |
| §5 Toolbox table: Brainstorming | BRN-*, D-03, A-6 | Kept. Per-team model open (recommendation: board per team). |
| §5 Build decision ("no new platform") | C-1, §1 | **Revised:** no new end-user tools, but PathCreators is a new platform inside the Pathfinder ecosystem |
| §6 Access flow step 1 (register) | REG-*, INT-02 | GitHub username collected in the intake |
| §6 step 2 (1 team = 1 account) | C-3, Quota, BuilderToken | **Replaced:** each builder gets a token, each team quotas of shared capacity |
| §6 step 3 (seat with email + password + skill) | INS-02/03/04 | **Replaced:** device sign-in with a PathCreators account. No shared password. |
| §6 step 4 (members access the Toolbox) | GIT-01–05, INS-*, TBX-* | Team creates its repo (members auto-invited). Builders onboard through the installer, participants through the web app. |
| §6 step 5 (OTP forwarding) | — | **Removed:** no shared login means no codes to forward |
| §6 step 6 (remove access, rotate seats) | GW-07, DES-05, CLS-*, G-4 | **Reframed:** access ends at the gateways, and capacity is redistributed to the next event |
| §7.1 Team account model | W1, §5.1 | Became the distribution model |
| §7.2 Claude + skill | W1, W2, W7 | — |
| §7.3 Connect hosting | W3, W4 | Kubernetes + CI/CD instead of a hosting MCP |
| §7.4 Design access | W1 (design gateway) | Moved into the distribution gateways workstream |
| §7.5 Brainstorming | W8 | — |
| §7.6 Pathfinder Toolbox page | W6 (team page) | Adds Create repository and a readiness checklist |
| §7.7 Pre-event intake | INT-*, W6 | Device/OS and GitHub username steps added |
| §7.8 Event manager runbook | W9 | Adds invite chasing |
| §7.9 Pilot | W10, M3 | Preceded by the M0 spike |
| §8 Success criteria | §2.3 | Made measurable. Usage, cost, distribution and repo-readiness metrics added. |
| §9 Out of scope: database, Git | §4.1, DATA-*, GIT-* | **Now in scope** |
| §9 Out of scope: staging | §4.2 | Still out of scope |
| §9 Out of scope: own LLM, new tools, detailed guides | §4.2 | Unchanged |
| (new) installing on participants' devices | §4.1, INS-* | **In scope**: the installer |
| §10 Open questions: Hosting | C-5, D-07 | Kubernetes direction decided. DigitalOcean assumed. |
| §10 Open questions: Cost | C-9, D-06 | FaithTech pays, capped per team. Amount and quota unit open. |
| §10 Open questions: OTP | — | **Resolved by design:** not needed |
| §10 Open questions: Mobbin | C-10, D-02, A-3 | **Resolved:** one org account, distributed. Licence to validate. |
