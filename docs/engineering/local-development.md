# Local development

## Prerequisites

| Tool | Version | Used for |
| --- | --- | --- |
| Docker with Compose v2 | recent | Postgres, Redis, Mailpit; testcontainers; k3d |
| [just](https://just.systems) | 1.40+ | task runner |
| [uv](https://docs.astral.sh/uv/) | recent | Python 3.12 and backend dependencies |
| Node.js | 22.12+ | frontend |
| pnpm | 9 | frontend dependencies |
| Go | 1.27 | Creator CLI |
| gitleaks | 8.x | secret scanning (pre-commit hook) |
| PostgreSQL client (`pg_dump`, `pg_restore`) | 16+ (the test server's major) | the team-close demo test copies a real database. On macOS `brew install postgresql@16` and put `$(brew --prefix postgresql@16)/bin` first on `PATH` (Homebrew doesn't link it) |
| GNU tar | 1.30+ | reproducible FaithTech plugin bundles (`creator-plugin/package.sh`). Linux has it; on macOS `brew install gnu-tar` (installs `gtar`) |
| k3d, kubectl | optional | local Kubernetes for orchestrator work |

## First run

```sh
git clone <repo> && cd pathfinder-hackathon-management
just up
```

Linux and macOS both work, including macOS's stock bash 3.2 and BSD tools (`just test`
checks the scripts stay that way). On Windows use WSL 2.

`just up`:

1. switches on the gitleaks pre-commit hook for this clone (`core.hooksPath=.githooks`)
   unless you already set a different hooks path, in which case it warns loudly,
2. checks that every port is free, before writing or starting anything,
3. creates any missing dev-only secrets in `.secrets/` (`just init-secrets`),
4. installs backend and frontend dependencies from the lockfiles,
5. starts Postgres, Redis and Mailpit with Docker Compose (project `pc`) and waits until
   they are healthy,
6. applies database migrations,
7. starts the API (uvicorn, auto-reload) and the web app (Vite) in the background, each as
   its own process group so `just down` stops them with all their children.

Open <http://127.0.0.1:58173>. You should see **API: healthy · DB: connected**.

| Service | URL / port |
| --- | --- |
| Web app (Vite) | <http://127.0.0.1:58173> |
| API | <http://127.0.0.1:58000> (OpenAPI docs at `/docs`, liveness `/healthz`, readiness `/readyz`, health `/api/health`) |
| Postgres | `127.0.0.1:58432`, database and user `pathcreators` |
| Redis | `127.0.0.1:58379` |
| Mailpit | SMTP `127.0.0.1:58025`, inbox <http://127.0.0.1:58026> |
| k3d API (optional) | `127.0.0.1:58443` |

Everything binds to `127.0.0.1`. If a port is taken, override it, for example
`PC_API_PORT=58001 PC_WEB_PORT=58174 just up`. Variables: `PC_POSTGRES_PORT`,
`PC_REDIS_PORT`, `PC_MAILPIT_SMTP_PORT`, `PC_MAILPIT_UI_PORT`, `PC_API_PORT`, `PC_WEB_PORT`,
`PC_K3D_API_PORT`. `just up` checks every port before it writes or starts anything. Changing
the Postgres or Redis port later is fine: `just up` (and `just init-secrets`) rewrite the
generated `.secrets/database_url` and `.secrets/redis_url` for the new port. Passwords are
never rewritten, and a URL you pointed somewhere else yourself is left alone.

## Everyday commands

| Command | What it does |
| --- | --- |
| `just` | list every recipe, including `backend::`, `frontend::` and `cli::` ones |
| `just up` / `just down` | start / stop the whole stack (`down` keeps the database volume) |
| `just reset` | stop everything and wipe the local database |
| `just status`, `just logs [api\|web]` | what is running; follow logs (`.run/*.log`) |
| `just lint` | ruff + mypy, ESLint + Prettier + tsc, gofmt + go vet + staticcheck |
| `just test` | hook check, secret guards, script portability, migration-head check, pytest, brand-token check, Vitest, Playwright browser tests (axe), go test. Needs no network; see [Browser tests](#browser-tests-one-time-setup) |
| `just fmt` | format everything |
| `just check-secrets` | compare `.secrets/` with the manifest (names only) |
| `just frontend::setup-e2e` | one-time download of the Chromium the browser tests use |
| `just frontend::theme` | regenerate the frontend theme and favicon from `docs/brand/tokens.json` |
| `just backend::migration "msg"` | autogenerate an Alembic migration |
| `just backend::worker` | run the background worker (jobs, outbox dispatch, reminders) against your stack; start the API with `PATHCREATORS_JOBS_OUTBOX_VIA_WORKER=true` to hand it outbox dispatch ([jobs README](../../backend/src/pathcreators/jobs/README.md)) |
| `just cli::build` / `just cli::build-all` | build `creator` for this machine / all six targets |
| `just k3d-up` / `just k3d-down` | create / delete the `pc-dev` cluster; `export KUBECONFIG=$(scripts/k3d.sh kubeconfig)`. k3d names its containers `k3d-pc-dev-*` (the `k3d-` prefix is imposed by k3d), not `pc-*` |

## Secrets

Secrets are files in `.secrets/` (git-ignored), one per secret, named after the setting. The
list lives in [`config/secrets.manifest.yaml`](../../config/secrets.manifest.yaml) and the
rules in [implementation-plan §6](../plan/implementation-plan.md#6-secrets-management).

- `just init-secrets` writes **dev-only** random values for the secrets the local stack
  needs (`local: generate` in the manifest). It never overwrites a file and never prints a
  value.
- Third-party secrets (`local: manual` or `optional`) come from their owner. Save the value
  as `.secrets/<name>`, with no extension.
- `just check-secrets` reports what is missing. `just check-secrets staging` checks a
  folder against the staging list.
- The backend reads secrets from `$PATHCREATORS_SECRETS_DIR` if set, otherwise from the
  repo's `.secrets/` and from `/run/secrets` (clusters). Environment variables
  (`PATHCREATORS_<NAME>`) override files, which is handy for one-off runs.

Never commit, paste or log a secret value. The gitleaks pre-commit hook and
`scripts/test-secret-guards.sh` (part of `just test`) back this up. `just test` fails if
this clone's hook is not active; `just install-hooks` fixes that.

## Browser tests (one-time setup)

`just test` ends the frontend part with `just frontend::e2e`: Playwright builds the web app
(`vite build`), serves it with `vite preview` on a free port, and checks the app shell and the
component gallery in Chromium at desktop (1440x900) and phone (390x844) size, in the dark and
the light theme. It runs axe (WCAG 2.1 A and AA plus best practices, NFR-10) and tests the
keyboard, the theme toggle and the phone menu. It answers `/api/health` itself, so no API or
database is needed.

The tests never download anything. Install the pinned Chromium headless shell once per machine:

```sh
just frontend::setup-e2e
```

Until you do, `just frontend::e2e` prints a loud SKIPPING banner and passes; with `CI` set it
fails instead. The browser goes to `~/.cache/ms-playwright` (or `$PLAYWRIGHT_BROWSERS_PATH`).
In CI, run `just frontend::setup-e2e --with-deps` and cache that folder.

Other frontend checks in `just test`:

- `just frontend::check-theme` fails if `docs/brand/tokens.css`, `frontend/src/theme/*.css` or
  `frontend/public/favicon.svg` is stale against `docs/brand/tokens.json`. Fix it with
  `just frontend::theme`. Never hand-edit those files or type colour values in components: use
  the token classes (`bg-card`, `text-link`). A Vitest guard rejects colour literals.
- Vitest runs vitest-axe on each component and on the shell.

Demo screenshots and an axe report: start a stack (`just up`), then
`PC_E2E_BASE_URL=http://127.0.0.1:58173 just frontend::screenshots`. They are written to
`frontend/e2e/screenshots/`.

## Tests that need a database

Backend tests under `backend/tests/db/` start a throwaway `postgres:16-alpine` container
with testcontainers. It is named `pc-test-pg-*`, published on `127.0.0.1` only, and removed
at the end of the run (the Ryuk reaper is disabled because it would publish a port on all
interfaces). To use an existing server instead, set an admin URL:

```sh
PATHCREATORS_TEST_DATABASE_URL=postgresql+asyncpg://user:<password>@127.0.0.1:58432/postgres just backend::test
```

A uniquely named database is created and dropped for the run.

## GitHub (fake, never the real one)

Locally there is no GitHub App, so the API answers GitHub questions (the intake's username
check) from an **in-memory fake**: it knows the usernames in `PATHCREATORS_GITHUB_FAKE_USERS`
(default `octo-pcdemo-x9`), and any other name "doesn't exist". For example
`PATHCREATORS_GITHUB_FAKE_USERS=octo-pcdemo-x9,maya-builds just up`.

To run the **real client** against a stand-in, start the fake GitHub server from `backend/`:

```sh
cd backend
uv run python -m tests.fakes.github --port 59330 --users octo-pcdemo-x9,maya-builds
```

It generates an App key and webhook secret for that run, writes them to
`.run/fakegithub/secrets/` (never `.secrets/`), and prints the three variables to export
before starting the API (`PATHCREATORS_GITHUB_API_URL`, `PATHCREATORS_GITHUB_ORG`,
`PATHCREATORS_SECRETS_DIR`). Test controls, on the same port:

- add a person: `curl -X POST http://127.0.0.1:59330/_fake/users -d '{"login": "daniel-pcdemo-x9"}'`
- rename one (the id stays): `curl -X POST http://127.0.0.1:59330/_fake/users/daniel-pcdemo-x9/rename -d '{"new_login": "daniel-makes"}'`
- simulate an outage: `curl -X POST http://127.0.0.1:59330/_fake/faults -d '{"kind": "server_error", "path_prefix": "/users/", "count": 5}'` (`kind` can also be `primary` or `secondary` for rate limits)

Backend tests start the same server on a free port with
`tests.fakes.github.running_fake_github()`. Staging and production refuse the fake mode and
plain-http GitHub URLs; see `backend/src/pathcreators/integrations/github/settings.py`.

## Running several stacks on one machine

Each git worktree has its own `.secrets/` and run directory. To run a second stack next to the default one, give it its own compose project name and ports:

```sh
COMPOSE_PROJECT_NAME=pc-e04s1 PC_POSTGRES_PORT=59000 PC_REDIS_PORT=59001 \
PC_MAILPIT_SMTP_PORT=59002 PC_MAILPIT_UI_PORT=59003 PC_API_PORT=59004 PC_WEB_PORT=59005 just up
```

The data volume and network are named after the project (`<project>-postgres-data`, `<project>-default`), so stacks never share data. Use the same variables for `just down` and `just reset`.

## Troubleshooting

- **"port … is already in use"**: another process owns the port; use the `PC_*_PORT`
  overrides above.
- **API exits during start-up**: read `.run/api.log`. A missing `database_url` means
  `.secrets/` was removed; run `just init-secrets`.
- **Postgres refuses the password** after recreating `.secrets/`: the volume still has the
  old password. Run `just reset` (wipes local data), then `just up`. If only
  `postgres_password` was deleted, `just up` takes it back from `database_url`.
- **Windows**: use WSL 2. The justfiles and scripts use bash.
