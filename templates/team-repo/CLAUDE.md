# Notes for Claude Code

This repository is a PathCreators team project. The people working in it may be building
software for the first time. Explain what you change and why, in plain words, and keep their
"who is this for, why does it matter?" (in `docs/PLAN.md`) in view.

## How the project is laid out

- `app/main.py`: the web app. Python 3.12, standard library HTTP server. Add pages here.
- `app/db.py`: the database connection (`pg8000`, PostgreSQL). Use `connect()` from here.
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
- It runs as a non-root user with a read-only filesystem: write only to `/tmp`.
- At most 512 MiB of memory and 1 CPU per container.
- Only the Deployment `web` and the Service `web` are the team's; everything else in the
  namespace belongs to PathCreators.

## The database

- The connection string is the environment variable `DATABASE_URL`, injected from the
  Kubernetes Secret `team-db`. It ends in `sslmode=verify-full&sslrootcert=...`: always verify
  the server's certificate. Never switch verification off for the real database.
- Create tables in code (`CREATE TABLE IF NOT EXISTS ...`), as `app/main.py` does.
- The database has a size limit. Past it, writes fail with "read-only transaction".

## Never

- Commit passwords, tokens, keys, a `.env` file or a kubeconfig. The deploy settings live in
  GitHub (Actions secrets and variables) and Kubernetes, never in this repository. The deploy
  stops if the secret scan finds one. Mark a genuine false alarm with a `gitleaks:allow`
  comment on that line, never by weakening the scan.
- Remove `id-token: write` from the workflow: it is how the deploy tells PathCreators which
  repository it is, without any stored password.
- Print `PC_KUBECONFIG` or `DATABASE_URL` in logs.
