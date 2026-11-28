# PathCreators — Implementation Plan

| | |
| --- | --- |
| **Version** | 1.2 (draft) — epics → stories → tasks; provider pool and Creator added |
| **Date** | 2026-11-28 |
| **Input** | [`../requirements-v2.md`](../requirements-v2.md) v2.2. Requirement IDs (`GW-03`, `INS-06` …) and decision IDs (`D-01` …) refer to that doc. |
| **Tracking** | [`index.md`](./index.md) (progress), [`sprints.md`](./sprints.md), [`epics/`](./epics/), [`dependencies.md`](./dependencies.md) (parallel agents) |

---

## 1. Purpose

This plan turns the v2 requirements into something a team can execute:

- the technology choices
- how the code is organised
- how secrets are handled
- the order of work, and when each milestone counts as done

Work is broken into **epics → stories → tasks** as **vertical slices**:

- An **epic** is a user outcome. Epics are ordered so PathCreators grows as one running story.
- A **story** ("As a … I want … so that …") delivers a running, demoable slice on staging, with acceptance criteria.
- **Tasks** are the build steps of one story, across backend, frontend, CLI and infrastructure, in build order.

Stories (not tasks) are scheduled into **sprints**, so every sprint review demos working software. Progress is tracked in the epic files and rolled up into `index.md`.

## 2. Guiding principles

1. **Validate before building.** The architecture rests on several vendor assumptions (Anthropic terms, Mobbin licence, GitHub App limits). Sprint 0–1 validation stories (E02) must settle them before the gateways and orchestrator are built for real.
2. **Thin layer, existing tools.** PathCreators distributes and orchestrates. It does not re-implement Claude Code, GitHub, Kubernetes or Mobbin.
3. **One source of truth per fact.** Desired state lives in the PathCreators database. Workers reconcile external systems (GitHub, cluster, DB server) towards it, idempotently.
4. **Secrets never leave the server side,** and never enter git (§6).
5. **Everything is configuration.** Event sizes, quotas, limits and prices are data, not code (NFR-07).
6. **Beginner-first UX.** Every screen and CLI message is written for someone who has never built (NFR-08).

## 3. Technology stack

### 3.1 Decided by the product owner

| Layer | Choice |
| --- | --- |
| Backend | **Python + FastAPI** |
| Frontend | **React + Vite + TypeScript** |

### 3.2 Decided in this plan

Each choice can be revisited through an ADR (`docs/adr/`). Alternatives are listed so the trade-off is visible.

