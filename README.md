# PathCreators

PathCreators is a sub-service of FaithTech's Pathfinder platform. It gives every team at a FaithTech build night a ready-to-use toolbox: **Creator** (a branded terminal app that launches Claude Code), AI access through the PathCreators AI gateway, a GitHub repo with CI/CD, a Kubernetes pod and database per team, design inspiration, a Miro board, and a web app and console to run the event.

## Quick start

Needs Docker, [just](https://just.systems), [uv](https://docs.astral.sh/uv/), Node 22 + pnpm 9, Go 1.27 and gitleaks. Works on Linux and macOS (stock bash 3.2 is fine); on Windows use WSL 2.

```sh
just up              # Postgres, Redis, Mailpit, the API and the web app
```

`just up` and `just test` also switch on the gitleaks pre-commit hook for your clone (`just install-hooks` does it on its own), so secrets are blocked before they reach a commit.

Open <http://127.0.0.1:58173>: it shows **API: healthy · DB: connected**. `just down` stops everything.
`just lint` and `just test` must pass before you open a pull request. Details: [`docs/engineering/local-development.md`](docs/engineering/local-development.md).

## Where to start

- **Plan and progress:** [`docs/plan/index.md`](docs/plan/index.md)
- **Requirements:** [`docs/requirements-v2.md`](docs/requirements-v2.md)
- **How the work is split between parallel agents:** [`docs/plan/dependencies.md`](docs/plan/dependencies.md)
- **Engineering conventions and extension points:** [`docs/engineering/`](docs/engineering/README.md)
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

## Thanks

> "Freely you have received; freely give." (Matthew 10:8)

PathCreators is a gift to the FaithTech community, shared freely for anyone who builds technology to serve people and the Church.

It began at a FaithTech hackathon, where a small team (Kristaps Kujres, John Issac, Mark Agaibi and Bisharah Estephan) brainstormed the idea and wrote the brief that shaped everything here. FaithTech's Pathfinder platform, and its call to build redemptive technology, gave it its purpose and its look. Bisharah volunteered to build it, with AI agents (Claude) writing, reviewing and testing the code, and people from the FaithTech community tested it and made it better.

If it helps you, use it, improve it and pass it on. Every contribution is welcome.

*Soli Deo gloria.*

## License

Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): personal use, nonprofits, charities, churches, schools and research are all welcome. Selling it, or using it for commercial purposes, isn't permitted.
