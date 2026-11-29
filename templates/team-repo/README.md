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

You need Python 3.12.

```
python -m app.main
```

Then open <http://localhost:8080>. Without a database on your laptop the page still works; it
just can't count visitors.

## Your database

On the internet, your app gets its database address in the `DATABASE_URL` environment
variable. PathCreators puts it there for you; it is never written in this repository.

- Keep the connection secure: the address ends in `sslmode=verify-full`, which checks that the
  app is really talking to your database. `app/db.py` already does this.
- Don't copy passwords or keys into the code, and don't commit a `.env` file. GitHub and
  PathCreators keep them safe for you.

## Keep passwords and keys out of the code

Every deploy first checks the new commits for passwords, tokens and keys
(`deploy/check-secrets.sh`, using [gitleaks](https://github.com/gitleaks/gitleaks) with its own
rules) and stops if it finds one. You can check your files yourself with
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
| `DATABASE_URL` | Your app's environment, on the internet | Your team's database address |
| `PC_KUBECONFIG` | GitHub: Actions secret | Lets the deploy update your app, and nothing else |
| `PC_IMAGE`, `PC_IMAGE_PULL` | GitHub: Actions variables | Where your packaged app is stored |
| `PC_TEAM`, `PC_APP_HOST` | GitHub: Actions variables | Your team's short name and web address |
| `PC_API_URL` | GitHub: Actions variable | PathCreators' address, to report each deploy |

## When something goes wrong

- **Your team page says the deploy failed.** Open the run (the **See what happened** link)
  and read the step that failed. Ask Claude: "my deploy failed, here is the error", and paste
  it. If your app didn't start, the step shows what it printed.
- **"A password, token or key is in your code".** Take it out of that file and tell whoever
  made it, so they can replace it: it stays in the repository's history.
- **The page shows "database unavailable".** Your app is running, but it can't reach the
  database. Ask your event manager for help from your team page.
- **Stuck?** Use **Get help** on your team page. A person will help.