| Concern | Choice | Why | Alternatives considered |
| --- | --- | --- | --- |
| Python runtime and tooling | Python 3.12, **uv** (deps/venv), **ruff** (lint/format), **mypy** (types), **pytest** | Fast, modern, one tool per job | Poetry, pip-tools |
| Web framework add-ons | **Pydantic v2**, **pydantic-settings** (reads `.secrets/` via `secrets_dir`) | Native to FastAPI. The secrets-dir feature matches the `.secrets/` convention exactly. | dynaconf |
| ORM / migrations | **SQLAlchemy 2.0 (async)** + **Alembic** | Mature, typed, async | SQLModel, Tortoise |
| Platform database | **PostgreSQL 16** (DigitalOcean Managed) | Relational data, row locking for job safety, JSONB where needed | — |
| Cache, counters, rate limits | **Redis 7** (DigitalOcean Managed) | Gateway hot path: quota counters, token-bucket rate limits, auth cache with fast invalidation (GW-06, GW-08) | Postgres-only (too slow on the hot path) |
| Background jobs / orchestrator | **Procrastinate** (Postgres-backed task queue) | Retries, scheduled and periodic jobs, async. Uses the Postgres we already run, and jobs commit in the same transaction as state changes. | Celery + Redis, ARQ, Temporal (too heavy for v1) |
| AI gateway | **FastAPI + httpx** streaming proxy (SSE passthrough) with a **provider-adapter interface** | Full control over builder auth, quotas, windows and metering. Small surface area. | LiteLLM proxy (to be compared in E02.S1) |
| Upstream provider pool | Adapters for the **Anthropic API key pool**, **cloud-provider Claude** (Bedrock via boto3, Vertex via google-auth), and **other providers** through an Anthropic-Messages ⇄ provider translation layer (reuse LiteLLM's translation as a library if the ADR-008 spike favours it). Routing policy and health in Redis. | One interface, many upstreams. Failover and cost choice become configuration (C-12). | Single upstream (rejected: no resilience, no cost choice) |
| Design gateway + PathCreators MCP | **Official MCP Python SDK**, Streamable HTTP transport, mounted in the gateway service | Standard way for Claude Code to reach hosted tools | Custom REST + local MCP shim |
| Auth (web) | **PathCreators' own accounts**: email **magic link + one-time code** behind an `IdentityProvider` interface (ADR-006), server-side sessions (secure cookies) | Owner decision: no dependency on Pathfinder auth. No passwords to store or reset. Sessions keep tokens off the browser. Another provider (e.g. Pathfinder OIDC) can be added later as a second `IdentityProvider`. | Pathfinder OIDC (rejected by owner: not available, adds a dependency); email + password (rejected for v1: hashing, resets, lockout); JWT in localStorage (rejected) |
| Auth (CLI) | **OAuth 2.0 Device Authorization Grant (RFC 8628)** issued by PathCreators. The builder token is stored hashed server-side. | No passwords in the terminal (INS-02) | Copy-paste tokens |
| Org credential storage | **Envelope encryption** in Postgres (AES-GCM via `cryptography`). Master key from `.secrets/` locally, a Kubernetes Secret in clusters. | Credentials are rotatable data and never returned by the API (NFR-01) | HashiCorp Vault (later, if needed) |
| Frontend libraries | **React Router**, **TanStack Query**, **react-hook-form + Zod**, **Tailwind CSS** + **shadcn/ui** (themed from the Pathfinder brand discovery, E03.S1), **pnpm** | Productive and accessible primitives, easy to theme | MUI, Chakra |
| API contract | FastAPI OpenAPI → **openapi-typescript** generated client | Typed frontend without hand-written DTOs | orval |
| Frontend testing | **Vitest** + **Testing Library**, **Playwright** (e2e) | Native to Vite | Jest, Cypress |
| **Creator** (builder terminal app) | **Go** (single static binary `creator`) + **cobra**, **go-keyring**, **lipgloss** (branded terminal output), released with **GoReleaser**. Bootstrap one-liners in `sh` and PowerShell. `creator setup` configures the device. `creator` runs the pre-flight and `exec`s the official Claude Code with FaithTech settings. | No runtime needed on participants' devices. Cross-compiles to macOS, Windows and Linux. OS keychain support. Never modifies Claude Code. | Python (needs a runtime), Node, pure shell, forking Claude Code (rejected: licence, update burden) |
| FaithTech Claude Code plugin | A Claude Code **plugin** (skill, slash commands, hooks, output style) plus a **status line** command served by `creator statusline`. Versioned and pinned per event. | Branding and FaithTech behaviour through supported extension points (A-8) | Wrapping the TUI (rejected: fragile) |
| GitHub integration | **GitHub App** (FaithTech org) via **githubkit**, webhooks with signature checks | Fine-grained permissions, invite webhooks (A-4) | PyGithub + PAT (rejected: personal tokens) |
| Kubernetes integration | Official **kubernetes** Python client (orchestrator), **Helm** charts (platform + team namespace template) | Standard | Pulumi |
| Infrastructure | **DigitalOcean**: DOKS, Managed Postgres (×2: platform and team DBs), Managed Redis, Container Registry, DNS. Defined with **Terraform**. | Earlier hosting decision. IaC for repeatability. | AWS |
| Cluster add-ons | **Envoy Gateway** (Gateway API, ADR-012), **cert-manager** (wildcard TLS via DNS-01), **metrics-server** | Gateway API is the maintained successor; ingress-nginx was retired in 2026-03 | ingress-nginx (retired), Traefik, NGINX Gateway Fabric |
| Team CI/CD | **GitHub Actions** in the team template repo, deploying with a namespace-scoped identity | Lives next to the team's code (GIT-07) | Argo CD (later) |
| Platform CI/CD | **GitHub Actions** for the PathCreators repo: lint, test, build images, deploy staging/prod | Same tooling as the teams | — |
| Email | Transactional provider behind an SMTP interface (provider TBD; reuse Pathfinder's if it has one). **Mailpit** locally. | Swappable | — |
| Observability | **structlog** (JSON logs), **Prometheus** metrics (`/metrics`) + Grafana, **Sentry** for errors, uptime checks | Enough for v1 SLOs (NFR-05, NFR-12) | Full OpenTelemetry (later) |
| Load testing | **k6** | Scriptable SSE/HTTP load for the gateway | Locust |
| Secret scanning | **gitleaks** (pre-commit + CI) | Second guard behind `.gitignore` | trufflehog |
| Local dev | **Docker Compose** (Postgres, Redis, Mailpit), **k3d** (local Kubernetes for orchestrator tests), **just** task runner | One command to start | Make |

## 4. Architecture → deployables

```mermaid
flowchart TB
    subgraph Repo["PathCreators monorepo"]
        FE["frontend/ (React + Vite + TS)"]
        BE["backend/ (Python package: pathcreators)"]
        CLI["cli/ (Go)"]
        INFRA["infra/ (Terraform + Helm)"]
        SKILL["skill/ (FaithTech skill)"]
        TPL["templates/team-repo/ (source of the GitHub template repo)"]
    end

    subgraph Runtime["Deployables (DOKS, namespace pathcreators-system)"]
        WEBUI["web: static frontend (nginx)"]
        API["api: FastAPI app (web + admin API, webhooks)"]
        WORKER["worker: Procrastinate (orchestrator, reminders, close jobs)"]
        GWS["gateway: FastAPI (AI gateway) + MCP (design gateway, PathCreators MCP)"]
    end

    FE --> WEBUI
    BE --> API
    BE --> WORKER
    BE --> GWS
    CLI -->|"GitHub Releases + PathCreators download endpoint"| DEV["Builder devices"]
```

- **`api`, `worker` and `gateway` share one Python package** (`backend/src/pathcreators/`). Each has its own entrypoint, so they scale and deploy separately. The gateway sits on the hot path and runs at least 2 replicas (NFR-05).
- **Team workloads run in separate namespaces on a separate node pool** from `pathcreators-system`.
- **Team databases live on a separate managed Postgres cluster** from the platform DB.

## 5. Repository layout

```
pathcreators/                      # this repository (pathfinder-hackathon-management)
├── backend/
│   ├── pyproject.toml             # uv-managed
│   ├── src/pathcreators/
│   │   ├── api/                   # FastAPI routers (web, admin, webhooks, device auth)
│   │   ├── gateway/               # AI gateway proxy, quota, metering
│   │   ├── mcp/                   # design gateway + PathCreators MCP tools
│   │   ├── orchestrator/          # reconcilers: namespace, database, repo, quotas, close
│   │   ├── integrations/          # github, kubernetes, mobbin, miro, anthropic, email
│   │   ├── domain/                # models, services, state machines
│   │   ├── db/                    # SQLAlchemy models, Alembic migrations
│   │   ├── security/              # auth, permissions, envelope encryption
│   │   └── settings.py            # pydantic-settings (env + .secrets/)
│   └── tests/
├── frontend/                      # React + Vite + TS (pnpm)
│   └── src/{app,components,features,lib,api}/
├── cli/                           # Go module: Creator (`creator` binary)
│   ├── cmd/  internal/  scripts/install.sh  scripts/install.ps1
├── creator-plugin/                # FaithTech Claude Code plugin (commands, hooks, output style, bundled skill)
├── skill/faithtech/               # SKILL.md + supporting files (versioned)
├── templates/team-repo/           # starter template pushed to the GitHub template repo
├── infra/
│   ├── terraform/                 # DO project, VPC, DOKS, DBs, Redis, registry, DNS
│   └── helm/{pathcreators,team-namespace}/
├── config/secrets.manifest.yaml   # list of every secret (names + descriptions, no values)
├── docs/                          # requirements, plan, adr, brand
├── .secrets/                      # git-ignored local secrets (see §6)
├── docker-compose.yml
└── justfile
```

## 6. Secrets management

### 6.1 Rules

- **Locally, all secrets live in `./.secrets/`, which is git-ignored** (`.gitignore` also blocks `.env*`, `*.pem`, `*.key`, `*.tfstate`, kubeconfigs).
- **gitleaks** runs as a pre-commit hook and in CI as a second guard.
- **One secret per file. The file name is the setting name.** `pydantic-settings` reads them with `secrets_dir=".secrets"`, so code never parses `.env` files for secrets.
- **`config/secrets.manifest.yaml` is committed.** It lists every secret: name, purpose, which environments need it, and who owns it. It never holds values. `just check-secrets` reports any missing files.
- **Staging and production don't use `.secrets/`.** The same names are mounted as files from Kubernetes Secrets (`/run/secrets/…`) into the pods, so the code path is identical. CI holds deploy-time secrets as GitHub Actions secrets or environments.
- **Organisation credentials** (Anthropic upstream, Mobbin) are stored encrypted in the platform DB through the admin UI (E06.S2.T1). `.secrets/` holds them only for local development and the spikes.

### 6.2 Expected local layout

```
.secrets/
├── README.md                       # explains the folder (ignored with it)
├── database_url                    # local Postgres DSN
├── redis_url
├── session_secret                  # web session signing
├── credentials_master_key          # envelope-encryption master key (32 bytes, base64)
├── builder_token_pepper            # HMAC pepper for hashed builder tokens
├── magic_link_secret               # signs email sign-in links / codes (ADR-006)
├── anthropic_api_key               # local/spike only; prod stores it via the admin UI
├── mobbin_api_key                  # shared org account (ADR-003, ADR-010)
├── github_app_id
├── github_app_private_key          # PEM contents (file has no extension on purpose)
├── github_webhook_secret
├── digitalocean_token              # Terraform / spikes only
├── miro_access_token               # depends on ADR-007
├── smtp_password
└── kubeconfig_staging              # path-free kubeconfig contents for k8s client (optional)
```

## 7. Environments

| Environment | Purpose | Where | Data |
| --- | --- | --- | --- |
| **local** | Development | Docker Compose + k3d. Secrets in `.secrets/`. | Seed data, fake GitHub org or sandbox org |
| **staging** | Integration, spikes, pilot rehearsal | DOKS (small), separate DO project, separate GitHub sandbox org | Test events only |
| **production** | Real events | DOKS, FaithTech GitHub org | Real users |

Domains are decided in D-13 (recommendation: `pathcreators.faithtech.com`, staging `staging.pathcreators.faithtech.com`, team apps `*.<event>.apps.pathcreators.faithtech.com`).

## 8. Delivery phases and milestones

| Milestone | Target (end of) | Exit criteria |
| --- | --- | --- |
| **M0 — Validated** | Sprint 1 | E01–E02 done; E03, E04 running. ADR-001 … ADR-007 accepted. Claude Code works through a spike gateway. Mobbin shared account approved by the owner (ADR-010) and its API/MCP proven. A GitHub App created a repo and invited a user. A sample app deployed to a team namespace with a per-team DB. Users sign in with their PathCreators accounts (email magic link) and form teams on staging. |
| **M1 — Single-team path** | Sprint 4 | E05–E09 done. One team goes end to end on staging: intake with GitHub usernames → approval → environment → builder installs and talks to Claude through the AI gateway → Create repository → clone → push → live app with its own DB, guided by the FaithTech skill, with a Miro board. |
| **M2 — Event path** | Sprint 5 | E10–E13 core stories done. Many teams in parallel: design gateway, Claude sees team context, guided team page with help, event manager overview and actions, close job and budget guards. |
| **M3 — Pilot-ready** | Sprint 6 | E14 done, plus the remaining E11/E12/E13 stories, skill approval (E09.S2) and the runbook (E15.S1). Isolation, load and observability done. Signed installer passes the device matrix. |
| **M4 — Launch** | Sprint 7 | E15 done: pilot run with a real team, fixes shipped, launch checklist signed off. |

**Critical path:**

1. E01 skeleton + staging
2. E02 vendor answers
3. E04/E05 teams and approval
4. **E06 builder talks to Claude** (end of S2)
5. E07 environment → repo → live app (M1, end of S4)
6. E12 console + E13 close (M2)
7. E14 hardening (M3)
8. E15 pilot (M4)

**External dependencies — start in Sprint 0, because answers take time:**
- Anthropic: terms and credits (E02.S1)
- Mobbin: licence (E02.S2)
- the Pathfinder team: auth (E02.S4)
- Miro: plan (E02.S4)
- code-signing certificates (E02.S4)
- FaithTech: brand assets (E03.S1)

## 9. Team and cadence assumptions

- **Sprints:** 2 weeks. 8 sprints (S0–S7), about 16 weeks to launch. S7 is deliberately light: pilot, fixes, buffer.
- **Assumed team:**
  - 2 backend engineers (Python)
  - 1 frontend engineer (React)
  - 1 platform/DevOps engineer, who also owns the Go CLI
  - a part-time content owner for the FaithTech skill and copy
  - a FaithTech product owner
- **Capacity: multi-agent delivery.** Work is built by many agents in parallel (see [`dependencies.md`](./dependencies.md)), so a sprint's capacity isn't set by headcount. Three things limit it:
  1. the **dependency chain:** the critical path is ~80 ideal days, about the length of the 16-week plan
  2. **zone conflicts:** stories that write the same zone run one after the other
  3. **review and merge throughput:** humans review every story through the merge queue

  Sprint loads of 30–40 ideal days are fine when the stories are spread across independent zones. The human team (below) reviews, decides and runs the pilot.
- **Estimates** are in ideal days and include tests. They are planning estimates, to be refined in sprint planning.
- **Ceremonies:** sprint planning, a mid-sprint check, demo + retro at sprint end. The demo always runs on staging.

## 10. Testing strategy

| Level | What | Tooling |
| --- | --- | --- |
| Unit | Domain services, state machines, quota maths, permission guards | pytest, Vitest, Go test |
| Integration | DB + jobs, GitHub App (recorded or sandbox org), Kubernetes reconcilers against k3d, gateway against a mocked Anthropic SSE server | pytest + testcontainers, k3d |
| Contract | OpenAPI schema diff in CI. Generated TS client must compile. | openapi-typescript, tsc |
| End to end | Web flows (registration → intake → create repo), CLI against staging | Playwright, scripted CLI runs |
| Security | Isolation suite (cross-namespace, cross-DB, cross-repo, cross-token), secret scanning, dependency audit | custom pytest suite, gitleaks, pip-audit, pnpm audit |
| Load | Gateway fairness and latency overhead (GW-06, NFR-06) | k6 |
| Device | Installer on macOS, Windows and Ubuntu (D-12 matrix) | manual matrix + CI smoke on hosted runners |

## 11. Definition of Ready / Done

**A story is Ready when:**
- it has the "As a … I want … so that …" statement
- its acceptance criteria and demo are written
- its requirement IDs are linked
- its tasks are listed in build order
- the stories it depends on are done or earlier in the same sprint
- any decision it needs (`D-xx`) is resolved or has an agreed default

**A task is Done when:**
- the code is merged with review
- tests are added and green in CI
- docs or ADRs are updated where behaviour changed
- its checkbox is ticked in its epic file and `index.md` has been regenerated

**A story is Done when:**
- all its tasks are done
- it is deployed to staging
- every acceptance criterion is demonstrably met
- its **demo** has been shown at the sprint review

**An epic is Done when** all its stories are done and its "running story" narrative can be walked through on staging.

## 12. Open decisions that gate stories

| Decision | Gates | Default if not decided by the gating sprint |
| --- | --- | --- |
| D-01 upstream provider mix | E06.S2, E06.S7 | **Decided by owner (ADR-010):** tier 1 Anthropic API key pool; tier 2 cloud Claude / other LLM server providers (others enabled per event after the GW-15 test). Subscription seats removed. |
| D-02 Mobbin details | E10.S1, E10.S3 | Builders via MCP only |
| D-03 Miro | E08.S1 | Board per team |
| D-04 scale | E01.S2 sizing, E14.S2 load targets | Medium (50 teams × 6) |
| D-15 Creator name / command | E06.S6 | "Creator" / `creator` |
| D-06 quota unit / cap | E06.S3, E13.S3 | Cost-based, placeholder cap |
| D-07 cluster | E01.S2, E07.S1 | DOKS as recommended |
| D-08 database | E07.S1, E07.S5 | Managed Postgres, no device access |
| D-10 close policy | E13.S2 | As recommended |
| D-11 approval | E05.S4 | Manual |
| D-12 devices | E05.S1, E14.S4 | macOS 13+, Windows 10/11, Ubuntu 22.04+ |
| D-13 identity / domain | E01.S2, E03.S2 | `pathcreators.faithtech.com` |
| D-14 repo membership | E07.S2 | Outside collaborators, private |

## 13. Risks to the plan

| Risk | Effect on plan | Response |
| --- | --- | --- |
| Vendor terms (Anthropic, Mobbin) | Owner accepted the risk for internal use (ADR-010) | Vendor emails are optional. Upstreams stay pluggable, so a change of upstream is configuration. |
| Email sign-in deliverability | Users can't sign in | Own accounts by owner decision (ADR-006). Use a transactional email provider with SPF/DKIM, show the one-time code as a fallback, and alert on bounce rates. |
| Code-signing certificates (Apple, Windows) take weeks | Installer friction (unsigned warnings) | Order in S0 (E02.S4.T3). Ship checksum-verified unsigned builds for the pilot if needed. |
| Thin team or part-time availability | Milestones slip | Scope is tagged Must/Should. Should-level stories (e.g. E10.S3) and S6 polish are the first to defer. Each story is a complete slice, so deferring one never leaves half-built layers behind. |

## 14. How to track progress

- **The epic files are the source of truth for task status.** In `epics/Exx-*.md`, change `[ ]` to `[~]` when a task starts and to `[x]` when it's done.
- **Regenerate the roll-up** after any status change: `python3 docs/plan/tools/update_progress.py`. It rewrites the progress sections of `index.md` (overall, milestones, sprints, epics, stories, in progress now).
- **Sprints** list story IDs in [`sprints.md`](./sprints.md). To move a story:
  1. move its line in `sprints.md`
  2. update its `**Sprint:**` line in the epic file
  3. re-run the script, which warns on any mismatch
- **Parallel agents:** the work is built by many agents at once. Every story declares `**Depends on:**` (what must be merged first) and `**Zones:**` (the shared code areas it writes, registered in [`zones.md`](./zones.md)). The orchestrator dispatches with `python3 docs/plan/tools/dag.py ready --json`, and follows the protocol in [`dependencies.md`](./dependencies.md):
  - one agent per story, in its own worktree
  - a claim-by-status lock
  - a merge queue
  - only the orchestrator edits plan status

  CI runs `dag.py check` and `update_progress.py --check`.
- **IDs are hierarchical:** epic `E06`, story `E06.S2`, task `E06.S2.T3`. New stories use the `### Exx.Sn — Title` heading. New tasks use the line format `- [ ] **Exx.Sn.Tm** Title · 1.5d · deps: …`, so the script can read them.
