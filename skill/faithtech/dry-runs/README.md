# FaithTech skill dry runs (E09.S2.T1)

> **What these are.** Two structured persona walkthroughs of the skill, end to end, written by
> the PathCreators team under ADR-011: no builders could be contacted during the build. They
> stand in for, and do not replace, real dry runs with people. Those are a go-live item, run
> with [PROTOCOL.md](PROTOCOL.md).
>
> **Not for Claude.** These files are for the people who review and change the skill.
> `SKILL.md` never points here.

## CHANGELOG

Skill changes made from the walkthroughs. The skill ships in the FaithTech plugin **1.2.2**
(1.1.0 was E09.S1's first version; 1.2.0 had the F changes but still bundled the review
files; 1.2.1 left them out; 1.2.2 adds the fixes from the story's review, V01 to V07 below).
IDs point to the findings below and in each walkthrough.

| ID | Change | Files |
| --- | --- | --- |
| F01 | The description now says to use the skill from the start of a build session, including when the builder describes their idea or who it is for, or is stuck. Before, a builder answering the welcome's purpose question matched none of its trigger phrases. | `SKILL.md` |
| F02 | Level detection: the start context decides. The **FaithTech** output style is also used for "some experience", so it no longer reads as "new builder". | `SKILL.md` |
| F03 | "First win early": offer to start the starter app while the idea is still being talked through, not after idea, plan and design. | `SKILL.md`, `OUTLINE.md` |
| F04 | Claude starts the laptop app with `docker compose up --build -d` (in the foreground it never returns and blocks the session). Added a short table: see a change, read the logs, look at the data, stop, start from empty. Changed ports come with their new address. | `build.md`, `environment.md`, `troubleshooting.md` |
| F05 | A change shows only after `docker compose up --build -d` again; "change a word and refresh" did not work (checked against the template). | `build.md`, `environment.md`, `troubleshooting.md` |
| F06 | A literal `$` in `app/page.html` must be `$$` (`string.Template`); otherwise the page breaks (checked). | `build.md` |
| F07 | Escape each value, then build the list's HTML; don't escape that HTML again. Say something kind when the list is empty. | `build.md` |
| F08 | Explain Claude Code's permission prompt to a new builder the first time, and let it count as the yes for what was just agreed. | `SKILL.md` |
| F09 | The migration rule is "never edit or rename a migration that has **run live**", not "has been pushed". A file whose deploy failed never ran live and must be fixed. The old wording contradicted the failed-migration advice. | `SKILL.md`, `environment.md` |
| F10 | A migration that fails on the laptop left nothing behind: fix it and run again. `docker compose down -v` (which wipes test data) only when a file that already ran was changed (checked). | `troubleshooting.md` |
| F11 | A migration that fails in a deploy: fix **that** file. Adding a new file doesn't help, because the broken one would fail again. New row for "was changed after it ran" and "the file is gone". | `troubleshooting.md` |
| F12 | A new `NOT NULL` column on a table that has rows needs a `DEFAULT`: it passes on an empty laptop table and fails live. | `environment.md`, `troubleshooting.md` |
| F13 | Pull before adding a migration. If a teammate's file took the number and yours hasn't run live, rename yours. | `build.md`, `environment.md` |
| F14 | The live page says "The database is unavailable right now." for any database error, including the team's own query mistakes. Rule out the code first, then `/help-me`. | `SKILL.md`, `troubleshooting.md` |
| F15 | The run shows "Your app is live, but it couldn't reach its database…", not "MIGRATIONS NOT CHECKED" (that is only in the pod's log). | `troubleshooting.md` |
| F16 | Plain steps for a new builder to copy the failed step from GitHub. | `troubleshooting.md` |
| F17 | `git commit` on a fresh laptop may stop with "Please tell me who you are": what to do. | `ship.md`, `troubleshooting.md` |
| F18 | While a change goes live, carry on with the next item (and, since V05, push the next change once this one is live). | `ship.md` |
| F19 | Once live, open the address and try the change, on a phone too. | `ship.md` |
| F20 | The live app is public. Plan for personal data (prayer requests, health, addresses, children). The plan example "the group trusts each other" was misleading and is replaced. | `plan.md`, `design.md`, `OUTLINE.md` |
| F21 | New "When they're stuck" section: lost or overwhelmed, the same problem twice, out of ideas. | `SKILL.md`, `OUTLINE.md` |
| F22 | The "yes before changing files" is per step for a new builder, and once per feature or stage for an experienced one. | `SKILL.md` |
| F23 | An experienced builder's own stack: other Python packages (pure-Python on Alpine), keep `python -m app.main` on 8080 with `/healthz`, PostgreSQL not SQLite, no JavaScript build step tonight. Build-step row mentions Alpine. | `plan.md`, `troubleshooting.md` |
| F24 | `tests/` isn't in the app's image: run tests with Python on the laptop. | `environment.md` |
| F25 | How to look at what's saved in the laptop database. | `environment.md` |
| F26 | Without Docker or Python, small changes can be tried live (slower, every try is live). | `environment.md` |
| F27 | Voice: US spelling ("color", "organizers"), as the voice guide's mechanics require. | `SKILL.md`, `design.md`, `environment.md` |
| F28 | Voice: builder-facing "run the deploy again" became "put it live again"; "namespace" is "hosting space" to the builder. | `environment.md`, `troubleshooting.md` |
| F29 | End of the night: help them get ready to show it, and ask the Steward question if it fits. | `ship.md` |
| F30 | The idea stage skips to "reflect it back" when the welcome answer already says who and why. | `idea.md` |
| F31 | Read the project summary and time left from the start context. | `SKILL.md`, `idea.md` |

### From the story's review (1.2.2)

| ID | Change | Files |
| --- | --- | --- |
| V01 | The template's own `CLAUDE.md` now gives the same rules as the skill: migrations that have **run live**, and `docker compose up --build -d` (or another terminal) so the session isn't blocked. The facts test checks both. | `templates/team-repo/CLAUDE.md` |
| V02 | The deploy's last line after a failed migration depends on what `app/migrate.py` said: fix the file that failed; put back a file that was changed or is gone; otherwise follow the message. | `templates/team-repo/deploy/migration-advice.sh`, `deploy.sh` |
| V03 | Narrower rule: a file whose *migration* failed never ran live. If the deploy failed later ("Your app didn't start"), its migrations did run, and further changes go in a new file. | `SKILL.md`, `environment.md`, `troubleshooting.md` |
| V04 | A migration that loses data (`DROP`, `DELETE`, `TRUNCATE`, a rename or type change that loses data) needs its own yes: what is lost, a backup first, a yes to exactly that. | `SKILL.md`, `ship.md`, `environment.md`, template `CLAUDE.md` |
| V05 | The secret check starts from where the last check stopped (recorded in the team's namespace), so a push whose run GitHub skipped is still checked; "pushing again meanwhile is fine" now says only the newest of several queued pushes goes live. | `templates/team-repo/deploy/check-secrets.sh`, the workflow, `ship.md` |
| V06 | Public forms: a size limit, a rate limit, no fields for sensitive data, and a Report button that hides a post; approve-before-show needs a team-only page and a key from the event manager. | `plan.md`, `build.md` |
| V07 | The `23502` hint tells adding a `NOT NULL` column, `SET NOT NULL` and an `INSERT` apart, and says whether it's the laptop or the team's database. | `templates/team-repo/app/migrate.py` |

Size: the files Claude reads grew from 583 to 692 lines. Every addition is either a fact
the template needs, a step the walkthroughs showed missing, or a rule from the review.
`SKILL.md` is still the only file loaded up front (119 lines), and the topic files load as
each stage begins.

## Outside the skill (also done in E09.S2)

| Ref | Change | Where |
| --- | --- | --- |
| R1 | `package.sh` leaves the files for people out of the bundle, listed once in `skill/faithtech/.not-for-claude` (read by the facts test and the demo too). | `creator-plugin/package.sh`, `backend/tests/db/test_faithtech_skill_demo.py` |
| R2 | The session-start hook's context names the skill, so it loads from the first turn (F01). | `cli/internal/launch/hooks.go` |
| R3 | After a failed migration the deploy says to fix that file, not "(or add a new one)" (F11). `app/migrate.py` explains error `23502`, a `NOT NULL` column on a table with rows (F12). | `templates/team-repo/deploy/deploy.sh`, `app/migrate.py`, `tests/test_migrate.py`, `backend/tests/db/test_template_migrations.py` |
| R4 | The voice guide names only the real commands, `/team-status` and `/help-me`; `/inspire` is marked as coming with E10; shipping is a plain-words request. | `docs/brand/voice-and-copy.md` |
| R5 | The intake's laptop step asks builders to install Docker before the event, at home (F03, F26). | `frontend/src/features/intake/StepForms.tsx` |

Requirement CRT-04 no longer has `/ship`: the skill handles putting a change live as a plain
request. `/inspire` arrives with E10.

## Method

Each walkthrough follows one persona through idea, plan, design, build, commit and putting it
live, then a failed deploy, a failed migration and an "I'm stuck" moment. At each turn it
records what the builder says, what Claude does **as the skill (1.1.0) instructed**, and any
finding, by kind:

- **unclear**: two readings, or Claude would have to guess;
- **too long / too technical**: more than the builder needs, or jargon they'd hear;
- **wrong for the template**: the instruction doesn't match `templates/team-repo/`;
- **missing step**: the builder would get stuck, or Claude has no guidance;
- **voice**: against `docs/brand/voice-and-copy.md`.

Claims about the template were checked against `templates/team-repo/` (its `README.md`,
`CLAUDE.md`, `app/`, `migrations/`, `deploy/`, `docker-compose.yml` and the workflow). The four
marked "checked" were run on a copy of the template with Docker (`COMPOSE_PROJECT_NAME`
`pc-e09s2-dryrun`, the story's port block, torn down afterwards):

| Check | Result |
| --- | --- |
| Edit `app/page.html`, refresh | Old page. `docker compose restart web`: old page. `docker compose up --build -d`: new page (F05). |
| A `$5` in `app/page.html` | `ValueError: Invalid placeholder in string`, no page (F06). |
| A migration with a typo, `up --build -d` | `service "migrate" didn't complete successfully: exit 1`; `docker compose logs migrate` shows the error and "What to do" hint (F04). |
| Fix the file, `up --build -d`, no `down -v` | Runs; `schema_migrations` lists it once (F10). |

`backend/tests/unit/test_faithtech_skill_facts.py` keeps these facts true: every link and
anchor in the skill resolves, every template path it names exists, and every message it
quotes from the template is still the template's text.

The walkthroughs:

1. [Maya, a brand-new builder](01-new-builder-maya.md): a prayer-request app for her church.
2. [Daniel, an experienced developer](02-experienced-builder-daniel.md): a meal rota for
   families in his church.
