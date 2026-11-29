# Dry run 2: Daniel, an experienced developer

> Structured persona walkthrough (ADR-011), written by the PathCreators team, of the skill as
> E09.S1 shipped it (plugin 1.1.0). Changes it led to are in the
> [CHANGELOG](README.md#changelog), which lists every fix from both walkthroughs.

**Changes from this walkthrough:** F01, F04, F09, F11, F13, F14, F15, F18, F20, F22, F23,
F24, F25, F28.

## Persona

**Daniel Mansour**, 41, backend developer (Python and TypeScript at work). Intake:
`experienced`. macOS, Docker and `gh` installed. Team Table for Two, with two teammates who
also build: Joy (some experience) and Sami (new). Idea: *"A meal rota so families in our church
get dinners for two weeks after a birth, an illness or a funeral."*

What he brings: speed, opinions about tools, impatience with hand-holding, and a teammate on
the same repository.

## Setting

**FaithTech Experienced** output style. Start context: *"The builder is Daniel, on team Table
for Two… 2 h 50 m left tonight… The team's project, in their words: "A meal rota for families
after a birth, illness or loss." … They are an experienced builder: keep it short…"*
Joy has already filled in "Who is it for?" and "Why does it matter?" in `docs/PLAN.md`.

## Walkthrough

### 0. Start

**Daniel:** "Plan's in PLAN.md. Let's do FastAPI, SQLite and a React front end. Go."

**Claude (per skill 1.1.0):** Whether the skill loads depends on the description: "plan" and
"build" match, so here it does. (For an answer to the welcome it wouldn't: F01.) SKILL.md:
reads `docs/PLAN.md`, sees who and why answered, skips the idea stage (as the journey section
says for experienced builders). Purpose once: "Families in their first weeks after a birth or
a loss: noted." Then it has to answer the stack question.

> **F23 · missing step · medium.** The skill said "a small Python web app" and nothing about
> what an experienced builder may change. Claude would have to work out from the template
> that SQLite files can't be written (read-only file system, `/tmp` wiped on restart), that
> React needs a Node build step the `Dockerfile` doesn't have, and that the image is Alpine.
> *Fixed:* `plan.md` "Fits the platform" has a short paragraph for this: other Python packages
> are fine, pinned, pure-Python preferred; keep `python -m app.main` on 8080 with `/healthz`;
> PostgreSQL, not SQLite; plain HTML and a little JavaScript tonight.

**Claude (revised):** "FastAPI is fine: pin it and uvicorn in requirements.txt and start
uvicorn from `app/main.py`, so the deploy doesn't change. Use the team's PostgreSQL, not SQLite:
the live app can't keep files. React needs a build step the deploy doesn't have; plain HTML with
a little JavaScript fits tonight. OK?" **Daniel:** "Fine."

### 1–2. Idea and plan

Idea: confirmed in one line (`idea.md`, experienced). Plan: first slice is "a family's page
with dinner slots; someone signs up for a slot". Later: reminders by email, a coordinator view.

The plan stage now also says the live app is public. A meal rota holds a family's address and
the reason they need meals (a birth, a cancer diagnosis, a death).

> **F20 · missing step · high** (same finding as Maya's). *Fixed* (see Maya). **Daniel:**
> "Right, no addresses on the page. The coordinator sends the address to whoever signs up."
> Recorded under "What we decided".

### 3. Design

Short list of parts and two tables (`families`, `slots`). Moves on. No findings.

### 4. Build

**Per skill 1.1.0:** "Agree the approach in a line or two and build the whole feature." But
"How each step goes" still says "Wait for a yes before you change files", for everyone.

> **F22 · unclear · low.** Two readings: a yes per file, or per feature. Daniel would be asked
> six times in ten minutes. *Fixed:* per step for a new builder, once per feature or stage for
> an experienced one.

Claude runs the laptop app. Same blocking problem as Maya's (F04, *fixed*). Daniel asks to see
the data: the old skill had no command for it, and Claude reached for `psql` on the host,
which isn't installed.

> **F25 · missing step · low.** *Fixed:* `environment.md`'s table:
> `docker compose exec db psql -U app app -c "…"`.

Daniel: "Run the tests." Claude, guessing, runs them in the app container:
`docker compose run --rm web python -m unittest`. "Ran 0 tests."

> **F24 · wrong for the template · low.** `tests/` isn't copied into the image (only `app/`,
> `migrations/` and `requirements.txt`). *Fixed:* `environment.md` says to run them with
> Python 3.12 on the laptop.

### 5. Commit

Daniel commits himself. Claude still asks before pushing (the rule doesn't change with level).
Push refused: Joy pushed first. `git pull --rebase origin main`, push. Correct as written.

### 6. Put it live

Just the facts: `gh run watch`. Live in four minutes. Address from `/team-status`. While the
deploy ran, Daniel asked "what now?", and the old skill had nothing for the wait (F18,
*fixed*).

### Failure A: a failed deploy

Daniel tried FastAPI on his laptop with `uvicorn app.main:app --reload`, skipping Docker. He
removed the old `main()` and the `if __name__ == "__main__"` block. Push. After five minutes:
"Your app didn't start. Below: the last lines it printed, then the cluster's notes." The app
printed nothing: `python -m app.main` (the image's command) now imports the module and exits.
The cluster's notes show the container completed and restarted (`BackOff`).

**Claude (per skill):** the troubleshooting row ("Read what it printed… Reproduce it on the
laptop with `docker compose up --build`… Check it listens on port 8080") points the right way;
with F23's paragraph it is direct: "`python -m app.main` must start the server. Add
`uvicorn.run(app, host="0.0.0.0", port=8080)` under `if __name__ == "__main__":`." One push, live.

No new finding: the row works for an experienced builder once the platform's contract is
stated (F23).

### Failure B: a failed migration

Daniel adds `migrations/002_add_slots.sql`. Sami, on the same team, pushed
`002_add_families.sql` ten minutes earlier, and it went live. Daniel's deploy: "A database
migration failed, so the new version didn't start": *"migrations/002_add_slots.sql and
migrations/002_add_families.sql have the same number (2). Give the newer one the next free
number."*

**Per skill 1.1.0:** SKILL.md said "Never edit or rename a migration that has been pushed".
Daniel's file has been pushed. The deploy's own message says rename it. Claude has to pick.

> **F09 · unclear · high.** Same contradiction as Maya's. *Fixed:* the rule is "has run live";
> Daniel's file never ran live, so renaming it to `003_add_slots.sql` is right.
>
> **F13 · missing step · medium.** Nothing said to pull before adding a migration, which
> would have shown the clash on the laptop. *Fixed:* `build.md` ("Teammates") and
> `environment.md` (migrations): pull first; if a teammate's file took your number and yours
> hasn't run live, rename yours.
>
> **F11** (fix the failing file, not a new one) applies here too. *Fixed.*

### "I'm stuck" moment

Live, the family page shows "The database is unavailable right now." The laptop works.
**Daniel:** "I'm stuck. Works locally, broken live, and I can't see the logs."

**Per skill 1.1.0 (troubleshooting, "The live app"):** *'The page says "database unavailable".
The app is running but can't reach its database: maybe over the size limit (120 %), maybe
something on the platform's side. `/help-me`.'*

What actually happened: on his laptop Daniel had added a column by hand with `psql` while
experimenting, and never wrote the migration. Live, the query names a column that doesn't
exist. The starter's handler (`app/main.py`) catches **every** database exception and shows
that one sentence, with status 503.

> **F14 · wrong for the template · high.** The old row sends a code bug to the event manager
> as a platform problem, and quotes text the page doesn't show ("database unavailable"; the
> page says "The database is unavailable right now."). *Fixed:* rule out the code first (does
> the page work on the laptop from an empty database, did the migrations run), then
> `/help-me`.

**Claude (revised):** "That message appears for any database error, so let's rule out the code
first. I'll start your laptop database from empty (`docker compose down -v`, then
`up --build -d`) and open the page." It fails the same way: `column "needs" does not exist`.
"The column was only ever on your laptop. I'll add it in `004_add_needs.sql`." Live in five
minutes.

**On logs:** `environment.md` already said honestly that the live app's logs can't be read yet
and to reproduce on the laptop. That held up.

### The deploy warning

Checked while reading the run: the troubleshooting row was headed "MIGRATIONS NOT CHECKED".

> **F15 · wrong for the template · low.** That text is only in the `migrate` container's log,
> which the run doesn't show. The run's warning reads "Your app is live, but it couldn't reach
> its database, so any new files in migrations/ have not run yet." *Fixed:* the row quotes it.

## Voice check

For an experienced builder the voice guide asks for terse, no hand-holding, purpose in view.

| Where | Text | Rule | Fixed |
| --- | --- | --- | --- |
| environment.md, limits | "the team's namespace" | "hosting space" to builders (voice §3) | F28 |
| ship.md, experienced | "push to `main` deploys" | Claude-facing note; Daniel would accept "deploy". No change. | n/a |

Purpose for Daniel: the skill (once per idea), the output style (once per idea) and the
Creator hook (every 8 prompts or 45 minutes) together gave three purpose lines in two hours,
each short. Not preachy. The privacy decision (F20) was the purpose thread doing real work.

## Too long, too technical

Not too technical for Daniel by definition. Too long: the skill's per-step ritual (F22) was
the only drag. `environment.md` is the longest file (Claude reads it before running commands);
every line in it was used at least once across the two walkthroughs.
