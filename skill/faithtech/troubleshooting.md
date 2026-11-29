# When something goes wrong

Stay calm and kind, and never blame the builder. The previous version of the app stays live
when a deploy fails, so say that first: nothing is lost. Then: what happened, why (if it
helps), and one next step. For a new builder, explain the error in plain words before fixing
it, and show them where it was, so next time they can spot it.

Get the details first: the PathCreators tools `deploy_status` (the end of the failed run's
log, secrets removed) and `app_logs` (what the app printed, also before a crash) usually show
the error straight away. `creator deploy-status` says what the run said and links to it. If the
GitHub CLI is installed and signed in, `gh run view --log-failed` shows the failed step.
Otherwise ask the builder, in these words for a new builder: "On your team page, press **See
what happened**. GitHub opens. Click the step with the red cross, then copy the lines that say
what went wrong and paste them here." (Or the repository's **Actions** tab, then the newest
run.)

## A deploy failed

| The run says | What it means | What to do |
| --- | --- | --- |
| "A password, token or key is in your code" | The secret check (gitleaks) found one in the commits since the last check, or in the files. The value is hidden in the log. | Take it out of that file, commit, push again. Tell whoever made the key so they can replace it: it stays in the history. If it's a genuine false alarm, add a `gitleaks:allow` comment on that line. |
| "The secret check couldn't run" | A hiccup in the check itself, not the code. | Put it live again without a new push: Actions, **deploy**, **Run workflow**. |
| "A database migration failed, so the new version didn't start" | One file in `migrations/` didn't work. The run shows what the migration printed, with a "What to do" hint, and its last line says what to do next. | If it says "Nothing in that file ran": fix that file (don't add a new one: the broken one would fail again). If it ran on a laptop, run `docker compose down -v` there. Try it with `docker compose up --build -d`, then push again. Passed on the laptop but failed live? Often a `NOT NULL` column without a `DEFAULT` on a table that has rows live ("contains null values"). |
| "...was changed after it ran" or "...the file is gone" (with "That file already ran on your database") | Someone edited, renamed or deleted a migration that already ran live. | Put that file back exactly as it was (`git log -p -- migrations/` shows it), and put the change in a new file. |
| "read-only transaction" (in a migration or in the app) | The database is over its size limit. | Ask the event manager for a cleanup window or a higher limit (`/help-me`). See [environment.md](environment.md#the-teams-database). |
| "Your app didn't start" | The new version crashed or never answered. The run shows the last lines it printed, then the cluster's notes. | Read what it printed (often a Python error with a file and line). Reproduce it on the laptop with `docker compose up --build -d` and `docker compose logs web`, fix, push again. Check it listens on port 8080 and `/healthz` answers. Its migrations did run: further database changes go in a new file. |
| An error in the build step (installing packages, `COPY`) | The app couldn't be packaged. | Check `requirements.txt` (exact package names and versions; a package that needs compiling may not install on the image's Alpine Linux) and that new files are in `app/` or `migrations/`. Try `docker compose up --build -d` on the laptop. |
| "missing the Actions secret PC_KUBECONFIG" (or `PC_IMAGE`, `PC_TEAM`), or a warning "Your team page may not show this deploy" | The repository's settings from PathCreators are missing. Not something to fix in the code. | `/help-me`, or ask the event manager. |
| Warning: "Your app is live, but it couldn't reach its database, so any new files in migrations/ have not run yet" | The database couldn't be reached while the new version started. | Once the database is back, put it live again: Actions, **deploy**, **Run workflow**. If it isn't back soon, `/help-me`. |

After the fix is pushed, watch the next deploy the same way ([ship.md](ship.md#deploy-watch-it-go-live)).

## The live app

- **The page says "The database is unavailable right now."** The starter shows this for *any*
  database error, so first rule out the code: does the same page work on the laptop, and did
  the deploy's migrations run (no warning in the run)? A query naming a table or column that
  no migration created gives this message too. If the code is fine, it may be over the size
  limit (120 %) or on the platform's side: `/help-me`.
- **Saving fails with "read-only transaction".** Over the size limit (100 %). `/help-me` for a
  cleanup window.
- **It works on the laptop but not live.** Usually: something it needs isn't in `app/`,
  `migrations/` or `requirements.txt`; it writes outside `/tmp`; or a migration ran on the
  laptop but not live (check the deploy run).

## On the laptop

- **"port is already allocated"** from Docker: another program uses 8080 or 5432.
  `APP_PORT=8081 DB_PORT=5434 docker compose up --build -d`, then open <http://localhost:8081>.
- **A change doesn't show:** the app is built from the files. `docker compose up --build -d`
  again, then refresh.
- **`git commit` says "Please tell me who you are":** git doesn't know their name yet. Ask for
  the name and email they use on GitHub, then, once per computer:
  `git config --global user.name "Their Name"` and
  `git config --global user.email "the-email-they-use-on-github"`.
- **Docker isn't running or isn't installed:** start Docker Desktop, or run without it
  (`python -m app.main`; the database part won't work). See `README.md`, "Try it on your
  laptop".
- **A migration fails on the laptop** (`service "migrate" didn't complete successfully`):
  `docker compose logs migrate` shows the error and a hint. Nothing in the failed file was
  kept, so fix it and run `docker compose up --build -d` again. Only if you changed a file
  that already ran ("was changed after it ran") start from empty: `docker compose down -v`.
- **`git push` is refused:** teammates pushed first. `git pull --rebase origin main`, then
  push again ([ship.md](ship.md#when-teammates-pushed-too)).
- **`git push` asks for access or says permission denied:** the builder may not have accepted
  the team's GitHub invite yet. `creator doctor` checks it; otherwise `/help-me`.

## Outside the repository

These need a person, not a code change. Say so kindly and suggest `/help-me` (or **Get help**
on the team page):

- The AI budget is used up, or nearly ("Your team has used tonight's AI budget").
- Tonight's event has ended, so AI access is closed. Plain git still works: they can commit and
  push.
- A GitHub invite, a laptop problem, Docker that won't install, or anything you've tried twice
  without luck.
