# Notes for Claude Code

This repository is a PathCreators team project. The people working in it may be building
software for the first time. Explain what you change and why, in plain words, and keep their
"who is this for, why does it matter?" (in `docs/PLAN.md`) in view.

## How the project is laid out

- `app/main.py`: the web app. Python 3.12, standard library HTTP server. Add pages here.
- `app/db.py`: the database connection (`pg8000`, PostgreSQL). Use `connect()` from here.
- `migrations/NNN_name.sql`: database changes, run in number order by `app/migrate.py`.
- `docker-compose.yml`: the app with a local PostgreSQL 16 (`docker compose up --build`).
- `app/page.html`: the home page, filled in with `string.Template` (`$name` placeholders).
- `docs/PLAN.md`: the team's idea and plan. Update it when the plan changes.
- `tests/`: small tests, run with `python -m unittest`.
- `Dockerfile`, `deploy/`, `.github/workflows/deploy.yml`: how the app goes live. Change
  these only if the team asks, and keep the rules below.

## How it goes live

Every push to `main` runs `.github/workflows/deploy.yml`: it reports the start to
PathCreators (`deploy/report.sh`), scans the code for secrets (`deploy/check-secrets.sh`,
gitleaks), builds the image from the `Dockerfile`, pushes it, runs `deploy/deploy.sh`, which
updates the Deployment `web` in the team's own Kubernetes namespace and waits until it is
running, and reports the outcome. The team page shows the status. The team's web address is in
the Actions variable `PC_APP_HOST`; HTTPS and the address itself are set up by PathCreators.

Rules the platform enforces (a deploy that breaks them fails):

- The app listens on port **8080** and answers `GET /healthz` with 200.
- `python -m app.migrate` must succeed before the app starts (it is the `migrate` init
  container); a failing migration fails the deploy, rolls the Deployment back and keeps the
  previous version live. If the database is unreachable it starts the app anyway and the
  deploy warns ("MIGRATIONS NOT CHECKED"). Migrations numbered after the image's newest file
  (from a newer version, or a reverted commit) are accepted, so an older version can restart.
- It runs as a non-root user with a read-only filesystem: write only to `/tmp`.
- At most 512 MiB of memory and 1 CPU per container.
- Only the Deployment `web` and the Service `web` are the team's; everything else in the
  namespace belongs to PathCreators.

## The database

- The connection string is the environment variable `DATABASE_URL`, injected from the
  Kubernetes Secret `team-db`. It ends in `sslmode=verify-full&sslrootcert=...`: always verify
  the server's certificate. Never switch verification off for the real database.
  (`sslmode=disable` is only for the local database in `docker-compose.yml`.)
- **Change the schema only with a new migration file**: `migrations/<next number>_<what>.sql`,
  plain SQL, no `BEGIN`/`COMMIT`/`END`/`ROLLBACK` (each file runs in its own transaction;
  statements time out after 2 minutes). Never create or alter
  tables from app code, and never edit or rename a migration that has been pushed: add a new
  one. The deploy runs pending migrations (the `migrate` init container in
  `deploy/k8s/app.yaml`) before the new version starts, while the old version still serves,
  so keep each migration backward compatible: add columns and tables; drop or rename in a later
  deploy. Prefer `IF NOT EXISTS`.
- The team's database user owns only what it creates: tables, indexes, views, functions in
  schema `public`. It cannot `CREATE DATABASE`, `CREATE SCHEMA`, `CREATE EXTENSION`, create
  roles or `ALTER DATABASE`. The local database (`db/local-init.sql`) has the same rights, so
  test migrations there: `docker compose up --build`.
- Builders never connect to the team's real database from their laptops.
- The database has a size limit. Past it, writes fail with "read-only transaction".

## Never

- Commit passwords, tokens, keys, a `.env` file or a kubeconfig. The deploy settings live in
  GitHub (Actions secrets and variables) and Kubernetes, never in this repository. The deploy
  stops if the secret scan finds one. Mark a genuine false alarm with a `gitleaks:allow`
  comment on that line, never by weakening the scan.
- Remove `id-token: write` from the workflow: it is how the deploy tells PathCreators which
  repository it is, without any stored password.
- Print `PC_KUBECONFIG` or `DATABASE_URL` in logs.
