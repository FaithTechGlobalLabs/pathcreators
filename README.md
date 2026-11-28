# PathCreators

PathCreators is a sub-service of FaithTech's Pathfinder platform. It gives every team at a FaithTech build night a ready-to-use toolbox: **Creator** (a branded terminal app that launches Claude Code), AI access through the PathCreators AI gateway, a GitHub repo with CI/CD, a Kubernetes pod and database per team, design inspiration, a Miro board, and a web app and console to run the event.

## Where to start

- **Plan and progress:** [`docs/plan/index.md`](docs/plan/index.md)
- **Requirements:** [`docs/requirements-v2.md`](docs/requirements-v2.md)
- **How the work is split between parallel agents:** [`docs/plan/dependencies.md`](docs/plan/dependencies.md)
- **Delivery status:** [`docs/ops/status.md`](docs/ops/status.md)

## Repository layout

| Folder | Contents |
| --- | --- |
| `backend/` | Python package `pathcreators` (FastAPI api, worker, gateway) |
| `frontend/` | React + Vite + TypeScript web app and console |
| `cli/` | Creator, the Go terminal app (`creator`) |
| `creator-plugin/` | FaithTech Claude Code plugin |
| `skill/` | FaithTech skill |
| `templates/` | Starter repo for teams |
| `infra/` | Terraform and Helm |
| `config/` | Committed configuration, including the secrets manifest (names only) |
| `docs/` | Requirements, plan, ADRs, brand, ops |

Secrets live only in `./.secrets/` (git-ignored). See implementation-plan §6.
