# The team's environment

The team's repository was made from the PathCreators template. Its own docs are the full
reference, and they are in the repository, so read them there when you need detail:

- `README.md`: for the builder (run it on your laptop, the database, migrations, size limit,
  secrets, when something goes wrong).
- `CLAUDE.md`: for you (layout, how it goes live, the rules the platform enforces).
- `migrations/README.md`: migrations in short.

What follows is the short version. If the repository's own docs say something different (the
team changed it), follow the repository.

## What's where

| Path | What it is |
| --- | --- |
| `app/main.py` | The web app (Python 3.12, standard library HTTP server). Pages are handled in `Handler`. |
| `app/page.html` | The home page, filled in with `string.Template` (`$name` placeholders). |
| `app/db.py` | The database connection: use `connect()` (pg8000). Rarely needs changing. |
| `migrations/NNN_name.sql` | Database changes, run in number order by `app/migrate.py`. |
| `docs/PLAN.md` | The team's idea: who it's for, why it matters, what to build first, what they decided. |
| `tests/` | Small tests: `python -m unittest`. |
| `docker-compose.yml`, `db/` | The app with its own PostgreSQL 16, on the laptop. |
| `Dockerfile`, `deploy/`, `.github/workflows/deploy.yml` | How it goes live. Don't change unless the team asks. |

## Run it on your laptop

With Docker:

```
docker compose up --build
```

Open <http://localhost:8080>. It starts PostgreSQL 16 (like the team's real database, with the
same rules), runs the migrations, then the app. Stop with Ctrl+C. Data stays between runs; to
start again from an empty database: `docker compose down -v`.

- **Port taken?** `APP_PORT=8081 DB_PORT=5434 docker compose up --build` (PowerShell and cmd
  versions are in `README.md`, "Try it on your laptop").
- **No Docker?** `pip install -r requirements.txt`, then `python -m app.main`. The page works
  but can't save anything without a database. To use the compose database while running the app
  like this, see `README.md`, "Try it on your laptop".
- The laptop database has no password and only this computer can reach it. Builders never
  connect to the team's real database from their laptop.

## Change the database (migrations)

Full rules: `README.md`, "Changing the database: migrations". In short:

1. Add a file with the next number: `migrations/002_add_requests.sql`.
2. Plain SQL, preferably `CREATE TABLE IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`. No `BEGIN`,
   `COMMIT`, `END` or `ROLLBACK`: each file already runs in its own transaction.
3. Try it on the laptop: `docker compose up --build`.
4. Commit and push. The deploy runs new files **before** the new version starts. If one fails,
   nothing in it is kept and the previous version stays live.

Rules (the deploy checks the first two):

- **Never edit or rename a migration that has been pushed.** Add a new one. (On the laptop,
  `docker compose down -v` starts the database again from empty.)
- **No transaction words** in the file (above).
- **Add, don't break.** The old version keeps serving while the new one starts: add tables and
  columns; drop or rename in a later deploy.
- **Tables in the `public` schema only.** The team's database user can't create databases,
  schemas, roles or extensions. The laptop database has the same rules.
- **Each statement under 2 minutes.**
- Never create or change tables from app code. Only migrations.

## The team's database

- On the internet, the app gets its address in `DATABASE_URL` (from the team's `team-db`
  secret). PathCreators sets it; it is never in the repository and nobody copies it. Keep
  `sslmode=verify-full`: `app/db.py` already does.
- **Size limit** (the event manager knows how much). From 80 % the event manager is told; from
  100 % the database is read-only (saving fails with "read-only transaction", and a deploy
  with new migrations fails); from 120 % the app can't connect ("database unavailable").
  Deleting rows doesn't free space by itself: ask the event manager for a cleanup window
  (`/help-me`). Details: `README.md`, "Size limit".
- To stay well inside it: keep text short, don't store files or images in the database, and
  don't fill it with test data on the live app.

## How a push goes live

Every push to `main` runs `.github/workflows/deploy.yml`, in order:

1. tells PathCreators a deploy started (the team page shows **Deploying…**);
2. checks the new commits for passwords and keys (`deploy/check-secrets.sh`, gitleaks);
3. builds the app from the `Dockerfile` (only `app/`, `migrations/` and `requirements.txt` go
   in);
4. runs new migrations, then starts the new version and waits until it is running
   (`deploy/deploy.sh`), up to 5 minutes;
5. tells PathCreators how it went (the team page shows **Live**, or that it failed, with a
   **See what happened** link to the run);
6. prints "Your app is live at https://…".

The previous version keeps serving until the new one is ready, and stays live if the new one
fails. To deploy `main` again without a new push (after a failure that wasn't the code's
fault): the **Actions** tab on GitHub, **deploy**, **Run workflow**.

Rules the platform enforces: the app listens on port **8080**, `GET /healthz` answers 200, it
runs as an ordinary user and can write only to `/tmp`. `deploy/k8s/app.yaml` gives it 256 MiB
of memory and half a CPU (`500m`); an app that uses more memory is restarted. The team's
namespace allows at most 512 MiB and 1 CPU per container, so the limits in `app.yaml` can be
raised that far if the team asks, but no further.

## Where to see what happened

- **On the laptop:** the `docker compose up` window shows everything the app prints.
- **A deploy:** the run in the repository's **Actions** tab (the team page's **See what
  happened** link). When the app didn't start, the run shows the last lines it printed and the
  cluster's notes; when a migration failed, it shows what the migration printed.
- **The live app's address and deploy state:** `/team-status`.
- If the session has PathCreators tools for the app's recent logs, use them. If not, there is
  no way to read the live app's logs from the laptop yet: reproduce the problem on the laptop
  instead.

## Keep secrets out

- Never put a password, token, API key, `.env` file or kubeconfig in the repository, and never
  print `DATABASE_URL` or `PC_KUBECONFIG`. The deploy's settings live in GitHub (Actions secrets
  and variables) and Kubernetes. `.gitignore` already leaves out `.env` and kubeconfig files.
- Every deploy scans the new commits with gitleaks and stops if it finds one. Check yourself
  any time with `deploy/check-secrets.sh` (needs Docker).
- To catch a mistake before it leaves the laptop, once per computer: `pip install pre-commit`
  then `pre-commit install`.
- If the app needs a key for another service, it can't go in the code: ask the event manager
  first (`/help-me`).
- Mark a genuine false alarm with a `gitleaks:allow` comment on that line, never by weakening
  the scan.
- If a real secret was committed: take it out, and tell whoever made it so they can replace it.
  It stays in the history even after it's deleted. See [troubleshooting.md](troubleshooting.md).

## Help and status

- `/team-status`: the team, AI budget used, time left tonight, the app's address and whether the
  latest change is live.
- `/help-me`: sends a help request, with a report of the builder's setup, to the event's
  organisers. The **Get help** button on the team page does the same.
- `creator doctor` (in a terminal) checks the builder's setup.
