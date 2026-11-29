# Zones — shared write areas

A **zone** is a shared part of the codebase that more than one story writes. Two stories that declare the same **exclusive** zone must never run at the same time. The orchestrator enforces this with [`tools/dag.py`](./tools/dag.py) (see [`dependencies.md`](./dependencies.md)).

Code a story creates inside **its own** feature folder doesn't need a zone. For example `backend/src/pathcreators/<feature>/`, `frontend/src/features/<feature>/`, a new `cli/internal/setup/steps/<step>.go` or `cli/internal/doctor/checks/<check>.go`, a new team-page section file or a new email template are all private. The extension points from **E01.S1.T9** exist so that most work is private.

`tools/dag.py` parses the table below (columns: zone, type, paths, rule). Add new zones here before using them in an epic file.

| Zone | Type | Paths | Rule |
| --- | --- | --- | --- |
| root | exclusive | `justfile`, `docker-compose.yml`, `README.md`, `.gitignore`, `pyproject` / `package.json` / `go.mod` roots | Created by E01.S1. Later stories only add dependencies, under the dependency-file protocol below. |
| be-core | exclusive | `backend/src/pathcreators/{app.py,settings.py,db/base.py}` | App factory and base settings. Features register through extension points instead. |
| be-auth | exclusive | `backend/src/pathcreators/security/auth/**`, `.../domain/users/**` | Sign-in, sessions, roles |
| be-audit | exclusive | `backend/src/pathcreators/domain/audit/**` | Audit service. Other code only calls it. |
| be-email | exclusive | `backend/src/pathcreators/integrations/email/*.py` | Mail transport. Templates are per-file (private). |
| be-outbox | exclusive | `backend/src/pathcreators/outbox/**` | Domain-event outbox and subscriber registry (created by E05.S4). Subscribers are private `<feature>/subscribers.py` files. |
| be-jobs | exclusive | `backend/src/pathcreators/jobs/**` | Worker entrypoint and job framework. Jobs themselves are private. |
| be-device-auth | exclusive | `backend/src/pathcreators/security/device/**` | Builder tokens and device flow |
| be-credentials | exclusive | `backend/src/pathcreators/security/credentials/**` | Encrypted org-credential store |
| be-pricing | exclusive | `backend/src/pathcreators/domain/pricing/**` | Model price table, cost maths |
| domain-events | exclusive | `backend/src/pathcreators/domain/events/**`, `.../api/events/**` | The Event entity and its API |
| domain-teams | exclusive | `backend/src/pathcreators/domain/teams/**`, `.../api/teams/**` | Team, Membership, approval |
| domain-intake | exclusive | `backend/src/pathcreators/domain/intake/**`, `.../api/intake/**` | Intake entity and API |
| gateway-core | exclusive | `backend/src/pathcreators/gateway/{access,quota,window}/**`, `backend/src/pathcreators/gateway/app.py` | Access-check pipeline, quotas, windows (shared by the AI and design gateways) |
| gateway-proxy | exclusive | `backend/src/pathcreators/gateway/proxy/**` | Anthropic streaming proxy |
| gateway-providers | exclusive | `backend/src/pathcreators/gateway/providers/**`, `.../domain/upstreams/**` | Upstream pool, routing policy, provider adapters, translation |
| gateway-metering | exclusive | `backend/src/pathcreators/gateway/metering/**` | Usage records |
| orchestrator-core | exclusive | `backend/src/pathcreators/orchestrator/{state,framework}/**` | State machine and reconciler framework. Reconcilers are private files. |
| int-github | exclusive | `backend/src/pathcreators/integrations/github/**` | GitHub App client |
| int-k8s | exclusive | `backend/src/pathcreators/integrations/kubernetes/**` | Kubernetes client |
| fe-shell | exclusive | `frontend/src/app/**`, `frontend/src/theme/**` | App shell, router root, theme |
| fe-components | exclusive | `frontend/src/components/**` | Shared design-system components. Feature-only components stay in the feature folder. |
| fe-events | exclusive | `frontend/src/features/events/**` | Event screens |
| fe-intake | exclusive | `frontend/src/features/intake/**` | Intake wizard |
| fe-team-page-shell | exclusive | `frontend/src/features/team-page/{TeamPage.tsx,layout/**,registry.ts}` | Team page frame. Sections in `team-page/sections/<name>.tsx` are private. |
| fe-console-shell | exclusive | `frontend/src/features/console/{Console.tsx,layout/**,overview/**,registry.ts}` | Console frame and overview. Panels in `console/panels/<name>.tsx` are private. |
| cli-core | exclusive | `cli/cmd/root.go`, `cli/cmd/registry.go`, `cli/internal/{config,keychain,setup/framework,doctor/framework,registry,launch}/**` | Creator root command, default launch, config, setup framework. Steps and checks are private files. |
| creator-plugin | exclusive | `creator-plugin/**` | FaithTech Claude Code plugin: commands, status line, output style, hooks, bundled skill |
| ci | exclusive | `.github/workflows/**` | Platform CI/CD workflows |
| infra-tf | exclusive | `infra/terraform/**` | Infrastructure as code |
| helm-platform | exclusive | `infra/helm/pathcreators/**` | Platform chart |
| helm-team | exclusive | `infra/helm/team-namespace/**` | Team namespace chart |
| template-repo | exclusive | `templates/team-repo/**` | Starter repo for teams |
| skill | exclusive | `skill/faithtech/**` | FaithTech skill |
| docs-requirements | exclusive | `docs/requirements-v2.md` | Requirements doc |
| docs-brand | exclusive | `docs/brand/**` | Brand guide and tokens |
| docs-runbook | exclusive | `docs/runbook/**` | Event manager runbook |
| db-migrations | serial-merge | `backend/src/pathcreators/db/migrations/versions/**` | Any story may add a migration. The merge queue lands one at a time, and the agent re-points `down_revision` to the current head on rebase. CI fails on multiple heads. |
| api-client | derived | `frontend/src/api/generated/**` | Never edited by hand. Regenerated from OpenAPI after rebase. On conflict, take either side and regenerate. |
| dependency-files | serial-merge | `backend/uv.lock`, `frontend/pnpm-lock.yaml`, `cli/go.sum` | On conflict, keep main's lockfile, re-add your dependency and re-lock. |
| secrets-manifest | serial-merge | `config/secrets.manifest.yaml` | Append-only entries. On conflict, keep both. |
| plan-status | orchestrator-only | `docs/plan/epics/**`, `docs/plan/index.md`, `docs/plan/dependencies.*` | **Agents never edit these.** Only the orchestrator changes task status on `main`. |
