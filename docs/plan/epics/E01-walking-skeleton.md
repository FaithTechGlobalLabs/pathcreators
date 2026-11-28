# E01 — A running PathCreators skeleton

| | |
| --- | --- |
| **Outcome** | A thin PathCreators that runs end to end, locally and on staging, so every later story adds a slice to something that already works. |
| **Why in this order** | Nothing else can be demoed until the skeleton runs. It comes first. |
| **Requirements** | NFR-01, NFR-03, NFR-12 |
| **Depends on** | — |
| **Size** | 2 stories · 17 tasks · 19.5 ideal days |
| **Sprints** | S0 |

## The running story

> A developer clones the repo, runs `just up`, and sees the PathCreators web page reading a health status from the API and database. They open a PR: CI lints, tests and scans it for secrets, and once merged the same version is live on `staging`.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E01.S1 — A developer runs PathCreators locally with one command

> **As a** developer, **I want** to clone the repo and start the whole stack with one command, **so that** I can pick up any story on day one.

**Sprint:** S0 · **Delivers:** NFR-01 (secrets never in git) · **Estimate:** 8d

**Depends on:** — · **Zones:** root, be-core, fe-shell, cli-core

**Acceptance criteria**

- `just up` starts Postgres, Redis, Mailpit, the API and the web app
- The web page shows the API health, read through the database
- `just test` and `just lint` pass for backend, frontend and CLI
- `.secrets/` is git-ignored, `just check-secrets` validates it against `config/secrets.manifest.yaml`, and gitleaks blocks a committed secret
- **Extension points exist so parallel agents add files instead of editing shared ones:** API routers, frontend routes, team-page sections, console panels, CLI commands, installer setup steps and doctor checks are auto-registered. Each module has its own settings class.

**Demo:** A fresh clone on a clean laptop, `just up`, and the browser shows "API: healthy · DB: connected".

**Tasks**

- [x] **E01.S1.T1** Initialise the git repo and monorepo layout (backend/, frontend/, cli/, infra/, skill/, templates/, config/, docs/adr/) with a root README · 0.5d · deps: —
- [x] **E01.S1.T2** Secrets convention: `.gitignore` check, `config/secrets.manifest.yaml`, `just check-secrets`, gitleaks pre-commit hook · 1d · deps: E01.S1.T1
  - Layout and rules: implementation-plan §6. The root `.gitignore` already exists.
- [x] **E01.S1.T3** Backend scaffold: uv, FastAPI app factory, pydantic-settings with `secrets_dir=.secrets`, `/healthz`, structlog + request IDs, ruff/mypy/pytest · 1d · deps: E01.S1.T2
- [x] **E01.S1.T4** Database layer: async SQLAlchemy 2, Alembic, base model (UUID PKs, timestamps), first migration, testcontainers fixtures · 1d · deps: E01.S1.T3
- [x] **E01.S1.T5** Frontend scaffold: Vite + React + TS (pnpm), ESLint/Prettier, Vitest, Tailwind, React Router, TanStack Query; a health page calling the API · 1d · deps: E01.S1.T3
- [x] **E01.S1.T6** Creator CLI scaffold: Go module, cobra, `creator version`, GoReleaser config, cross-compile for macOS/Windows/Linux · 1d · deps: E01.S1.T1
- [x] **E01.S1.T7** Local stack: docker-compose (Postgres, Redis, Mailpit), justfile (`up`, `test`, `lint`, `check-secrets`), k3d helper script · 1d · deps: E01.S1.T3, E01.S1.T5
- [x] **E01.S1.T8** Engineering conventions: branching, commit style, PR template, review rules, ADR template, parallel-work protocol (dependencies.md) · 0.5d · deps: E01.S1.T1
- [x] **E01.S1.T9** Extension points for parallel work: auto-discovered API routers, `import.meta.glob` frontend routes, team-page section and console panel registries, CLI command / setup-step / doctor-check registries, per-module settings classes, migration-head CI check · 1d · deps: E01.S1.T3, E01.S1.T5, E01.S1.T6

### E01.S2 — Every merged change is checked and live on staging

> **As a** delivery team, **I want** every merged change to be tested and deployed to staging automatically, **so that** every demo runs on the real thing.

**Sprint:** S0 · **Delivers:** NFR-03, NFR-12, DATA-04 (platform DB) · **Estimate:** 11.5d

**Depends on:** E01.S1 · **Zones:** ci, infra-tf, helm-platform

**Acceptance criteria**

- CI runs lint, type-check, tests, gitleaks and dependency audits for backend, frontend and CLI on every PR
- `terraform apply` builds staging from scratch: DOKS (system + teams node pools), registry, managed Postgres ×2, Redis, DNS
- Merging to `main` deploys to `staging.pathcreators.<domain>` with valid TLS within 15 min. Migrations run as a pre-deploy job.
- A platform DB backup can be restored

**Demo:** Merge a one-line copy change and watch it appear on staging.

**Tasks**

- [~] **E01.S2.T1** PathCreators CI (GitHub Actions): lint, type-check, tests, gitleaks, pip-audit / pnpm audit / govulncheck · 1.5d · deps: —
- [~] **E01.S2.T2** Environment definitions (local / staging / production), config matrix and domains (D-13 default) · 0.5d · deps: —
- [ ] **E01.S2.T3** Terraform: DO project, VPC, DOKS with system + teams node pools, container registry, managed Postgres ×2 (platform, team DBs), managed Redis, DNS · 3d · deps: E01.S2.T2
- [ ] **E01.S2.T4** Cluster add-ons: Envoy Gateway (Gateway API, ADR-012), cert-manager with wildcard DNS-01, metrics-server · 2d · deps: E01.S2.T3
- [ ] **E01.S2.T5** PathCreators Helm chart: web, api, worker, gateway; secrets mounted as files with the same names as `.secrets/` · 2d · deps: E01.S2.T4
- [ ] **E01.S2.T6** CD: build/push images, deploy staging on `main`, production on tag, migrations as a pre-deploy job · 1.5d · deps: E01.S2.T1, E01.S2.T5
- [ ] **E01.S2.T7** OpenAPI → TypeScript client generation wired into the frontend build and CI contract check · 0.5d · deps: E01.S2.T1
- [ ] **E01.S2.T8** Backups and a restore drill for the platform DB · 0.5d · deps: E01.S2.T3
