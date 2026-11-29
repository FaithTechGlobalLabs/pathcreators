# Dry run 1: Maya, a brand-new builder

> Structured persona walkthrough (ADR-011), written by the PathCreators team, of the skill as
> E09.S1 shipped it (plugin 1.1.0). Changes it led to are in the
> [CHANGELOG](README.md#changelog), which lists every fix from both walkthroughs.

**Changes from this walkthrough:** F01, F02, F03, F04, F05, F06, F07, F08, F09, F10, F11, F12,
F14, F16, F17, F18, F19, F20, F21, F26, F27, F28, F29, F30, F31.

## Persona

**Maya Haddad**, 34, a nurse, volunteers with her church's prayer team. Intake: `never_built`.
Laptop: Windows, Docker not installed before the night (nothing asked her to). Her team,
Lamplight, is three people at Build Night Beirut; she is the one at the keyboard. Her idea,
from the intake: *"A prayer wall for our church, so nobody's request gets lost."*

What she brings: care for the people, no words for code, worry about slowing her team down.

## Setting

Creator starts Claude Code in `~/PathCreators/lamplight` with the **FaithTech** output style.
The session-start hook adds: *"The builder is Maya, on team Lamplight at Build Night Beirut.
2 h 50 m left tonight; the team has used 4% of its AI budget. The team's project, in their
words: "A prayer wall for our church, so nobody's request gets lost." Start by welcoming Maya…
They have never built software before…"*

`docs/PLAN.md` is the template's empty plan. `git log` shows only the template's first commit.

## Walkthrough

### 0. Welcome

**Claude (welcome, from the hook):** "Welcome, Maya. Tonight Lamplight is building a prayer
wall so nobody's request gets lost. Is that still the idea? Who is it for, and why does it
matter to them?"

**Maya:** "Yes. It's for the people at St George's. Requests get lost in our WhatsApp group,
and people feel nobody prayed for them."

**Claude (per skill 1.1.0):** Nothing tells Claude to load the skill here. The description's
triggers were "has an idea and asks where to start", "what to do next", "plan, design or
build", "commit and push", "put it live", "address", "failed deploy". Maya's answer matches
none. The output style alone carries on: it asks a follow-up and may start writing code.

> **F01 · missing step · high.** The most common first turn, answering the welcome, doesn't
> load the skill. *Fixed:* the description now covers the start of a build session, a builder
> describing the idea or who it's for, and being stuck (the trigger test still passes).
> *Also:* R2, the session-start hook now names the skill.

**Claude (with the skill loaded, SKILL.md "Start by finding where they are"):** reads
`docs/PLAN.md` (empty) and `git log --oneline -5`. Finds her level from the start context
("never built"); the output style agrees.

> **F31 · unclear · low.** Step 1 said to read `docs/PLAN.md` but not the project summary
> already in the start context. *Fixed:* step 1 names it, and the time left.
>
> **F02 · unclear · low.** The skill said the **FaithTech** style means "new builder". Creator
> also uses it for "some experience" (`docs/engineering/creator.md`), so a some-experience
> builder would be over-explained to if the context were missing. *Fixed.*

### 1. Idea (`idea.md`)

**Claude (per skill 1.1.0):** "Tell me about the idea in your own words." Then "Who is this
for? Picture one real person." Then "What changes for her if this exists?" Then the reflection.

**Maya:** "I just told you that…"

> **F30 · too long · medium.** Five round trips before anything is written down, two of them
> repeating the welcome. For Maya that reads as not being listened to. *Fixed:* when the
> welcome answer already says who and why, go straight to "reflect it back".

**Claude (revised):** "So: a prayer wall for St George's, so nobody's request gets lost and
people know someone prayed. Is that it?" **Maya:** "Yes." Claude shows the two lines for
`docs/PLAN.md` in her words, she says OK, it saves them. "That's your why. Next: what's the
one thing it should do tonight?"

> **F03 · missing step · medium.** By the journey table, the starter app first runs at stage 4,
> after idea, plan and design: 30 to 45 minutes in. `OUTLINE.md` promises a first win "in
> minutes". And Maya has no Docker: under the old order, she finds out at Build, with half the
> night gone. *Fixed:* SKILL.md "First win early": offer to start the starter app while
> talking about the idea.

**Claude (revised, first win):** "While we plan, shall I start the starter app on your laptop,
so you can see it running? The first time takes a few minutes." It runs `docker version`:
not installed.

> **F26 · missing step · medium.** The old skill offered only `python -m app.main` (needs
> Python 3.12, which she also hasn't got). *Fixed:* `environment.md` adds the honest fallback:
> try small changes live (slower, every try is live). Maya's teammate installs Docker Desktop
> while she plans; since R5, the intake asks builders to install it before the event.

### 2. Plan (`plan.md`)

**Claude:** "If Rana from your prayer team could do only one thing with it tonight, what would
help her most?" **Maya:** "Share a request, and see the others." Claude: one page with a list
and a form, saved in the database; "Later": marking a request as prayed for, email alerts. Time
left: 2 h 30 m (from the start context), so the last 30 minutes are for saving and showing.

Writing "What we decided", the old skill's example was *"Sign-in can wait: the group trusts
each other."*

> **F20 · missing step · high.** The live app is on the public internet: anyone with the link
> can read every prayer request. Requests hold health, family and grief, sometimes children's
> names. The example taught exactly the wrong decision. *Fixed:* `plan.md` says the live app
> is public and how to plan for personal data tonight (names optional or first names only, no
> contact details, a line saying who can see what, `/help-me` if it must be private). The
> example decision changed. `design.md`'s "serves the person" check now includes it. Also a
> question for FaithTech's review (REVIEW-REQUEST §3).

**Maya:** "Oh. Then first names only, and we say on the page that anyone with the link can see
it."

### 3. Design (`design.md`)

Claude tells the story from Rana's side in four lines, lists the parts (heading, the list
newest first, a form with "Your request" and "Your first name (optional)", a button "Share
request"), and what is saved (text, optional first name, when). No design command is in the
session, so it describes a familiar pattern in words, as the skill says. Understanding check:
"When someone presses Share request, where does it go?" **Maya:** "Into our database, and then
it shows in the list." Good.

No findings in this stage beyond F20 and the spelling in its check ("colour", F27).

### 4. Build (`build.md`)

Docker is now installed. **Claude (per skill 1.1.0):** runs `docker compose up --build`.

> **F04 · wrong for the template · high.** In the foreground, `docker compose up` never
> returns: Claude's command blocks until the tool times out, and the session stalls with
> Maya watching. *Fixed:* Claude runs `docker compose up --build -d`, reads
> `docker compose logs migrate web`, and stops with `docker compose down`. The foreground form
> stays for a builder typing in her own terminal (as the template's README shows).

The first run takes six minutes on event Wi-Fi (two images). Claude says so before it starts,
as the voice guide's "waiting" tone asks. Maya opens <http://localhost:8080>: "Hello from our
team". First win.

**Second win (per skill 1.1.0):** "Change one word in `app/page.html` yourself, refresh, and
see it." She changes "Hello" to "Welcome", refreshes: still "Hello".

> **F05 · wrong for the template · high.** The page is copied into the app's image and read
> once at start. Refreshing (or even restarting) shows the old page; only a rebuild shows the
> change (checked, see README). Her first "do it yourself" moment would have failed and taught
> her that she broke something. *Fixed:* `build.md` and `environment.md` say every change
> needs `docker compose up --build -d` again, and troubleshooting has "A change doesn't show".

**The feature, step by step.** One step, one OK each.

1. **The table.** Claude: "I'll add a small file that tells the database to make a place to
   keep the requests. OK?" The first Edit raises Claude Code's permission prompt.

   > **F08 · missing step · medium.** Maya has never seen the prompt ("Do you want to create
   > 002_add_requests.sql?"). She has just said OK in the chat and is asked again, in a box,
   > with three options. *Fixed:* SKILL.md says to explain it once ("Claude Code checks with
   > you before I change anything. Choose Yes if it matches what I said.").

   Claude writes `migrations/002_add_requests.sql` with a typo (a missing bracket) and runs
   `docker compose up --build -d`: `service "migrate" didn't complete successfully`.
   `docker compose logs migrate` shows "syntax error… What to do: There is a typo in the SQL".

   **Per skill 1.1.0 (troubleshooting, "On the laptop"):** "Fix the file, then
   `docker compose down -v` and `docker compose up --build`."

   > **F10 · wrong for the template · medium.** A failed file leaves nothing behind (each runs
   > in its own transaction and isn't recorded), so `down -v` isn't needed, and it wipes the
   > test entries she made. Checked. *Fixed:* fix and run again; `down -v` only when a file
   > that already ran was changed.

2. **Show what's saved.** Claude reads the rows in `app/main.py`, builds `<li>` items and puts
   them in a `$requests` placeholder through the starter's `home_page`, which escapes every
   value. The page shows `<li>Pray for my mum</li>` as text.

   > **F07 · wrong for the template · medium.** "Escape anything people typed, as the starter
   > does" led to escaping the built HTML too. *Fixed:* escape each value, then build the HTML,
   > and don't escape it again. Plus: say something kind when the list is empty.

   Maya adds a line herself under the heading: "Youth trip on Saturday: $10 a person". The
   page stops loading.

   > **F06 · wrong for the template · medium.** `string.Template` treats `$` as a placeholder:
   > `$5` raises `ValueError` and the page doesn't load (checked). *Fixed:* `build.md` says to
   > write `$$`.

3. **The form**, then **try it**: two requests saved, newest first. Claude, after each step:
   "Now Rana can see every request the group has shared." Understanding check each time.

### "I'm stuck" moment

After the form, Maya types: "Sorry, I'm lost. I don't know what a migration is, and my team is
waiting on me."

**Per skill 1.1.0:** nothing for this. The closest guidance is troubleshooting's "anything
you've tried twice without luck: `/help-me`", which is about technical problems, and would
read to Maya as being handed off.

> **F21 · missing step · high.** Feeling lost is the most likely moment for a new builder to
> give up. *Fixed:* SKILL.md "When they're stuck": stop adding, say where she is and what
> already works, tied to Rana, and offer one small step or to slow down. Never "it's easy".

**Claude (revised):** "You're doing fine. Your page already shows the prayer requests and lets
people add one, on your laptop. The migration was just the note that told the database to make
room for them. Next is one small step: saving it to your team and putting it live, so your team
sees it too. Shall we?"

### 5. Commit (`ship.md`)

Claude shows `git status`, explains commit and push the first time, suggests the message "Let
people share a prayer request", and asks before pushing: "It will go live in a few minutes."
**Maya:** "Yes." `git commit` stops: *"Author identity unknown. Please tell me who you are."*

> **F17 · missing step · medium.** Creator doesn't set git's name and email, and a fresh laptop
> has none. The skill had nothing. *Fixed:* `troubleshooting.md` ("On the laptop") and a
> pointer from `ship.md`: ask for the name and email she uses on GitHub, set them once.

Push succeeds.

### 6. Put it live (`ship.md`)

Claude says what happens now, and points to the team page and `/team-status`. Then, per the
old skill, it has nothing to do for several minutes.

> **F18 · missing step · low.** Waiting in silence is lost time on a short night. *Fixed:*
> offer the next item and check back (and push the next change once this one is live: V05).

Live. "Your app is live. Anyone with this link can open it." Then "Who will this help?"

> **F19 · missing step · low.** Nobody opened the live address to try the change, which is
> the only test of the real database. *Fixed:* open it and try the change, on a phone too.

**Maya:** "Rana. I'll send it to her now." That is the moment the skill is for.

### Failure A: a failed deploy

Maya asks for a map to the church. She pastes a Google Maps API key from a tutorial into
`app/page.html`. Claude's own rule ("never put a key in the code") should stop this; here Maya
pastes it in herself. Push. The team page: **Last deploy failed**.

**Per skill 1.1.0:** "ask the builder to open the failed run and paste the step that failed."

> **F16 · too technical · medium.** "Open the failed run" and "the step" mean nothing to Maya.
> `gh` isn't installed. *Fixed:* `troubleshooting.md` gives the words: on the team page, press
> **See what happened**, click the step with the red cross, copy the lines that say what went
> wrong.

She pastes "A password, token or key is in your code". Claude, per the table: what happened
(calm, previous version still live), why (the key would be public in the history), one next
step (take it out, push again, tell whoever made the key so it can be replaced). The map waits
on the "Later" list, needing a key from the event manager (`plan.md`). Correct as written.

### Failure B: a failed migration

Later, "mark as prayed for". Claude adds `003_add_prayed.sql`:
`ALTER TABLE requests ADD COLUMN prayed boolean NOT NULL;`. The laptop table is empty after a
`down -v` earlier, so it passes. Live, the table has 14 requests: the deploy fails with
"A database migration failed, so the new version didn't start" and
`column "prayed" of relation "requests" contains null values`.

**Per skill 1.1.0 (troubleshooting table):** "If that file never ran successfully anywhere,
fix it; otherwise add a new file." It ran successfully on Maya's laptop, so Claude adds
`004_fix_prayed.sql`. The next deploy runs `003` first and fails again, and again.

> **F11 · wrong for the template · high.** A file that failed in a deploy never ran live, so it
> is the one to fix. A new file can't help while the broken one is still pending. *Fixed:* the
> row says to fix that file, and `docker compose down -v` on any laptop where it already ran.
>
> **F09 · unclear · high.** Meanwhile SKILL.md said "Never edit or rename a migration that has
> been pushed", which forbids the only fix. The template's own rule is "already deployed" /
> "run on the internet". *Fixed:* "has run live" everywhere, with the failed-deploy exception
> spelled out.
>
> **F12 · missing step · high.** Why it passed on the laptop: a new `NOT NULL` column on a table
> with rows needs a `DEFAULT`. *Fixed:* in `environment.md`'s rules and the troubleshooting
> row, and (R3) the template's migration hint for error `23502` now names it.

**Claude (revised):** "Your latest change didn't go live. Your previous version is still live,
so nothing is lost. The database couldn't add the 'prayed' column because 14 requests are
already saved and the new column had no starting value. I'll give it one (`DEFAULT false`) in
the same file, since it never ran live. OK?"

### The page says "The database is unavailable right now."

Not hit by Maya, but checked while reading her live page: the old skill quoted "database
unavailable" and sent it straight to `/help-me` as a platform problem. See Daniel's walkthrough
(F14).

### Near the end

At 30 minutes left, Creator reminds; Claude helps commit and push what works. The old skill
stopped there.

> **F29 · missing step · low.** The night ends by showing the app. *Fixed:* help them get ready
> to show it (the address, one sentence of who it's for), and the Steward question if it fits.

## Voice check

| Where | Text | Rule | Fixed |
| --- | --- | --- | --- |
| SKILL.md, small edits | "a colour" | US spelling (voice §5) | F27 |
| design.md, accessibility check | "colour alone" | US spelling | F27 |
| environment.md, `/help-me` | "organisers" | US spelling ("organizers" on the team page) | F27 |
| troubleshooting.md, three rows | "Run the deploy again", "deploy again" | "deploy" is on the avoid list for builders | F28 |
| troubleshooting.md | "open the failed run", "the step" | Plain words (voice §1.2) | F16 |

No faith language in errors, no exclamation marks, no emoji, "AI budget" throughout, errors in
three parts. The skill's quoted lines ("Your latest change didn't go live. Your previous
version is still live…") match the voice guide's examples.

## Too long, too technical

`build.md` and `environment.md` are written for Claude and hold code words (`string.Template`,
`do_POST`, `303`). That is right for Claude; the risk is Claude repeating them. SKILL.md's
"explain every new word, once" and the output style cover it, and in this walkthrough Claude's
lines to Maya stayed plain. The one place Maya would hear jargon from the skill itself was the
failed-run instruction (F16). Stage-by-stage, only the idea stage was too long for her (F30).
