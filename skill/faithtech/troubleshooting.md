# When something goes wrong

Stay calm and kind, and never blame the builder. The previous version of the app stays live
when a deploy fails, so say that first: nothing is lost. Then: what happened, why (if it
helps), and one next step. For a new builder, explain the error in plain words before fixing
it, and show them where it was, so next time they can spot it.

Get the details first: ask the builder to open the failed run (the team page's **See what
happened** link, or the repository's **Actions** tab) and paste the step that failed. If the
GitHub CLI is installed and signed in, `gh run view --log-failed` shows it.

## A deploy failed

| The run says | What it means | What to do |
| --- | --- | --- |
| "A password, token or key is in your code" | The secret check (gitleaks) found one in the new commits. The value is hidden in the log. | Take it out of that file, commit, push again. Tell whoever made the key so they can replace it: it stays in the history. If it's a genuine false alarm, add a `gitleaks:allow` comment on that line. |
| "The secret check couldn't run" | A hiccup in the check itself, not the code. | Run the deploy again: Actions, **deploy**, **Run workflow**. |
| "A database migration failed, so the new version didn't start" | One file in `migrations/` didn't work. The run shows what the database said, which file, and a "What to do" hint. | Follow the hint. If that file never ran successfully anywhere, fix it; otherwise add a new file. Try it with `docker compose up --build`, then push again. |
| "read-only transaction" (in a migration or in the app) | The database is over its size limit. | Ask the event manager for a cleanup window or a higher limit (`/help-me`). See [environment.md](environment.md#the-teams-database). |
| "Your app didn't start" | The new version crashed or never answered. The run shows the last lines it printed, then the cluster's notes. | Read what it printed (often a Python error with a file and line). Reproduce it on the laptop with `docker compose up --build`, fix, push again. Check it listens on port 8080 and `/healthz` answers. |
| An error in the build step (installing packages, `COPY`) | The app couldn't be packaged. | Check `requirements.txt` (exact package names and versions) and that new files are in `app/` or `migrations/`. Try `docker compose up --build` on the laptop. |
| "missing the Actions secret PC_KUBECONFIG" (or `PC_IMAGE`, `PC_TEAM`), or a warning that the team page may not show this deploy | The repository's settings from PathCreators are missing. Not something to fix in the code. | `/help-me`, or ask the event manager. |
| "MIGRATIONS NOT CHECKED" warning, app live | The database couldn't be reached while the new version started, so new migration files haven't run yet. | Once the database is back, deploy again: Actions, **deploy**, **Run workflow**. |

After the fix is pushed, watch the next deploy the same way ([ship.md](ship.md#deploy-watch-it-go-live)).

## The live app

- **The page says "database unavailable".** The app is running but can't reach its database:
  maybe over the size limit (120 %), maybe something on the platform's side. `/help-me`.
- **Saving fails with "read-only transaction".** Over the size limit (100 %). `/help-me` for a
  cleanup window.
- **It works on the laptop but not live.** Usually: something it needs isn't in `app/`,
  `migrations/` or `requirements.txt`; it writes outside `/tmp`; or a migration ran on the
  laptop but not live (check the deploy run).

## On the laptop

- **"port is already allocated"** from Docker: another program uses 8080 or 5432.
  `APP_PORT=8081 DB_PORT=5434 docker compose up --build`.
- **Docker isn't running or isn't installed:** start Docker Desktop, or run without it
  (`python -m app.main`; the database part won't work). See `README.md`, "Try it on your
  laptop".
- **A migration fails on the laptop:** the error and hint are in the `docker compose` output.
  Fix the file (it hasn't been pushed), then `docker compose down -v` and
  `docker compose up --build` to start the database again from empty.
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
