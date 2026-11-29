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

## Make a change and see it live

1. Open this folder in Claude Code and say what you want, for example "add a page that lists
   our team members".
2. Try it on your laptop (see below).
3. Commit and push to `main`. Ask Claude: "commit and push my changes".
4. Watch it go live under the **Actions** tab of this repository on GitHub. When the run is
   green, your change is on your team's web address (your team page on PathCreators shows it).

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

## When something goes wrong

- **The Actions run is red.** Open it and read the step that failed. Ask Claude: "my deploy
  failed, here is the error", and paste it.
- **The page shows "database unavailable".** Your app is running, but it can't reach the
  database. Ask your event manager for help from your team page.
- **Stuck?** Use **Get help** on your team page. A person will help.
