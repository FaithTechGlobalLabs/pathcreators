# Your team's app

This is your team's project. Everyone on the team can change it, and every change you push to
the `main` branch goes live on your team's web address within a few minutes.

It starts as a tiny web page that counts its visitors in your team's own database. Replace it
with your idea.

## What is in here

| Path | What it is |
| --- | --- |
| `app/main.py` | The web app: which page to show for which address. Start here. |
| `app/db.py` | How the app talks to your team's database. You rarely need to change it. |
| `app/page.html` | The page people see. |
| `migrations/` | Changes to your database (new tables, new columns), one SQL file each. |
| `app/migrate.py` | Runs the files in `migrations/`. You don't need to change it. |
| `docker-compose.yml`, `db/` | Your app with its own database, on your laptop. |
| `docs/PLAN.md` | Your idea: who it is for, why it matters, and what to build first. |
| `CLAUDE.md` | Notes for Claude Code about this project. Claude reads it every time. |
| `Dockerfile` | How your app is packaged to run on the internet. |
| `deploy/` | How it goes live. You don't need to touch this. |
| `.github/workflows/deploy.yml` | Runs on every push to `main` and puts your app live. |
| `.pre-commit-config.yaml` | Optional: checks for passwords and keys before each commit. |

## Make a change and see it live

1. Open this folder in Claude Code and say what you want, for example "add a page that lists
   our team members".
2. Try it on your laptop (see below).
3. Commit and push to `main`. Ask Claude: "commit and push my changes".
4. Watch it go live. Your team page on PathCreators shows **Deploying…**, then **Live** with
   a link to your web address, within a few minutes. The **Actions** tab of this repository on
   GitHub shows every step, if you want the details.

What a deploy does, in order: it checks the code for passwords and keys, builds your app,
puts it live, and tells PathCreators how it went.

To deploy `main` again without a new push (say, after a failure that wasn't the code's fault),
open the **Actions** tab on GitHub, pick **deploy** and press **Run workflow**. It deploys
`main` as it is now and shows on your team page like any other deploy.

## Try it on your laptop

With [Docker](https://docs.docker.com/get-docker/) installed:

```
docker compose up --build
```

Then open <http://localhost:8080>. This starts your app with a database of its own on your
laptop: PostgreSQL 16, the same as your team's database on the internet, with the same rules.
It runs your migrations first, like every deploy does. Your data stays between runs; to start
again from an empty database, run `docker compose down -v`. Stop it with Ctrl+C.

This laptop database has **no password**: only your own computer can reach it, and it holds
nothing but your test data. (Your team's real database has one, which you never need to see.)

If port 8080 or 5432 is already taken on your computer, pick others with `APP_PORT` and
`DB_PORT`:

```
APP_PORT=8081 DB_PORT=5434 docker compose up --build          # macOS, Linux
$env:APP_PORT="8081"; $env:DB_PORT="5434"; docker compose up --build   # Windows PowerShell
set "APP_PORT=8081" && set "DB_PORT=5434" && docker compose up --build  # Windows cmd
```

Without Docker, you need Python 3.12 and `pip install -r requirements.txt`:

```
python -m app.main
```

The page still works, it just can't count visitors without a database. To use the database
from `docker compose` while running the app like this, start only the database
(`docker compose up -d db`) and set `DATABASE_URL` first. Use your `DB_PORT` instead of 5432 if
you changed it:

```
# macOS, Linux
export DATABASE_URL="postgresql://app@localhost:5432/app?sslmode=disable"
# Windows PowerShell
$env:DATABASE_URL="postgresql://app@localhost:5432/app?sslmode=disable"
# Windows cmd
set "DATABASE_URL=postgresql://app@localhost:5432/app?sslmode=disable"

python -m app.migrate
python -m app.main
```

Run the small checks with `python -m unittest`.

## Your database

Your team has its own PostgreSQL database. On the internet, your app gets its address in the
`DATABASE_URL` environment variable, from your team's `team-db` secret. PathCreators puts it
there for you; it is never written in this repository, and nobody needs to copy it.

- Keep the connection secure: the address ends in `sslmode=verify-full`, which checks that the
  app is really talking to your database. `app/db.py` already does this.
- Don't copy passwords or keys into the code, and don't commit a `.env` file. GitHub and
  PathCreators keep them safe for you.
- You don't connect to the database from your laptop: use the one `docker compose` starts
  (above). Your app on the internet is the only thing that talks to the real one.

### Changing the database: migrations

Tables and columns are created by **migrations**: small SQL files in `migrations/`, each one a
change, run once and in number order. The first one, `001_create_visits.sql`, creates the
table behind the visitor counter.

To add a table or a column:

1. Add a file with the next number and a short name, for example
   `migrations/002_add_visit_page.sql`:

   ```sql
   ALTER TABLE visits ADD COLUMN IF NOT EXISTS page text;
   ```

2. Use it in the app (`app/main.py`).
3. Try it on your laptop: `docker compose up --build`.
4. Commit and push. The deploy runs your new file **before** the new version of your app
   starts. If it fails, nothing in that file is kept, the new version doesn't start, your team
   page shows the deploy failed with the reason, and your previous version stays live.

Ask Claude: "add a notes table with a migration".

The rules. The deploy checks the first two for you:

- **Never edit or rename a file that has already been deployed.** Add a new one instead. (On
  your laptop you can start again with `docker compose down -v`.) If you undo a change with
  `git revert`, what its migration did stays in the database: that deploys fine, but before
  you add the next migration, put the reverted file back (it won't run again).
- **Don't write `BEGIN`, `COMMIT`, `END` or `ROLLBACK`**: each file already runs in its own
  transaction.
- **Add, don't break.** Your previous version keeps running while the new one starts, so add
  columns and tables, and only remove or rename the old ones in a later deploy. Nothing checks
  this for you: if you rename or drop something the running version uses, it breaks until the
  new version is live.
- **Stay in your own database.** Create tables, indexes and views in the `public` schema. Your
  database user can't create databases, schemas, roles or extensions. The database on your
  laptop has the same rules, so you find out there first.
- **Keep each statement short.** One statement may run for up to 2 minutes in a deploy.

If your database can't be reached while a new version starts, the migrations can't be checked.
The app starts anyway (its pages say "database unavailable" until the database is back) and the
deploy shows a warning. Deploy again once the database is back, so new migration files run.

### Size limit

Your database has a size limit (your event manager can tell you how much). PathCreators checks
its size every few minutes:

- **From 80 %**, your event manager is told it is nearly full. Nothing changes for your app.
- **From 100 %**, the database is **read-only**: your app can still show data, but saving
  anything fails with "read-only transaction". A deploy that adds migration files fails too.
- **From 120 %**, your app **can't connect** to it at all: pages that need the database say
  "database unavailable". The rest of your app keeps working.

Deleted rows don't free space by themselves, so ask your event manager (Get help on your team
page) for a **cleanup window**: for a while your database accepts writes again, so you can
delete data you don't need; then they compact it. Once it is back under 80 %, everything works
as before. Your event manager can also raise the limit.

## Keep passwords and keys out of the code

Every deploy first checks every commit since the last check, and your files as they are now,
for passwords, tokens and keys (`deploy/check-secrets.sh`, using
[gitleaks](https://github.com/gitleaks/gitleaks) with its own rules) and stops if it finds one. You can check your files yourself with
`deploy/check-secrets.sh` (it needs Docker).

To catch a mistake before it even leaves your laptop, switch on the check for every commit,
once per computer:

```
pip install pre-commit
pre-commit install
```

The settings your app and its deploy need are never in this repository. They are kept by
GitHub and PathCreators and handed over when needed, by name:

| Name | Where it lives | What it is |
| --- | --- | --- |
| `DATABASE_URL` | Your app's environment, on the internet (from the `team-db` secret) | Your team's database address |
| `PC_KUBECONFIG` | GitHub: secret of the `live` environment (runs on `main` only; repository-wide if the org's plan has no environments) | Lets the deploy update your app, and nothing else |
| `PC_IMAGE`, `PC_IMAGE_PULL` | GitHub: Actions variables | Where your packaged app is stored |
| `PC_TEAM`, `PC_APP_HOST` | GitHub: Actions variables | Your team's short name and web address |
| `PC_API_URL` | GitHub: Actions variable | PathCreators' address, to report each deploy |

## When something goes wrong

- **Your team page says the deploy failed.** Open the run (the **See what happened** link)
  and read the step that failed. Ask Claude: "my deploy failed, here is the error", and paste
  it. If your app didn't start, the step shows what it printed.
- **"A password, token or key is in your code".** Take it out of that file and tell whoever
  made it, so they can replace it: it stays in the repository's history.
- **"A database migration failed".** The deploy shows what the database said and which file
  in `migrations/` caused it, with a hint. Fix that file if it never ran anywhere, or add a new
  one, then push again. Your previous version stays live meanwhile.
- **The page shows "database unavailable".** Your app is running, but it can't reach the
  database. Ask your event manager for help from your team page.
- **Stuck?** Use **Get help** on your team page. A person will help.
